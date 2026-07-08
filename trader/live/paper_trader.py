"""모의투자(페이퍼) 트레이더.

Rule 6대로 *장 마감 직전*(decision_time)에 1회 진입 판단한다. 그 시점까지의
당일 분봉 + 직전일 이평선으로 DayData를 구성해 strategy.evaluate()를 그대로
재사용한다. 진입은 모의 계좌 시장가 매수, 청산은 hold_days 뒤 시가(시장가).

운영 흐름(스케줄러가 호출):
  - 장중 ~15:00     : run_exit(today)   # 전일 진입분 청산
  - 15:00 직전      : run_entry(today)  # 오늘 후보 평가 후 진입

dry_run=True면 실제 주문 없이 의도만 로그로 남긴다. 실거래 전환은 KISClient를
paper=False + allow_live=True 로 생성해야 하며, place_order 가드가 보호한다.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from trader.broker.kis import KISClient
from trader.data.kis_loader import build_today_daydata, fetch_universe_info
from trader.data.models import DayData, StockMeta
from trader.data.recorder import save_day
from trader.strategy.params import StrategyParams
from trader.strategy.sizer import vol_target_qty
from trader.strategy.strategy import Decision, evaluate
from trader.universe.track import classify_track, projected_value_from_day

STATE_PATH = Path("data/positions.json")
TRADE_LOG_PATH = Path("data/trades.jsonl")
SIGNAL_LOG_PATH = Path("data/signals.jsonl")


def _sessions_between(entry: date, today: date) -> int:
    """entry 다음날부터 today까지의 영업일(주말 제외) 수. (공휴일은 미반영)

    달력일 대신 영업일로 보유기간을 세어 주말로 인한 조기 청산을 막는다.
    """
    days = 0
    d = entry
    while d < today:
        d += timedelta(days=1)
        if d.weekday() < 5:  # 월~금
            days += 1
    return days


@dataclass
class WatchItem:
    code: str
    name: str
    float_ratio: float = 1.0  # 유통비율 (모르면 1.0 = 상장시총 그대로)
    track: str = ""  # 스크리너 배정 트랙 ("LARGE"/"SMALL"), 없으면 ""


class PositionStore:
    """열린 포지션을 JSON으로 영속화."""

    def __init__(self, path: Path = STATE_PATH) -> None:
        self.path = path
        self.positions: dict[str, dict] = {}
        if path.exists():
            self.positions = json.loads(path.read_text())

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.positions, ensure_ascii=False, indent=2))

    def open(self, code, entry_date, entry_price, qty, name="", track="") -> None:
        self.positions[code] = {
            "name": name,
            "entry_date": entry_date.isoformat(),
            "entry_price": entry_price,
            "qty": qty,
            "high_water": entry_price,
            "track": track,
        }
        self.save()

    def close(self, code) -> None:
        self.positions.pop(code, None)
        self.save()


class PaperTrader:
    def __init__(
        self,
        client: KISClient,
        params: StrategyParams,
        capital: float,
        max_positions: int = 5,
        dry_run: bool = True,
        store: PositionStore | None = None,
        track_params: dict[str, StrategyParams] | None = None,
        track_slots: dict[str, int] | None = None,
    ) -> None:
        self.client = client
        self.params = params
        self.capital = capital
        self.max_positions = max_positions
        self.dry_run = dry_run
        self.store = store or PositionStore()
        self.track_params = track_params
        self.track_slots = track_slots

    def _params_for(self, w: WatchItem) -> StrategyParams:
        """종목의 트랙 프로파일을 반환. 트랙 미설정/미매칭 시 기본 params."""
        if self.track_params and w.track in self.track_params:
            return self.track_params[w.track]
        return self.params

    def _reclassify_track(
        self, w: WatchItem, day: DayData, float_cap: float
    ) -> str | None:
        """진입 시점의 당일 추정거래대금·유통시총으로 트랙을 다시 배정한다.

        LARGE/SMALL 프로파일이 모두 있을 때만 동작한다. 어느 트랙에도 안 맞으면
        None을 반환하고(호출부가 기존 트랙 유지 → 해당 프로파일 유니버스에서 자연 탈락).
        """
        if not (self.track_params
                and "LARGE" in self.track_params
                and "SMALL" in self.track_params):
            return None
        proj = projected_value_from_day(day, self.params.decision_time)
        return classify_track(
            float_cap, proj,
            self.track_params["LARGE"], self.track_params["SMALL"],
        )

    # ---------------------------------------------------------------- 진입
    def evaluate_watchlist(
        self, watchlist: list[WatchItem], trade_date: date, record: bool = True
    ) -> list[tuple[WatchItem, Decision]]:
        """후보별로 유니버스 스크린 → DayData 구성 → 진입 판단."""
        results: list[tuple[WatchItem, Decision]] = []
        for w in watchlist:
            try:  # 한 종목 실패가 나머지 진입을 막지 않도록 격리
                p = self._params_for(w)
                mktcap, _ = fetch_universe_info(self.client, w.code)
                float_cap = mktcap * w.float_ratio
                meta = StockMeta(w.code, w.name, float_market_cap=float_cap)
                day = build_today_daydata(
                    self.client, meta, trade_date,
                    smart_money_lookback=p.supply_demand_lookback,
                )
                if record:
                    save_day(day)  # 분봉 히스토리 누적 (백테스트용)
                # 트랙 재분류: 아침 스크리닝 트랙이 아니라 '오늘 실제' 유동성으로
                # 다시 배정한다. 당일 유동성이 죽어 대형→중소형이 맞으면 중소형
                # 프로파일로 평가해 진입 기회를 살린다. (프로파일 두 벌이 있을 때만)
                eff = self._reclassify_track(w, day, float_cap)
                if eff is not None:
                    w.track = eff
                p = self._params_for(w)
                d = evaluate(day, p)
                results.append((w, d))
                self._log_signal(w.code, w.name, d)
            except Exception as e:  # noqa: BLE001
                print(f"  ⚠️ {w.code} {w.name} 평가 실패(건너뜀): {e}")
                self._log_signal_error(w.code, w.name, str(e))
        return results

    def _buy_one(self, w: WatchItem, d: Decision, trade_date: date) -> bool:
        """종목 1건 매수: 사이징 → 주문 → 체결 확인 → 포지션 기록."""
        p = self._params_for(w)
        if p.use_vol_sizing:
            qty = vol_target_qty(
                price=d.price,
                daily_vol=d.daily_vol,
                capital=self.capital,
                target_vol_ratio=p.vol_target_ratio,
                max_ratio=p.vol_max_ratio,
                min_ratio=p.vol_min_ratio,
            )
        else:
            # 균등배분: 실제로 채울 수 있는 최대 동시 포지션 수로 자본을 나눈다.
            # 트랙 슬롯이 있으면 (슬롯 합, max_positions) 중 작은 값이 실제 상한.
            denom = self.max_positions
            if self.track_slots:
                denom = min(self.max_positions, sum(self.track_slots.values()))
            alloc = self.capital / denom if denom > 0 else 0.0
            qty = int(math.floor(alloc / d.price)) if d.price > 0 else 0
        if qty <= 0:
            return False
        ok, odno = self._order(w.code, qty, side="buy")
        if not ok:
            return False  # 주문 실패/거부 → 포지션 기록 안 함
        # 실제 체결가/수량으로 기록 (시장가라 주문가와 다를 수 있음)
        fill_price, fill_qty = self._resolve_fill(odno, w.code, d.price, qty)
        if not self.dry_run:  # dry-run은 부작용 없는 미리보기
            self.store.open(w.code, trade_date, fill_price, fill_qty,
                            name=w.name, track=w.track)  # 트랙 기록 (슬롯 배분용)
            self._log_trade("buy", w.code, w.name, fill_qty, fill_price,
                            reason=f"[{w.track}] score {d.score:+.2f}")
        print(f"  매수: {w.code} {w.name} {fill_qty}주 @ {fill_price:,.0f} "
              f"(score {d.score:+.2f}, vol {d.daily_vol:.1%})")
        return True

    def run_entry(self, watchlist: list[WatchItem], trade_date: date) -> list[str]:
        """ENTER 신호 종목을 점수순으로 슬롯 한도까지 모의 매수.

        track_slots가 설정되면 트랙별로 슬롯을 분리 배분하고, 아니면 기존처럼
        max_positions 단일 풀로 진입한다.
        """
        evals = self.evaluate_watchlist(watchlist, trade_date)
        for w, d in evals:
            print(f"  [{w.code} {w.name}] {d}")

        enters = sorted(
            [(w, d) for w, d in evals if d.enter],
            key=lambda x: x[1].score,
            reverse=True,
        )
        # 이미 보유 중인 종목은 재매수하지 않는다 (포지션 기록 덮어쓰기/유령 물량 방지)
        held = set(self.store.positions)
        skipped_held = [w.code for w, _ in enters if w.code in held]
        if skipped_held:
            print(f"  보유 중이라 재매수 제외: {', '.join(skipped_held)}")
        enters = [(w, d) for w, d in enters if w.code not in held]

        bought: list[str] = []
        if self.track_slots:
            # 트랙별로 남은 슬롯만큼만 진입 (이미 보유 중인 포지션도 트랙별로 카운트)
            # 루프 시작 전에 스냅샷을 떠 둔다: 라이브 모드에서는 _buy_one -> store.open()이
            # self.store.positions를 즉시 늘리므로, 루프 중 매번 다시 읽으면 bought와
            # 이중 카운트되어 max_positions의 절반 정도에서 조기 break 하는 버그가 생긴다.
            held_start = len(self.store.positions)
            held_by_track: dict[str, int] = {}
            for pos in self.store.positions.values():
                t = pos.get("track", "")
                held_by_track[t] = held_by_track.get(t, 0) + 1
            taken: dict[str, int] = {}
            for w, d in enters:
                # 트랙 미기록(레거시) 포지션도 있으므로 전체 한도를 별도로 backstop
                if held_start + len(bought) >= self.max_positions:
                    break
                # track_slots에 없는 트랙(미태깅/수동 워치리스트 등)은 트랙별 한도를
                # 적용하지 않고 전체 한도(backstop)로만 걸러낸다. 그렇지 않으면
                # cap=0으로 취급되어 미태깅 종목이 항상 스킵되는 버그가 생긴다.
                cap = self.track_slots.get(w.track)
                if cap is not None:
                    used = held_by_track.get(w.track, 0) + taken.get(w.track, 0)
                    if used >= cap:
                        continue
                if self._buy_one(w, d, trade_date):
                    taken[w.track] = taken.get(w.track, 0) + 1
                    bought.append(w.code)
        else:
            slots = self.max_positions - len(self.store.positions)
            for w, d in enters[: max(0, slots)]:
                if self._buy_one(w, d, trade_date):
                    bought.append(w.code)
        if not bought:
            print("진입 대상 없음.")
        return bought

    # ---------------------------------------------------------------- 청산
    def run_exit(self, trade_date: date) -> list[str]:
        """보유기간(hold_days) 충족 포지션을 시장가 청산 (시가/현재가 기준)."""
        sold: list[str] = []
        for code, pos in list(self.store.positions.items()):
            entry = date.fromisoformat(pos["entry_date"])
            held_sessions = _sessions_between(entry, trade_date)
            if held_sessions >= self.params.hold_days:
                ref = self._safe_price(code)
                ok, odno = self._order(code, pos["qty"], side="sell")
                if not ok:
                    continue
                fill_price, _ = self._resolve_fill(odno, code, ref, pos["qty"])
                if not self.dry_run:
                    self.store.close(code)
                    self._log_trade("sell", code, pos.get("name", code), pos["qty"],
                                    fill_price, reason="보유기간 만료",
                                    entry_price=pos["entry_price"])
                sold.append(code)
                print(f"  매도: {code} {pos['qty']}주 @ {fill_price:,.0f} "
                      f"(보유 {held_sessions}영업일)")
        if not sold:
            print("보유기간 청산 대상 없음.")
        return sold

    def run_risk_exit(self) -> list[tuple[str, str]]:
        """실시간 손절/익절/트레일링 청산. 장중 주기 실행(cron)용."""
        sold: list[tuple[str, str]] = []
        p = self.params
        for code, pos in list(self.store.positions.items()):
            price = self._safe_price(code)
            if price <= 0:
                continue
            entry = pos["entry_price"]
            ret = price / entry - 1.0
            hw = max(pos.get("high_water", entry), price)
            pos["high_water"] = hw  # 고점 갱신(트레일링용)

            reason = None
            if p.stop_loss_pct > 0 and ret <= -p.stop_loss_pct:
                reason = f"손절 {ret:+.1%}"
            elif p.take_profit_pct > 0 and ret >= p.take_profit_pct:
                reason = f"익절 {ret:+.1%}"
            elif p.trailing_pct > 0 and hw > entry and price <= hw * (1 - p.trailing_pct):
                reason = f"트레일링 {price/hw-1:+.1%} (고점대비)"

            if reason:
                ok, odno = self._order(code, pos["qty"], side="sell")
                if not ok:
                    continue
                fill_price, _ = self._resolve_fill(odno, code, price, pos["qty"])
                if not self.dry_run:
                    self.store.close(code)
                    self._log_trade("sell", code, pos.get("name", code), pos["qty"],
                                    fill_price, reason=reason, entry_price=entry)
                sold.append((code, reason))
                print(f"  청산: {code} {pos['qty']}주 @ {fill_price:,.0f} — {reason}")
            elif not self.dry_run:
                self.store.save()  # high_water 영속화
        if not sold:
            print("리스크 청산 대상 없음.")
        return sold

    def _safe_price(self, code: str) -> float:
        try:
            return self.client.current_price(code)
        except Exception:  # noqa: BLE001
            return 0.0

    def _log_trade(self, side, code, name, qty, price, reason="", entry_price=None):
        rec = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "side": side, "code": code, "name": name, "qty": qty,
            "price": price, "reason": reason, "dry_run": self.dry_run,
        }
        if entry_price and price:
            rec["return"] = round(price / entry_price - 1.0, 4)
        TRADE_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with TRADE_LOG_PATH.open("a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def _log_signal(self, code: str, name: str, d) -> None:
        rec = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "code": code, "name": name,
            "enter": d.enter, "score": round(d.score, 3),
            "price": d.price, "daily_vol": round(d.daily_vol, 5),
            "reasons": d.reasons,
        }
        SIGNAL_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with SIGNAL_LOG_PATH.open("a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def _log_signal_error(self, code: str, name: str, error: str) -> None:
        rec = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "code": code, "name": name,
            "enter": False, "score": 0.0, "price": 0.0, "daily_vol": 0.0,
            "reasons": [f"평가 실패: {error}"],
        }
        SIGNAL_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with SIGNAL_LOG_PATH.open("a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    # ---------------------------------------------------------------- 주문
    def _order(self, code: str, qty: int, side: str) -> tuple[bool, str]:
        """주문 전송. (성공여부, 주문번호) 반환. dry-run은 (True, "")."""
        if self.dry_run:
            print(f"  [DRY-RUN] {side} {code} {qty}주 (주문 미전송)")
            return True, ""
        try:
            resp = self.client.place_order(code, qty, price=0, side=side)  # 시장가
        except Exception as e:  # noqa: BLE001
            print(f"  ⚠️ 주문 오류 {code}: {e}")
            return False, ""
        if resp.get("rt_cd") != "0":
            print(f"  ⚠️ 주문 거부 {code}: {resp.get('msg1')}")
            return False, ""
        odno = str(resp.get("output", {}).get("ODNO", ""))
        print(f"  ✅ 주문 접수 {side} {code} {qty}주 (주문번호 {odno or '-'})")
        return True, odno

    def _resolve_fill(
        self, odno: str, code: str, fallback_price: float, fallback_qty: int
    ) -> tuple[float, int]:
        """실제 체결가/체결수량을 조회. dry-run이거나 조회 실패 시 fallback 사용."""
        if self.dry_run or not odno:
            return fallback_price, fallback_qty
        try:
            qty, price = self.client.order_fill(odno, code)
            if qty > 0 and price > 0:
                return price, qty
        except Exception:  # noqa: BLE001
            pass
        print(f"  ⚠️ {code} 체결가 조회 실패 → 참조가 {fallback_price:.0f} 로 기록")
        return fallback_price, fallback_qty
