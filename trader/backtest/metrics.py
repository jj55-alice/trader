"""백테스트 성과 지표 계산 및 요약 출력."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

from trader.backtest.engine import BacktestResult

# 국내 주식 연간 영업일 (거래일) 근사치
TRADING_DAYS_PER_YEAR = 250


@dataclass
class Metrics:
    # 기본
    n_trades: int
    win_rate: float
    avg_return: float           # 건당 평균 순수익률
    total_return_compound: float  # 순차 복리 누적 수익률

    # 극단값
    best: float
    worst: float

    # 수익성
    profit_factor: float        # 총이익 / 총손실

    # 위험 조정 수익 (연율화)
    sharpe: float               # (avg - rf) / std × √연거래수 (rf=0 가정)
    sortino: float              # avg / downside_std × √연거래수
    sharpe_like: float          # 비연율 호환용 (avg/std, 기존 필드 유지)

    # 낙폭
    max_drawdown: float         # 최대낙폭 (복리 에쿼티 곡선 기준, 양수)
    calmar: float               # 연 복리 수익률 / MDD (MDD=0이면 inf)

    # 활동성
    turnover: float             # 일 평균 거래 건수 (총 거래수 / 기간 영업일)


def _mdd(rets: list[float]) -> float:
    """복리 에쿼티 곡선에서 최대낙폭(양수)을 계산한다."""
    equity = 1.0
    peak = 1.0
    mdd = 0.0
    for r in rets:
        equity *= 1.0 + r
        if equity > peak:
            peak = equity
        dd = (peak - equity) / peak
        if dd > mdd:
            mdd = dd
    return mdd


def _date_range_days(result: BacktestResult) -> int:
    """백테스트 기간의 영업일 수를 추정한다 (거래 없으면 1 반환)."""
    if not result.trades:
        return 1
    dates: set[date] = set()
    for t in result.trades:
        dates.add(t.entry_date)
        dates.add(t.exit_date)
    mn, mx = min(dates), max(dates)
    calendar_days = (mx - mn).days + 1
    # 달력일의 5/7을 영업일로 근사
    return max(1, int(calendar_days * 5 / 7))


def compute(result: BacktestResult) -> Metrics:
    rets = [t.net_return for t in result.trades]
    n = len(rets)
    if n == 0:
        return Metrics(0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)

    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r < 0]
    avg = sum(rets) / n
    std = math.sqrt(sum((r - avg) ** 2 for r in rets) / n) if n > 1 else 0.0

    compound = 1.0
    for r in rets:
        compound *= 1.0 + r

    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    pf = (gross_win / gross_loss) if gross_loss > 0 else float("inf")

    # 연율화 스케일 팩터: 거래 빈도를 연간 250영업일 기준으로 변환
    trading_days = _date_range_days(result)
    trades_per_year = n / trading_days * TRADING_DAYS_PER_YEAR
    ann_scale = math.sqrt(trades_per_year)

    # 샤프 (rf=0)
    sharpe = (avg / std * ann_scale) if std > 0 else 0.0
    sharpe_like = (avg / std) if std > 0 else 0.0

    # 소르티노: 하락 수익률만의 표준편차 사용
    downside = [r for r in rets if r < 0]
    if downside:
        down_std = math.sqrt(sum(r ** 2 for r in downside) / len(downside))
    else:
        down_std = 0.0
    sortino = (avg / down_std * ann_scale) if down_std > 0 else float("inf")

    # MDD
    mdd = _mdd(rets)

    # 칼마: 연 복리 수익률 / MDD
    years = trading_days / TRADING_DAYS_PER_YEAR
    ann_compound = compound ** (1 / years) - 1.0 if years > 0 else 0.0
    calmar = (ann_compound / mdd) if mdd > 0 else float("inf")

    # 회전율: 일 평균 거래 건수
    turnover = n / trading_days

    return Metrics(
        n_trades=n,
        win_rate=len(wins) / n,
        avg_return=avg,
        total_return_compound=compound - 1.0,
        best=max(rets),
        worst=min(rets),
        profit_factor=pf,
        sharpe=sharpe,
        sortino=sortino,
        sharpe_like=sharpe_like,
        max_drawdown=mdd,
        calmar=calmar,
        turnover=turnover,
    )


def _fmt_inf(v: float, fmt: str = ".2f") -> str:
    if math.isinf(v):
        return "∞"
    return format(v, fmt)


def format_report(result: BacktestResult, m: Metrics) -> str:
    lines = [
        "=" * 60,
        "  백테스트 결과 요약",
        "=" * 60,
        f"  평가 (종목,일) 수 : {result.evaluated}",
        f"  진입 건수         : {m.n_trades}",
        f"  진입 제외         : {result.skipped}",
        "-" * 60,
        "  [수익성]",
        f"  승률              : {m.win_rate:.1%}",
        f"  평균 수익률(건당) : {m.avg_return:+.2%}",
        f"  누적 복리 수익률  : {m.total_return_compound:+.2%}",
        f"  최고 / 최저       : {m.best:+.2%} / {m.worst:+.2%}",
        f"  Profit Factor     : {_fmt_inf(m.profit_factor)}",
        "-" * 60,
        "  [위험 조정 (연율화, rf=0)]",
        f"  Sharpe            : {m.sharpe:+.2f}",
        f"  Sortino           : {_fmt_inf(m.sortino)}",
        f"  Calmar            : {_fmt_inf(m.calmar)}",
        "-" * 60,
        "  [낙폭 / 활동성]",
        f"  최대낙폭 (MDD)    : {m.max_drawdown:.1%}",
        f"  일 평균 거래 건수 : {m.turnover:.2f}건/일",
        "=" * 60,
    ]
    return "\n".join(lines)
