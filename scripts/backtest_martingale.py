#!/usr/bin/env python3
"""마틴게일 물타기 백테스트 (실데이터 일봉 근사).

기존 종가베팅 신호로 씨앗을 넣고 물타기 사다리를 굴린다. 핵심 지표는
파산확률·MDD. scripts/backtest_daily.py와 동일한 데이터 수집을 재사용한다.

  python scripts/backtest_martingale.py
  python scripts/backtest_martingale.py --codes 005930,035720
  python scripts/backtest_martingale.py --sweep
"""

from __future__ import annotations

import argparse
import dataclasses as _dc
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader import config
from trader.backtest.martingale_backtest import run_martingale_backtest
from trader.backtest.martingale_metrics import format_martingale_report, summarize
from trader.broker.kis import KISClient
from trader.data.kis_loader import contexts_from_daily, fetch_daily_series
from trader.strategy.martingale import MartingaleParams
from trader.universe.screener import _is_excluded


def _pool_codes(client: KISClient, limit: int) -> list[tuple[str, str]]:
    seen: dict[str, str] = {}
    for blng in ("0", "1", "2", "3", "4"):
        try:
            for r in client.volume_rank(blng):
                code = r.get("mksc_shrn_iscd")
                name = r.get("hts_kor_isnm", code or "")
                if code and code not in seen and not _is_excluded(name):
                    seen[code] = name
        except Exception as e:  # noqa: BLE001
            print(f"  ⚠️ 랭킹({blng}) 실패: {e}")
    return list(seen.items())[:limit]


def _collect(client: KISClient, codes: list[tuple[str, str]]) -> dict:
    data: dict[str, dict] = {}
    for code, name in codes:
        try:
            detail = client.price_detail(code)
            cur = float(detail.get("stck_prpr", 0) or 0)
            mktcap_now = float(detail.get("hts_avls", 0) or 0)
            if cur <= 0 or mktcap_now <= 0:
                continue
            daily = fetch_daily_series(client, code, date.today(), min_bars=120)
            if len(daily) < 65:
                continue
            data[code] = {"name": name, "bars": daily,
                          "contexts": contexts_from_daily(daily),
                          "mktcap_factor": mktcap_now / cur}
        except Exception as e:  # noqa: BLE001
            print(f"  ⚠️ {code} 수집 실패: {e}")
    return data


def main() -> None:
    ap = argparse.ArgumentParser(description="마틴게일 물타기 백테스트")
    ap.add_argument("--codes", help="쉼표구분 종목코드")
    ap.add_argument("--max", type=int, default=120)
    ap.add_argument("--capital", type=float, default=1e8)
    ap.add_argument("--sweep", action="store_true")
    args = ap.parse_args()

    cfg = config.load_kis_config()
    sparams = config.load_strategy_params()
    client = KISClient(_dc.replace(cfg, paper=False))
    client.issue_token()

    if args.codes:
        codes = [(c.strip(), c.strip()) for c in args.codes.split(",")]
    else:
        print("거래/회전율 랭킹에서 후보 수집 중...")
        codes = _pool_codes(client, args.max)
    print(f"후보 {len(codes)}종목, 과거 일봉 수집 중...\n")
    data = _collect(client, codes)
    if not data:
        print("수집된 데이터가 없습니다.")
        return

    mp = MartingaleParams()
    res = run_martingale_backtest(data, sparams, mp, capital=args.capital)
    print(f"대상 {len(data)}종목 / 평가 {res.evaluated} 종목·일 / 씨앗 {res.seeds_opened}\n")
    print(format_martingale_report(summarize(res)))
    print("\n※ 일봉 근사 백테스트: 장중 순서를 알 수 없어 '악재 우선' 보수 가정으로 근사합니다.")
    print("※ 같은 날 저가에서 추가매수 후 고가에서 익절(V자 반등)이 겹치는 날은")
    print("  일봉만으로 장중 순서를 알 수 없어 익절 결과가 낙관적일 수 있습니다.")
    print("⚠️ 마틴게일은 파산확률이 핵심 지표입니다. 총수익률보다 MDD·파산확률을 먼저 보세요.")

    if args.sweep:
        print("\n=== 파라미터 스윕 (배율×회차×예산비율) ===")
        print(f"{'설정':<34} {'사다리':>5} {'승률':>6} {'총수익':>8} "
              f"{'MDD':>6} {'파산확률':>7} {'평균회차':>7}")
        print("-" * 82)
        for ratio in (1.5, 2.0):
            for n in (3, 4, 5):
                for budget in (0.2, 0.3, 0.5):
                    p = _dc.replace(mp, ratio=ratio, max_rounds=n,
                                    ladder_budget_ratio=budget)
                    r = run_martingale_backtest(data, sparams, p, capital=args.capital)
                    s = summarize(r)
                    label = f"r={ratio} N={n} budget={budget:.0%}"
                    print(f"{label:<34} {s.n_ladders:>5} {s.win_rate:>6.1%} "
                          f"{s.total_return:>+8.1%} {s.equity_mdd:>6.1%} "
                          f"{s.bankruptcy_prob:>7.1%} {s.avg_rounds:>7.2f}")


if __name__ == "__main__":
    main()
