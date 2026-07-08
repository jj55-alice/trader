"""대시보드용 상태 스냅샷 빌더.

- status 스냅샷(경량): 포지션 실시간 손익 + watchlist 현재가/시가대비. price_detail
  1콜/종목이라 자주 폴링해도 부담 적음.
- signals 스냅샷(중량): watchlist 전 종목 8규칙 평가. 일봉+분봉 조립이 필요해
  무거우므로 낮은 주기로 갱신.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

from trader.broker.kis import KISClient
from trader.data.kis_loader import build_today_daydata, fetch_universe_info
from trader.data.models import StockMeta
from trader.live.paper_trader import SIGNAL_LOG_PATH, TRADE_LOG_PATH, PositionStore, WatchItem
from trader.strategy.params import StrategyParams
from trader.strategy.strategy import evaluate
from trader.universe.filter import passes_universe


def _f(v, default=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def status_snapshot(
    client: KISClient, store: PositionStore, watchlist: list[WatchItem]
) -> dict:
    """경량 스냅샷: 포지션 손익 + watchlist 현재가."""
    positions = []
    total_cost = total_value = 0.0
    for code, pos in store.positions.items():
        try:
            cur = client.current_price(code)
        except Exception:  # noqa: BLE001
            cur = 0.0
        entry = pos["entry_price"]
        qty = pos["qty"]
        pnl = (cur - entry) * qty
        total_cost += entry * qty
        total_value += cur * qty
        positions.append({
            "code": code, "name": pos.get("name", code), "qty": qty,
            "entry": entry, "current": cur,
            "ret": (cur / entry - 1.0) if entry else 0.0, "pnl": pnl,
            "entry_date": pos.get("entry_date", ""),
        })

    watch = []
    for w in watchlist:
        try:
            out = client.price_detail(w.code)
        except Exception:  # noqa: BLE001
            continue
        prpr = _f(out.get("stck_prpr"))
        oprc = _f(out.get("stck_oprc"))
        watch.append({
            "code": w.code, "name": w.name, "price": prpr,
            "open": oprc,
            "vs_open": (prpr / oprc - 1.0) if oprc else 0.0,
            "vs_prev": _f(out.get("prdy_ctrt")) / 100.0,
            "high": _f(out.get("stck_hgpr")), "low": _f(out.get("stck_lwpr")),
            "trading_value": _f(out.get("acml_tr_pbmn")) / 1e8,
            "market_cap": _f(out.get("hts_avls")),
        })

    return {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "domain": "모의투자" if client.cfg.paper else "실거래",
        "account": client.cfg.account_no or "(미설정)",
        "positions": positions,
        "watch": watch,
        "total_cost": total_cost,
        "total_value": total_value,
        "total_pnl": total_value - total_cost,
        "total_ret": (total_value / total_cost - 1.0) if total_cost else 0.0,
        "trades": recent_trades(),
        "signal_history": recent_signals(),
    }


def signals_snapshot(
    client: KISClient, params: StrategyParams, watchlist: list[WatchItem]
) -> dict:
    """중량 스냅샷: watchlist 8규칙 평가 결과."""
    today = date.today()
    rows = []
    for w in watchlist:
        try:
            mktcap, _ = fetch_universe_info(client, w.code)
            meta = StockMeta(w.code, w.name, float_market_cap=mktcap * w.float_ratio)
            day = build_today_daydata(client, meta, today)
            d = evaluate(day, params)
            rows.append({
                "code": w.code, "name": w.name,
                "enter": d.enter, "score": d.score, "price": d.price,
                "reason": d.reasons[-1] if d.reasons else "",
            })
        except Exception as e:  # noqa: BLE001
            rows.append({"code": w.code, "name": w.name, "enter": False,
                         "score": 0.0, "price": 0.0, "reason": f"평가 실패: {e}"})
    rows.sort(key=lambda r: (r["enter"], r["score"]), reverse=True)
    return {"ts": datetime.now().isoformat(timespec="seconds"), "signals": rows}


def recent_trades(n: int = 15) -> list[dict]:
    if not TRADE_LOG_PATH.exists():
        return []
    lines = TRADE_LOG_PATH.read_text().splitlines()[-n:]
    out = []
    for ln in reversed(lines):
        try:
            out.append(json.loads(ln))
        except json.JSONDecodeError:
            pass
    return out


def recent_signals(n: int = 60) -> list[dict]:
    """최근 N건의 평가 이력 (signals.jsonl). 최신순."""
    if not SIGNAL_LOG_PATH.exists():
        return []
    lines = SIGNAL_LOG_PATH.read_text().splitlines()[-n:]
    out = []
    for ln in reversed(lines):
        try:
            out.append(json.loads(ln))
        except json.JSONDecodeError:
            pass
    return out
