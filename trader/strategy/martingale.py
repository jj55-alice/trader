"""마틴게일 물타기 사다리.

기존 종가베팅 신호(evaluate_daily)로 씨앗을 넣고, 그 위에 물타기 사다리를 얹는다.
씨앗 = 0회차, 추가매수 = 1..N회차(N = max_rounds). 물타기 트리거는 씨앗가 P0 기준
고정 % 그리드, 익절은 평균단가 기준, 최대 회차 소진 후 다음 트리거를 깨면 하드손절.

경고: 마틴게일은 승률은 높으나 꼬리 리스크가 파산급이다. 하드손절과 예산 상한이
진입 규칙보다 중요하다. 핵심 지표는 수익률이 아니라 MDD·파산확률이다.
"""

from __future__ import annotations

from dataclasses import dataclass, field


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

    def _close(self, price: float, reason: str) -> None:
        self.closed = True
        self.exit_price = price
        self.exit_reason = reason

    def feed(self, open_price: float, low: float, high: float, close: float) -> None:
        """하루치 일봉(시가/저가/고가/종가)으로 사다리를 진행한다.

        일봉 근사이므로 장중 순서를 알 수 없다. 보수적으로 '악재 우선'
        (저가 먼저)으로 추가매수/손절을 처리한 뒤 익절을 본다.

        주의(V-day, I4): 하루 동안 저가를 찍고(추가매수) 다시 고가로
        반등해(익절) 같은 봉 안에서 두 이벤트가 모두 유리하게 발생하는
        경우, 일봉만으로는 장중 순서를 알 수 없어 이 함수는 두 이벤트를
        모두 그대로 반영한다(추가매수 후 즉시 익절 가능). 실제로는 이런
        '양방향 유리' 결과가 항상 나오지는 않으므로, 이런 날의 익절 결과는
        낙관적일 수 있다.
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
        # 시가가 트리거보다 낮게 갭하락 출발했다면 stop이 아니라 (더 불리한)
        # 시가에 체결된다 — 손절이 항상 트리거가로 체결된다는 낙관을 제거.
        if self.next_round > self.params.max_rounds:
            stop = self.next_trigger()
            if low <= stop:
                self._close(min(open_price, stop), "STOP")
                return

        # ③ 고가가 익절가 도달 시 익절
        if high >= self.target_price():
            self._close(self.target_price(), "TAKE_PROFIT")
            return

        # ④ 시간 손절 (옵션)
        if self.params.max_hold_days and self.days_held >= self.params.max_hold_days:
            self._close(close, "TIME")


def open_ladder(
    entry_price: float, budget: float, params: MartingaleParams
) -> LadderState:
    """씨앗(0회차)을 체결한 사다리 상태를 만든다."""
    st = LadderState(params=params, entry_price=entry_price, budget=budget)
    amount = st.round_budget(0)
    st.fills.append(Fill(0, entry_price, amount, amount / entry_price))
    return st
