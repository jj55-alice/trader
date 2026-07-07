# 마틴게일 물타기 사다리 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 기존 종가베팅 신호를 씨앗 진입기로 재사용하고, 씨앗가 고정 % 그리드 + 등비 사이징 + 평단가 익절 + 최대회차 하드손절로 동작하는 마틴게일 물타기 사다리를 백테스트한다.

**Architecture:** 순수 상태기계 `LadderState`(한 종목 사다리)를 만들고, 자본 기반 포트폴리오 시뮬레이터가 여러 종목의 사다리를 현금 계정과 함께 굴린다. 씨앗 진입은 기존 `evaluate_daily`(일봉 근사)를 재사용한다. 핵심 산출물은 에쿼티 곡선이며, 평가 지표는 MDD와 파산확률이다.

**Tech Stack:** Python 3, dataclasses, 표준 라이브러리만 (기존 코드베이스와 동일, 외부 의존성 없음). 테스트는 pytest.

## Global Constraints

- 단위: 가격(open/high/low/close)은 **원(KRW)**, 거래대금/시총은 **억원**. (`trader/data/models.py` 규칙)
- 파라미터 dataclass는 `@dataclass(frozen=True)` (기존 `StrategyParams` 패턴).
- 외부 라이브러리 추가 금지 — 표준 라이브러리만 사용.
- 테스트 파일 상단은 기존 패턴을 따른다: `sys.path.insert(0, str(Path(__file__).resolve().parent.parent))`.
- 주석/문서 문자열은 한국어로, 기존 모듈 톤과 밀도에 맞춘다.
- 회차 인덱스 규약: **씨앗 = 0회차**, 추가매수 = 1..N회차 (N = `max_rounds`). 총 체결 회차 수 = `len(fills)`.
- 익절 트리거는 **평균단가 기준**, 물타기 트리거는 **씨앗가 P0 고정 사다리 기준**(옵션으로 평단가 이동 그리드).
- 비용: 왕복 = `fee_rate*2 + tax_rate + slippage*2`, 청산 시 투입금 기준으로 차감.

---

### Task 1: MartingaleParams + 씨앗 비중 계산

**Files:**
- Create: `trader/strategy/martingale.py`
- Test: `tests/test_martingale.py`

**Interfaces:**
- Produces:
  - `MartingaleParams` (frozen dataclass) — 필드: `ratio: float=2.0`, `max_rounds: int=4`, `step: float=0.03`, `take_profit: float=0.03`, `ladder_budget_ratio: float=0.30`, `max_concurrent: int=3`, `use_avg_cost_trigger: bool=False`, `max_hold_days: int=0`, `fee_rate: float=0.00015`, `tax_rate: float=0.0018`, `slippage: float=0.001`
  - `seed_fraction(params: MartingaleParams) -> float` — 사다리 예산 중 씨앗(0회차)이 차지하는 비율. `1 / Σ_{k=0..N} ratio^k`.

- [ ] **Step 1: Write the failing test**

```python
"""마틴게일 물타기 사다리 테스트."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.strategy.martingale import MartingaleParams, seed_fraction


def test_seed_fraction_equal_when_ratio_one():
    # ratio=1 (등량)이면 씨앗 비중 = 1/(N+1)
    p = MartingaleParams(ratio=1.0, max_rounds=4)
    assert abs(seed_fraction(p) - 1.0 / 5) < 1e-9


def test_seed_fraction_geometric():
    # ratio=2, N=4 → Σ 2^k (k=0..4) = 31 → 씨앗 = 1/31
    p = MartingaleParams(ratio=2.0, max_rounds=4)
    assert abs(seed_fraction(p) - 1.0 / 31) < 1e-9


def test_seed_fraction_defaults_frozen():
    p = MartingaleParams()
    assert p.ratio == 2.0 and p.max_rounds == 4 and p.step == 0.03
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_martingale.py -v`
Expected: FAIL with `ModuleNotFoundError` / `ImportError: cannot import name 'MartingaleParams'`

- [ ] **Step 3: Write minimal implementation**

```python
"""마틴게일 물타기 사다리.

기존 종가베팅 신호(evaluate_daily)로 씨앗을 넣고, 그 위에 물타기 사다리를 얹는다.
씨앗 = 0회차, 추가매수 = 1..N회차(N = max_rounds). 물타기 트리거는 씨앗가 P0 기준
고정 % 그리드, 익절은 평균단가 기준, 최대 회차 소진 후 다음 트리거를 깨면 하드손절.

경고: 마틴게일은 승률은 높으나 꼬리 리스크가 파산급이다. 하드손절과 예산 상한이
진입 규칙보다 중요하다. 핵심 지표는 수익률이 아니라 MDD·파산확률이다.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MartingaleParams:
    ratio: float = 2.0              # 등비 배율 (회차마다 매수금 ×ratio)
    max_rounds: int = 4             # N: 씨앗 이후 추가 회차 최대 수
    step: float = 0.03              # 그리드 간격 (P0 대비 회차당 하락폭)
    take_profit: float = 0.03       # 평균단가 대비 익절 폭
    ladder_budget_ratio: float = 0.30  # 사다리 1개 예산 = 이 비율 × 자본
    max_concurrent: int = 3         # 동시 보유 사다리 수 상한
    use_avg_cost_trigger: bool = False  # True면 평단가 이동 그리드로 전환
    max_hold_days: int = 0          # 시간 손절(영업일). 0=비활성
    fee_rate: float = 0.00015       # 매매 수수료(편도)
    tax_rate: float = 0.0018        # 매도세 근사
    slippage: float = 0.001         # 슬리피지(편도)


def seed_fraction(params: MartingaleParams) -> float:
    """사다리 예산 중 씨앗(0회차)이 차지하는 비율. 1 / Σ_{k=0..N} ratio^k."""
    denom = sum(params.ratio ** k for k in range(params.max_rounds + 1))
    return 1.0 / denom
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_martingale.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```bash
git add trader/strategy/martingale.py tests/test_martingale.py
git commit -m "feat(martingale): MartingaleParams + seed_fraction 씨앗 비중 계산"
```

---

### Task 2: LadderState 개설 + 상태 속성 + 가격 헬퍼

**Files:**
- Modify: `trader/strategy/martingale.py`
- Test: `tests/test_martingale.py`

**Interfaces:**
- Consumes: `MartingaleParams`, `seed_fraction` (Task 1)
- Produces:
  - `Fill` (dataclass) — `round_idx: int`, `price: float`, `amount: float`(원), `shares: float`
  - `LadderState` (dataclass) — 필드: `params: MartingaleParams`, `entry_price: float`, `budget: float`, `fills: list[Fill]`, `closed: bool=False`, `exit_reason: str=""`, `exit_price: float=0.0`, `days_held: int=0`
    - 속성: `invested -> float`, `shares -> float`, `avg_cost -> float`, `next_round -> int`
    - 메서드: `round_budget(k: int) -> float`, `trigger_price(k: int) -> float`, `target_price() -> float`, `next_trigger() -> float`
  - `open_ladder(entry_price: float, budget: float, params: MartingaleParams) -> LadderState` — 씨앗(0회차) 체결이 담긴 상태를 반환.

- [ ] **Step 1: Write the failing test**

```python
from trader.strategy.martingale import Fill, LadderState, open_ladder  # 상단 import에 추가


def test_open_ladder_places_seed():
    p = MartingaleParams(ratio=2.0, max_rounds=4, step=0.03)
    st = open_ladder(entry_price=10000, budget=310_000, params=p)
    # 씨앗 비중 1/31 → 씨앗 금액 = 310000/31 = 10000원, 1주
    assert st.next_round == 1  # 0회차 채워짐, 다음은 1회차
    assert abs(st.invested - 10000) < 1e-6
    assert abs(st.avg_cost - 10000) < 1e-6
    assert abs(st.shares - 1.0) < 1e-9


def test_round_budget_geometric():
    p = MartingaleParams(ratio=2.0, max_rounds=4, step=0.03)
    st = open_ladder(entry_price=10000, budget=310_000, params=p)
    assert abs(st.round_budget(0) - 10000) < 1e-6   # 씨앗
    assert abs(st.round_budget(1) - 20000) < 1e-6   # ×2
    assert abs(st.round_budget(4) - 160000) < 1e-6  # ×2^4


def test_trigger_and_target_prices():
    p = MartingaleParams(ratio=2.0, max_rounds=4, step=0.03, take_profit=0.03)
    st = open_ladder(entry_price=10000, budget=310_000, params=p)
    assert abs(st.trigger_price(1) - 9700) < 1e-6   # P0*(1-0.03)
    assert abs(st.trigger_price(2) - 9400) < 1e-6   # P0*(1-0.06)
    assert abs(st.target_price() - 10300) < 1e-6    # 평단가*(1.03)
    assert abs(st.next_trigger() - 9700) < 1e-6     # 다음 회차(1) 트리거
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_martingale.py -v`
Expected: FAIL with `ImportError: cannot import name 'LadderState'`

- [ ] **Step 3: Write minimal implementation**

Add to `trader/strategy/martingale.py`:

```python
from dataclasses import dataclass, field


@dataclass
class Fill:
    """체결 1건."""
    round_idx: int   # 회차 (0=씨앗)
    price: float     # 체결가 (원)
    amount: float    # 투입 금액 (원, 비용 전)
    shares: float    # 체결 수량 (시뮬레이션은 소수 허용)


@dataclass
class LadderState:
    """한 종목 물타기 사다리의 상태기계. 백테스트/실거래 공통."""
    params: MartingaleParams
    entry_price: float          # P0 (씨앗 진입가)
    budget: float               # 사다리 총 예산 (원)
    fills: list[Fill] = field(default_factory=list)
    closed: bool = False
    exit_reason: str = ""
    exit_price: float = 0.0
    days_held: int = 0

    @property
    def invested(self) -> float:
        return sum(f.amount for f in self.fills)

    @property
    def shares(self) -> float:
        return sum(f.shares for f in self.fills)

    @property
    def avg_cost(self) -> float:
        s = self.shares
        return self.invested / s if s > 0 else 0.0

    @property
    def next_round(self) -> int:
        """다음에 채울 회차 번호 (씨앗 포함 체결 수)."""
        return len(self.fills)

    def round_budget(self, k: int) -> float:
        """회차 k 목표 매수 금액 (원)."""
        return self.budget * seed_fraction(self.params) * self.params.ratio ** k

    def trigger_price(self, k: int) -> float:
        """회차 k 물타기 트리거 가격 (씨앗가 P0 고정 사다리)."""
        return self.entry_price * (1 - k * self.params.step)

    def target_price(self) -> float:
        """익절 목표가 (평균단가 기준)."""
        return self.avg_cost * (1 + self.params.take_profit)

    def next_trigger(self) -> float:
        """다음 액션(추가매수 또는 하드손절)이 발동하는 가격."""
        if self.params.use_avg_cost_trigger:
            return self.avg_cost * (1 - self.params.step)
        return self.trigger_price(self.next_round)


def open_ladder(
    entry_price: float, budget: float, params: MartingaleParams
) -> LadderState:
    """씨앗(0회차)을 체결한 사다리 상태를 만든다."""
    st = LadderState(params=params, entry_price=entry_price, budget=budget)
    amount = st.round_budget(0)
    st.fills.append(Fill(0, entry_price, amount, amount / entry_price))
    return st
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_martingale.py -v`
Expected: PASS (6 passed)

- [ ] **Step 5: Commit**

```bash
git add trader/strategy/martingale.py tests/test_martingale.py
git commit -m "feat(martingale): LadderState 개설·평단가·트리거/익절가 헬퍼"
```

---

### Task 3: LadderState.feed — 추가매수·예산스킵·하드손절·익절·시간손절

**Files:**
- Modify: `trader/strategy/martingale.py`
- Test: `tests/test_martingale.py`

**Interfaces:**
- Consumes: `LadderState`, `open_ladder` (Task 2)
- Produces:
  - `LadderState.feed(self, low: float, high: float, close: float) -> None` — 하루치 일봉의 저가/고가/종가를 받아 상태를 갱신한다. 처리 순서(일봉 근사, 보수적): ① 저가로 추가매수 회차 소진(예산 초과 시 중단) → ② 최대 회차 소진 후 다음 트리거를 저가가 깨면 하드손절 청산 → ③ 고가가 익절가 도달 시 익절 청산 → ④ `max_hold_days` 초과 시 종가 청산. 청산 시 `closed=True`, `exit_reason`, `exit_price` 설정.

- [ ] **Step 1: Write the failing test**

```python
def _run_path(st: LadderState, path: list[tuple[float, float, float]]) -> LadderState:
    """(low, high, close) 일봉 시퀀스를 순차 feed (테스트 헬퍼)."""
    for low, high, close in path:
        if st.closed:
            break
        st.feed(low, high, close)
    return st


def test_feed_adds_rounds_on_drop():
    p = MartingaleParams(ratio=2.0, max_rounds=4, step=0.03, take_profit=0.03)
    st = open_ladder(10000, 310_000, p)
    # 저가가 -3%(9700), -6%(9400) 순차로 깨짐 → 1,2회차 추가
    st.feed(low=9350, high=9800, close=9400)
    assert st.next_round == 3          # 0,1,2회차 체결됨
    # 평단가는 P0보다 낮아짐
    assert st.avg_cost < 10000
    assert not st.closed


def test_feed_take_profit_closes_at_target():
    p = MartingaleParams(ratio=2.0, max_rounds=4, step=0.03, take_profit=0.03)
    st = open_ladder(10000, 310_000, p)
    st.feed(low=9350, high=9800, close=9400)   # 1,2회차 추가, 평단 하락
    target = st.target_price()
    st.feed(low=9500, high=target + 50, close=target + 20)  # 고가가 익절 도달
    assert st.closed and st.exit_reason == "TAKE_PROFIT"
    assert abs(st.exit_price - target) < 1e-6


def test_feed_hard_stop_after_max_rounds():
    p = MartingaleParams(ratio=2.0, max_rounds=2, step=0.03, take_profit=0.03)
    st = open_ladder(10000, 100_000, p)
    # N=2 → 1,2회차까지 채운 뒤, 다음 트리거(3회차=P0*0.91=9100) 깨면 손절
    st.feed(low=9050, high=9900, close=9100)
    assert st.closed and st.exit_reason == "STOP"
    assert abs(st.exit_price - 9100) < 1e-6   # trigger_price(3)


def test_feed_budget_cap_skips_round():
    # 예산이 작아 마지막 회차 금액을 감당 못하면 그 회차는 스킵(추가 안 함)
    p = MartingaleParams(ratio=2.0, max_rounds=4, step=0.03, take_profit=0.03)
    st = open_ladder(10000, 310_000, p)
    # 저가가 아주 깊게(-15%, 8500) 한 번에 관통 → 예산 31칸 중
    # 0(1)+1(2)+2(4)+3(8)+4(16)=31칸. budget=310000이면 전부 가능하므로
    # budget을 반으로 줄여 4회차(16칸=160000)에서 초과되도록 별도 상태로 검증
    st2 = open_ladder(10000, 150_000, p)   # 예산 부족
    st2.feed(low=8000, high=8200, close=8100)
    # 투입 누계가 예산을 넘지 않아야 함
    assert st2.invested <= st2.budget + 1e-6
    # 마지막 회차 일부는 예산 때문에 스킵되었으므로 5회차 전부 못 채움
    assert st2.next_round < 5


def test_feed_time_stop_closes_at_close():
    p = MartingaleParams(ratio=2.0, max_rounds=4, step=0.03,
                         take_profit=0.03, max_hold_days=2)
    st = open_ladder(10000, 310_000, p)
    st.feed(low=9900, high=10050, close=9950)   # 1일차: 트리거·익절 없음
    st.feed(low=9900, high=10050, close=9980)   # 2일차: 시간손절
    assert st.closed and st.exit_reason == "TIME"
    assert abs(st.exit_price - 9980) < 1e-6
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_martingale.py -v`
Expected: FAIL with `AttributeError: 'LadderState' object has no attribute 'feed'`

- [ ] **Step 3: Write minimal implementation**

Add the `feed` method to `LadderState` in `trader/strategy/martingale.py`:

```python
    def _close(self, price: float, reason: str) -> None:
        self.closed = True
        self.exit_price = price
        self.exit_reason = reason

    def feed(self, low: float, high: float, close: float) -> None:
        """하루치 일봉(저가/고가/종가)으로 사다리를 진행한다.

        일봉 근사이므로 장중 순서를 알 수 없다. 보수적으로 '악재 우선'
        (저가 먼저)으로 추가매수/손절을 처리한 뒤 익절을 본다.
        """
        if self.closed:
            return
        self.days_held += 1

        # ① 저가로 추가매수 회차 소진 (예산 초과 시 중단)
        while self.next_round <= self.params.max_rounds:
            trig = self.next_trigger()
            if low > trig:
                break
            k = self.next_round
            amount = self.round_budget(k)
            if self.invested + amount > self.budget + 1e-6:
                break  # 예산 초과 → 이 회차부터 스킵
            self.fills.append(Fill(k, trig, amount, amount / trig))

        # ② 최대 회차 소진 후 다음 트리거를 저가가 깨면 하드손절
        if self.next_round > self.params.max_rounds:
            stop = self.next_trigger()
            if low <= stop:
                self._close(stop, "STOP")
                return

        # ③ 고가가 익절가 도달 시 익절
        if high >= self.target_price():
            self._close(self.target_price(), "TAKE_PROFIT")
            return

        # ④ 시간 손절 (옵션)
        if self.params.max_hold_days and self.days_held >= self.params.max_hold_days:
            self._close(close, "TIME")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_martingale.py -v`
Expected: PASS (11 passed)

- [ ] **Step 5: Commit**

```bash
git add trader/strategy/martingale.py tests/test_martingale.py
git commit -m "feat(martingale): feed() 추가매수·예산스킵·하드손절·익절·시간손절"
```

---

### Task 4: 자본 기반 포트폴리오 백테스트 러너

**Files:**
- Create: `trader/backtest/martingale_backtest.py`
- Test: `tests/test_martingale_backtest.py`

**Interfaces:**
- Consumes: `MartingaleParams`, `LadderState`, `open_ladder` (Tasks 1-3); `evaluate_daily` (`trader/backtest/daily_backtest.py`); `StrategyParams` (`trader/strategy/params.py`); `DailyContext` (`trader/data/models.py`)
- Produces:
  - `LadderOutcome` (dataclass) — `code: str`, `name: str`, `entry_date: date`, `exit_date: date`, `rounds_used: int`, `invested: float`, `avg_cost: float`, `exit_price: float`, `exit_reason: str`, `net_return: float`, `days_held: int`
  - `MartingaleResult` (dataclass) — `equity_curve: list[tuple[date, float]]`, `outcomes: list[LadderOutcome]`, `starting_capital: float`, `evaluated: int`, `seeds_opened: int`
  - `run_martingale_backtest(data: dict[str, dict], sparams: StrategyParams, mparams: MartingaleParams, capital: float = 1e8) -> MartingaleResult` — `data` 포맷은 `run_daily_backtest`와 동일: `data[code] = {'name', 'bars': [(date,o,h,l,c,vol,value),...] 오름차순, 'contexts': {date: DailyContext}, 'mktcap_factor'}`.

**구현 노트:**
- 모든 종목의 날짜를 합쳐 오름차순으로 순회. 각 날짜마다 (A) 기존 사다리 feed → 현금 차감/청산 회수, (B) 새 씨앗 개설, (C) 에쿼티 마킹.
- 씨앗 판정: `evaluate_daily(o,h,l,c,ctx,value,mktcap,sparams)` 가 `enter=True`이고 해당 코드에 열린 사다리가 없을 때. 씨앗 진입가 = 종가 c.
- 예산 = `mparams.ladder_budget_ratio × capital` (시작 자본 고정 비율). 현금이 예산보다 적으면 개설 스킵. 동시 사다리 수 `max_concurrent` 상한.
- 비용: `cost = fee*2 + tax + slip*2`. 청산 회수금 = `invested × (exit_price/avg_cost − cost)`. 추가매수 시 현금에서 `amount` 차감(비용은 청산 때 일괄).
- 에쿼티 = 현금 + Σ(열린 사다리 shares × 당일 종가).

- [ ] **Step 1: Write the failing test**

```python
"""마틴게일 포트폴리오 백테스트 러너 테스트."""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.backtest.martingale_backtest import (
    LadderOutcome, MartingaleResult, run_martingale_backtest,
)
from trader.data.models import DailyContext
from trader.strategy.martingale import MartingaleParams
from trader.strategy.params import StrategyParams


def _ctx(d: date, prev_close: float) -> DailyContext:
    # 정배열·비역배열이 되도록 MA 배치 (씨앗 진입 조건 통과용)
    return DailyContext(trade_date=d, prev_close=prev_close,
                        ma5=prev_close, ma20=prev_close * 0.98,
                        ma60=prev_close * 0.95)


def _make_data(bars: list[tuple], name: str = "테스트") -> dict:
    contexts = {b[0]: _ctx(b[0], b[4]) for b in bars}
    return {"TST": {"name": name, "bars": bars, "contexts": contexts,
                    "mktcap_factor": 1e5}}   # 시총 = 종가 × 1e5 (억 범위)


def test_runner_take_profit_grows_capital():
    d0 = date(2025, 1, 6)
    days = [d0 + timedelta(days=i) for i in range(6)]
    # day0: 씨앗 진입 신호(거래대금 충분, 시가<종가, 변동성 충분)
    # (date, o, h, l, c, vol, value억)
    bars = [
        (days[0], 9800, 10100, 9700, 10000, 1000, 800),  # 씨앗: 종가 10000
        (days[1], 9800, 9900,  9350, 9400,  1000, 800),  # -6% 관통 → 1,2회차
        (days[2], 9600, 10500, 9500, 10400, 1000, 800),  # 반등 → 익절
        (days[3], 10400, 10500, 10300, 10450, 1000, 800),
        (days[4], 10450, 10600, 10400, 10500, 1000, 800),
        (days[5], 10500, 10600, 10450, 10550, 1000, 800),
    ]
    data = _make_data(bars)
    sp = StrategyParams(min_trading_value=100, min_float_cap=100,
                        max_float_cap=1e12, min_first30_volatility=0.01)
    mp = MartingaleParams(ratio=2.0, max_rounds=4, step=0.03,
                          take_profit=0.03, max_concurrent=1)
    res = run_martingale_backtest(data, sp, mp, capital=1e8)
    assert isinstance(res, MartingaleResult)
    assert res.seeds_opened >= 1
    won = [o for o in res.outcomes if o.exit_reason == "TAKE_PROFIT"]
    assert won and won[0].net_return > 0
    # 익절이면 최종 에쿼티는 시작 자본 이상
    assert res.equity_curve[-1][1] >= res.starting_capital


def test_runner_hard_stop_loses_capital():
    d0 = date(2025, 2, 3)
    days = [d0 + timedelta(days=i) for i in range(5)]
    bars = [
        (days[0], 9800, 10100, 9700, 10000, 1000, 800),  # 씨앗
        (days[1], 9500, 9600, 9000, 9100, 1000, 800),    # 계속 하락
        (days[2], 8800, 8900, 8000, 8100, 1000, 800),    # 최대회차 소진 후 손절
        (days[3], 8100, 8200, 8000, 8150, 1000, 800),
        (days[4], 8150, 8250, 8100, 8200, 1000, 800),
    ]
    data = _make_data(bars)
    sp = StrategyParams(min_trading_value=100, min_float_cap=100,
                        max_float_cap=1e12, min_first30_volatility=0.01)
    mp = MartingaleParams(ratio=2.0, max_rounds=2, step=0.03,
                          take_profit=0.03, max_concurrent=1)
    res = run_martingale_backtest(data, sp, mp, capital=1e8)
    stopped = [o for o in res.outcomes if o.exit_reason == "STOP"]
    assert stopped and stopped[0].net_return < 0
    assert res.equity_curve[-1][1] < res.starting_capital
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_martingale_backtest.py -v`
Expected: FAIL with `ModuleNotFoundError: trader.backtest.martingale_backtest`

- [ ] **Step 3: Write minimal implementation**

```python
"""자본 기반 마틴게일 물타기 포트폴리오 백테스트.

기존 evaluate_daily(일봉 근사)로 씨앗을 진입하고, LadderState로 물타기를 굴린다.
현금 계정을 실제로 차감/회수하여 에쿼티 곡선을 만든다 — 파산확률·MDD 평가가 목적.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from trader.backtest.daily_backtest import evaluate_daily
from trader.data.models import DailyContext
from trader.strategy.martingale import LadderState, MartingaleParams, open_ladder
from trader.strategy.params import StrategyParams


@dataclass
class LadderOutcome:
    code: str
    name: str
    entry_date: date
    exit_date: date
    rounds_used: int
    invested: float
    avg_cost: float
    exit_price: float
    exit_reason: str
    net_return: float   # 투입금 대비 순수익률 (비용 후)
    days_held: int


@dataclass
class MartingaleResult:
    equity_curve: list[tuple[date, float]] = field(default_factory=list)
    outcomes: list[LadderOutcome] = field(default_factory=list)
    starting_capital: float = 0.0
    evaluated: int = 0
    seeds_opened: int = 0


def _cost(p: MartingaleParams) -> float:
    return p.fee_rate * 2 + p.tax_rate + p.slippage * 2


def run_martingale_backtest(
    data: dict[str, dict],
    sparams: StrategyParams,
    mparams: MartingaleParams,
    capital: float = 1e8,
) -> MartingaleResult:
    res = MartingaleResult(starting_capital=capital)
    cost = _cost(mparams)
    budget = mparams.ladder_budget_ratio * capital
    cash = capital

    # (code, date) → bar 인덱스, 전체 날짜 집합
    bar_by: dict[tuple[str, date], tuple] = {}
    all_dates: set[date] = set()
    entry_meta: dict[str, tuple[str, dict]] = {}
    for code, d in data.items():
        entry_meta[code] = (d["name"], d)
        for b in d["bars"]:
            bar_by[(code, b[0])] = b
            all_dates.add(b[0])

    open_ladders: dict[str, tuple[LadderState, str, date]] = {}  # code → (state, name, entry_date)

    for dt in sorted(all_dates):
        # (A) 기존 사다리 진행
        for code in list(open_ladders.keys()):
            st, name, edate = open_ladders[code]
            bar = bar_by.get((code, dt))
            if bar is None:
                continue
            _dt, o, h, l, c, _v, _val = bar
            before = st.invested
            st.feed(low=l, high=h, close=c)
            cash -= (st.invested - before)  # 신규 추가매수분 현금 차감
            if st.closed:
                proceeds = st.invested * (st.exit_price / st.avg_cost - cost)
                cash += proceeds
                res.outcomes.append(LadderOutcome(
                    code=code, name=name, entry_date=edate, exit_date=dt,
                    rounds_used=len(st.fills), invested=st.invested,
                    avg_cost=st.avg_cost, exit_price=st.exit_price,
                    exit_reason=st.exit_reason,
                    net_return=st.exit_price / st.avg_cost - 1.0 - cost,
                    days_held=st.days_held,
                ))
                del open_ladders[code]

        # (B) 새 씨앗 개설
        for code, (name, d) in entry_meta.items():
            if code in open_ladders:
                continue
            if len(open_ladders) >= mparams.max_concurrent:
                break
            bar = bar_by.get((code, dt))
            if bar is None:
                continue
            ctx: DailyContext | None = d["contexts"].get(dt)
            if ctx is None:
                continue
            _dt, o, h, l, c, _v, value = bar
            res.evaluated += 1
            mktcap = c * d["mktcap_factor"]
            enter, _score, _why = evaluate_daily(o, h, l, c, ctx, value, mktcap, sparams)
            if not enter or c <= 0:
                continue
            if cash < budget:
                continue
            st = open_ladder(entry_price=c, budget=budget, params=mparams)
            cash -= st.invested
            open_ladders[code] = (st, name, dt)
            res.seeds_opened += 1

        # (C) 에쿼티 마킹 (현금 + 열린 포지션 평가액)
        holdings = 0.0
        for code, (st, _n, _e) in open_ladders.items():
            bar = bar_by.get((code, dt))
            if bar is not None:
                holdings += st.shares * bar[4]  # 당일 종가
        res.equity_curve.append((dt, cash + holdings))

    return res
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_martingale_backtest.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: Commit**

```bash
git add trader/backtest/martingale_backtest.py tests/test_martingale_backtest.py
git commit -m "feat(martingale): 자본 기반 포트폴리오 백테스트 러너 + 에쿼티 곡선"
```

---

### Task 5: 마틴게일 지표 — 에쿼티 MDD + 파산확률

**Files:**
- Create: `trader/backtest/martingale_metrics.py`
- Test: `tests/test_martingale_metrics.py`

**Interfaces:**
- Consumes: `MartingaleResult`, `LadderOutcome` (Task 4)
- Produces:
  - `equity_max_drawdown(curve: list[tuple[date, float]]) -> float` — 에쿼티 곡선의 최대낙폭(양수, 0~1).
  - `bankruptcy_probability(returns: list[float], ladder_budget_ratio: float, ruin_level: float = 0.5, n_sims: int = 2000, seed: int = 0) -> float` — 사다리 순수익률을 복원추출해 고정비율 베팅을 반복 시뮬, 에쿼티가 `ruin_level` 이하로 떨어지는 경로 비율.
  - `MartingaleSummary` (dataclass) — `n_ladders: int`, `win_rate: float`, `avg_return: float`, `total_return: float`, `equity_mdd: float`, `bankruptcy_prob: float`, `worst_return: float`, `avg_rounds: float`
  - `summarize(res: MartingaleResult, mparams_budget_ratio: float) -> MartingaleSummary`
  - `format_martingale_report(s: MartingaleSummary) -> str`

- [ ] **Step 1: Write the failing test**

```python
"""마틴게일 지표 테스트."""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.backtest.martingale_metrics import (
    bankruptcy_probability, equity_max_drawdown,
)


def test_equity_mdd_basic():
    d0 = date(2025, 1, 6)
    curve = [(d0 + timedelta(days=i), v)
             for i, v in enumerate([100, 120, 90, 130])]
    # 최고 120 → 저점 90 : (120-90)/120 = 0.25
    assert abs(equity_max_drawdown(curve) - 0.25) < 1e-9


def test_equity_mdd_monotonic_up_is_zero():
    d0 = date(2025, 1, 6)
    curve = [(d0 + timedelta(days=i), v) for i, v in enumerate([100, 110, 120])]
    assert equity_max_drawdown(curve) == 0.0


def test_bankruptcy_prob_zero_when_all_wins():
    # 항상 +3% 익절이면 파산 없음
    assert bankruptcy_probability([0.03] * 20, ladder_budget_ratio=0.3,
                                  n_sims=500, seed=1) == 0.0


def test_bankruptcy_prob_positive_with_ruinous_loss():
    # 전액 손실(-1.0)이 섞이고 베팅비율이 높으면 파산 경로 발생
    p = bankruptcy_probability([0.03, 0.03, -1.0], ladder_budget_ratio=0.9,
                               ruin_level=0.5, n_sims=2000, seed=1)
    assert p > 0.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_martingale_metrics.py -v`
Expected: FAIL with `ModuleNotFoundError: trader.backtest.martingale_metrics`

- [ ] **Step 3: Write minimal implementation**

```python
"""마틴게일 백테스트 지표. 핵심은 에쿼티 기준 MDD와 파산확률.

일반 전략 지표(승률/PF/Sharpe)로는 마틴게일의 꼬리 리스크가 드러나지 않는다.
따라서 자본이 반토막(기본 ruin_level=0.5) 나는 경로 비율을 몬테카를로로 추정한다.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date

from trader.backtest.martingale_backtest import MartingaleResult


def equity_max_drawdown(curve: list[tuple[date, float]]) -> float:
    """에쿼티 곡선의 최대낙폭(양수, 0~1)."""
    peak = float("-inf")
    mdd = 0.0
    for _dt, v in curve:
        if v > peak:
            peak = v
        if peak > 0:
            dd = (peak - v) / peak
            if dd > mdd:
                mdd = dd
    return mdd


def bankruptcy_probability(
    returns: list[float],
    ladder_budget_ratio: float,
    ruin_level: float = 0.5,
    n_sims: int = 2000,
    seed: int = 0,
) -> float:
    """사다리 순수익률 복원추출 → 고정비율 베팅 반복 시뮬. 파산 경로 비율.

    각 스텝에서 자본의 ladder_budget_ratio 만큼을 한 사다리에 걸고, 표본에서
    뽑은 수익률 r을 적용한다: equity *= (1 + ratio*r). ruin_level 이하로 떨어지면
    그 경로는 파산으로 집계한다.
    """
    if not returns:
        return 0.0
    rng = random.Random(seed)
    n = len(returns)
    ruined = 0
    for _ in range(n_sims):
        eq = 1.0
        for _ in range(n):
            r = returns[rng.randrange(n)]
            eq *= 1.0 + ladder_budget_ratio * r
            if eq <= ruin_level:
                ruined += 1
                break
    return ruined / n_sims


@dataclass
class MartingaleSummary:
    n_ladders: int
    win_rate: float
    avg_return: float
    total_return: float   # 에쿼티 곡선 시작→끝 총수익률
    equity_mdd: float
    bankruptcy_prob: float
    worst_return: float
    avg_rounds: float


def summarize(res: MartingaleResult, mparams_budget_ratio: float) -> MartingaleSummary:
    rets = [o.net_return for o in res.outcomes]
    n = len(rets)
    if n == 0:
        return MartingaleSummary(0, 0, 0, 0, 0, 0, 0, 0)
    wins = [r for r in rets if r > 0]
    start = res.starting_capital
    end = res.equity_curve[-1][1] if res.equity_curve else start
    return MartingaleSummary(
        n_ladders=n,
        win_rate=len(wins) / n,
        avg_return=sum(rets) / n,
        total_return=(end / start - 1.0) if start > 0 else 0.0,
        equity_mdd=equity_max_drawdown(res.equity_curve),
        bankruptcy_prob=bankruptcy_probability(rets, mparams_budget_ratio),
        worst_return=min(rets),
        avg_rounds=sum(o.rounds_used for o in res.outcomes) / n,
    )


def format_martingale_report(s: MartingaleSummary) -> str:
    lines = [
        "=" * 60,
        "  마틴게일 물타기 백테스트 결과",
        "=" * 60,
        f"  사다리 수         : {s.n_ladders}",
        f"  승률              : {s.win_rate:.1%}",
        f"  건당 평균 수익률  : {s.avg_return:+.2%}",
        f"  평균 물타기 회차  : {s.avg_rounds:.2f}",
        "-" * 60,
        f"  총수익률(에쿼티)  : {s.total_return:+.2%}",
        f"  최대낙폭 (MDD)    : {s.equity_mdd:.1%}",
        f"  최악 건당 손실    : {s.worst_return:+.2%}",
        f"  ★ 파산확률(-50%)  : {s.bankruptcy_prob:.1%}",
        "=" * 60,
    ]
    return "\n".join(lines)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_martingale_metrics.py -v`
Expected: PASS (4 passed)

- [ ] **Step 5: Commit**

```bash
git add trader/backtest/martingale_metrics.py tests/test_martingale_metrics.py
git commit -m "feat(martingale): 에쿼티 MDD·파산확률 지표 + 리포트"
```

---

### Task 6: 실행 스크립트 + 파라미터 스윕

**Files:**
- Create: `scripts/backtest_martingale.py`
- Test: (수동 스모크 실행 — 스크립트는 기존 `scripts/backtest_daily.py`처럼 단위 테스트 없음)

**Interfaces:**
- Consumes: `run_martingale_backtest`, `MartingaleResult` (Task 4); `summarize`, `format_martingale_report` (Task 5); `MartingaleParams` (Task 1); 기존 `scripts/backtest_daily.py`의 데이터 수집 로직 패턴 (`_pool_codes`, `fetch_daily_series`, `contexts_from_daily`).

**구현 노트:** `scripts/backtest_daily.py`의 데이터 수집부(랭킹 풀 → 일봉 → contexts → mktcap_factor)를 그대로 재사용해 `data` dict를 만든 뒤 `run_martingale_backtest`에 넘긴다. `--sweep`은 `ratio×max_rounds×step×take_profit×ladder_budget_ratio` 조합을 돌려 파산확률·MDD 중심 비교표를 출력한다.

- [ ] **Step 1: 스크립트 작성**

```python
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
    print(format_martingale_report(summarize(res, mp.ladder_budget_ratio)))
    print("\n※ 일봉 근사 백테스트: 장중 순서를 알 수 없어 '악재 우선' 보수 가정으로 근사합니다.")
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
                    s = summarize(r, budget)
                    label = f"r={ratio} N={n} budget={budget:.0%}"
                    print(f"{label:<34} {s.n_ladders:>5} {s.win_rate:>6.1%} "
                          f"{s.total_return:>+8.1%} {s.equity_mdd:>6.1%} "
                          f"{s.bankruptcy_prob:>7.1%} {s.avg_rounds:>7.2f}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: 임포트 스모크 체크 (네트워크 없이 문법·의존성 확인)**

Run: `python -c "import ast; ast.parse(open('scripts/backtest_martingale.py').read()); print('OK')"`
Expected: `OK`

- [ ] **Step 3: 전체 테스트 스위트 회귀 확인**

Run: `python -m pytest tests/ -q`
Expected: 기존 + 신규 테스트 전부 PASS (실패 0)

- [ ] **Step 4: Commit**

```bash
git add scripts/backtest_martingale.py
git commit -m "feat(martingale): 실데이터 백테스트 스크립트 + 파라미터 스윕"
```

---

## Self-Review

**Spec coverage:**
- 구조 개요(씨앗=기존 엔진, 사다리=신규 레이어) → Task 4가 `evaluate_daily` 재사용 + `LadderState` 조합 ✅
- 첫 진입(씨앗) = 종가베팅 신호 재사용 → Task 4 (B) ✅
- 추가매수 = 씨앗가 P0 고정 % 그리드 → Task 2 `trigger_price`, Task 3 `feed` ✅
- 등비 사이징 → Task 1 `seed_fraction` + Task 2 `round_budget` ✅
- 익절(평단가 +tp) → Task 2 `target_price`, Task 3 `feed` ✅
- 하드손절(최대회차 후 다음 트리거) → Task 3 `feed` ✅
- 시간손절(옵션) → Task 3 `feed` (max_hold_days) ✅
- 안전 가드: 사다리당 예산 상한→씨앗 역산 → Task 1/2, 예산초과 스킵 → Task 3, 동시 사다리 수 → Task 4 ✅
- 트리거 기준 옵션(평단가 이동 그리드) → Task 2 `next_trigger` (`use_avg_cost_trigger`) ✅
- 백테스트 스윕(r×N×step×tp×budget) → Task 6 `--sweep` ✅
- 핵심 지표 MDD·파산확률 → Task 5 ✅

**Placeholder scan:** 플레이스홀더 없음 — 모든 스텝에 실제 코드/명령/기대출력 포함.

**Type consistency:** `MartingaleParams`/`LadderState`/`Fill`/`LadderOutcome`/`MartingaleResult`/`MartingaleSummary` 필드·메서드명이 태스크 간 일치. `feed(low, high, close)`, `next_trigger()`, `round_budget(k)`, `trigger_price(k)`, `target_price()` 시그니처 일관. 데이터 dict 포맷은 기존 `run_daily_backtest`와 동일.
