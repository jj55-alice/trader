#!/usr/bin/env python3
"""실데이터 일봉 근사 백테스트.

KIS 거래/회전율 랭킹으로 후보 풀을 잡고, 각 종목의 과거 일봉으로 전략을
근사 백테스트한다. (분봉 기반 전략의 방향성 점검용 — 분봉 백테스트 대체 아님)

  python scripts/backtest_daily.py                 # 랭킹 풀로 백테스트
  python scripts/backtest_daily.py --codes 005930,035720
  python scripts/backtest_daily.py --max 30 --trades 15
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader import config
from trader.backtest import metrics
from trader.backtest.daily_backtest import run_daily_backtest
from trader.broker.kis import KISClient
from trader.data.kis_loader import contexts_from_daily, fetch_daily_series
from trader.universe.screener import _is_excluded


def _pool_codes(client: KISClient, limit: int) -> list[tuple[str, str]]:
    # 5가지 랭킹(평균거래량/거래증가율/회전율/거래금액/거래금액회전율) 전부 모아 풀 확대
    seen: dict[str, str] = {}
    for blng in ("0", "1", "2", "3", "4"):
        try:
            for r in client.volume_rank(blng):
                code = r.get("mksc_shrn_iscd")
                name = r.get("hts_kor_isnm", code or "")
                if code and code not in seen and not _is_excluded(name):
                    seen[code] = name  # ETF/ETN/리츠 제외 (개별주만)
        except Exception as e:  # noqa: BLE001
            print(f"  ⚠️ 랭킹({blng}) 실패: {e}")
    return list(seen.items())[:limit]


def main() -> None:
    ap = argparse.ArgumentParser(description="실데이터 일봉 근사 백테스트")
    ap.add_argument("--codes", help="쉼표구분 종목코드 (지정 시 랭킹 대신 사용)")
    ap.add_argument("--max", type=int, default=120, help="랭킹 풀 최대 종목 수")
    ap.add_argument("--trades", type=int, default=12)
    ap.add_argument("--sweep", action="store_true", help="파라미터 민감도 비교표 출력")
    ap.add_argument("--min-cap", type=float, default=None,
                    help="유통시총 하한 억원 덮어쓰기 (기본: settings 값)")
    ap.add_argument("--max-cap", type=float, default=None,
                    help="유통시총 상한 억원 덮어쓰기 (기본: settings 값)")
    args = ap.parse_args()

    import dataclasses as _dc
    cfg = config.load_kis_config()
    params = config.load_strategy_params()
    if args.min_cap is not None:
        params = _dc.replace(params, min_float_cap=args.min_cap)
    if args.max_cap is not None:
        params = _dc.replace(params, max_float_cap=args.max_cap)
    # 시세/일봉 조회는 실거래 도메인으로 (모의투자 도메인은 시총 계산이 어긋남)
    real_cfg = _dc.replace(cfg, paper=False)
    client = KISClient(real_cfg)
    client.issue_token()

    if args.codes:
        codes = [(c.strip(), c.strip()) for c in args.codes.split(",")]
    else:
        print("거래/회전율 랭킹에서 후보 수집 중...")
        codes = _pool_codes(client, args.max)
    print(f"후보 {len(codes)}종목, 과거 일봉 수집 중...\n")

    data: dict[str, dict] = {}
    for code, name in codes:
        try:
            detail = client.price_detail(code)
            cur_price = float(detail.get("stck_prpr", 0) or 0)
            mktcap_now = float(detail.get("hts_avls", 0) or 0)  # 억
            if cur_price <= 0 or mktcap_now <= 0:
                continue
            daily = fetch_daily_series(client, code, date.today(), min_bars=120)
            if len(daily) < 65:
                continue
            data[code] = {
                "name": name,
                "bars": daily,
                "contexts": contexts_from_daily(daily),
                "mktcap_factor": mktcap_now / cur_price,  # 시총(억)=종가*factor
            }
        except Exception as e:  # noqa: BLE001
            print(f"  ⚠️ {code} 수집 실패: {e}")

    if not data:
        print("수집된 데이터가 없습니다.")
        return

    result = run_daily_backtest(data, params)
    m = metrics.compute(result)

    print(f"대상 {len(data)}종목 / 평가 {result.evaluated} 종목·일\n")
    print(metrics.format_report(result, m))
    print("\n※ 일봉 근사 백테스트: 변동성/세력 신호는 일봉 OHLC로 근사한 값입니다.")
    print("  분봉 기반 정밀 백테스트는 record_today.py 로 분봉을 누적한 뒤 가능합니다.")

    if args.trades and result.trades:
        top = sorted(result.trades, key=lambda t: t.net_return, reverse=True)
        print(f"\n수익 상위/하위 체결:")
        print("-" * 56)
        for t in top[: args.trades // 2] + top[-(args.trades // 2):]:
            print(f"  {t.entry_date} {t.name[:10]:<10} score={t.score:+.2f} "
                  f"{t.entry_price:,.0f}→{t.exit_price:,.0f} net={t.net_return:+.2%}")

    if args.sweep:
        import dataclasses
        import math

        def _pf(v):
            return "∞" if math.isinf(v) else f"{v:.2f}"

        print("\n=== 파라미터 민감도 ① 보유기간 × 변동성 임계값 ===")
        print(f"{'설정':<44} {'거래':>4} {'승률':>6} {'복리':>8} {'PF':>5} {'Sharpe':>7} {'MDD':>6}")
        print("-" * 78)
        for hd in (1, 2):
            for vol in (0.01, 0.02, 0.03):
                ov = {"hold_days": hd, "min_first30_volatility": vol}
                p = dataclasses.replace(params, **ov)
                m = metrics.compute(run_daily_backtest(data, p))
                label = f"hold={hd}일, vol≥{vol:.0%}"
                print(f"{label:<44} {m.n_trades:>4} {m.win_rate:>6.1%} "
                      f"{m.total_return_compound:>+8.1%} {_pf(m.profit_factor):>5} "
                      f"{m.sharpe:>+7.2f} {m.max_drawdown:>6.1%}")

        print("\n=== 파라미터 민감도 ② 유통시총 범위 (유니버스 완화 실험) ===")
        print(f"{'설정':<44} {'거래':>4} {'승률':>6} {'복리':>8} {'PF':>5} {'Sharpe':>7} {'MDD':>6}")
        print("-" * 78)
        cap_variants = [
            (500,  2000,  "소형: 500~2000억"),
            (1000, 3000,  "기본: 1000~3000억"),
            (500,  5000,  "완화: 500~5000억"),
            (200,  10000, "대폭완화: 200~1만억"),
        ]
        for mn, mx, label in cap_variants:
            p = dataclasses.replace(params, min_float_cap=mn, max_float_cap=mx)
            m = metrics.compute(run_daily_backtest(data, p))
            print(f"{label:<44} {m.n_trades:>4} {m.win_rate:>6.1%} "
                  f"{m.total_return_compound:>+8.1%} {_pf(m.profit_factor):>5} "
                  f"{m.sharpe:>+7.2f} {m.max_drawdown:>6.1%}")

        print("\n=== 파라미터 민감도 ③ min_score_to_enter (진입 문턱) ===")
        print(f"{'설정':<44} {'거래':>4} {'승률':>6} {'복리':>8} {'PF':>5} {'Sharpe':>7} {'MDD':>6}")
        print("-" * 78)
        for score_thr in (0.0, 0.5, 1.0, 1.3):
            ov = {"min_score_to_enter": score_thr}
            p = dataclasses.replace(params, **ov)
            m = metrics.compute(run_daily_backtest(data, p))
            label = f"min_score≥{score_thr}"
            print(f"{label:<44} {m.n_trades:>4} {m.win_rate:>6.1%} "
                  f"{m.total_return_compound:>+8.1%} {_pf(m.profit_factor):>5} "
                  f"{m.sharpe:>+7.2f} {m.max_drawdown:>6.1%}")


if __name__ == "__main__":
    main()
