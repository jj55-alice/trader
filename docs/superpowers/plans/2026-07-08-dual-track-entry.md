# 이중 트랙 진입 재설계 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 진입 80%를 죽이던 거래대금 측정 불일치를 제거하고, 유동성 구간을 대형(보수·지지)/중소형(공격·돌파) 두 트랙으로 분리해 각각 다른 유니버스 창과 진입 규칙으로 평가한다.

**Architecture:** 순수 함수(트랙 분류기 + 풀데이 거래대금 추정)를 새 모듈에 두고, 기존 `evaluate()`/`passes_universe()`를 두 개의 `StrategyParams` 프로파일(대형/중소형)로 재사용한다. 측정 보정은 라이브 경로(`strategy.evaluate`)에만 넣는다(일봉 백테스트는 이미 풀데이 거래대금을 쓰므로 정합).

**Tech Stack:** Python 3, dataclasses, 표준 라이브러리 + 기존 프로젝트 모듈. 테스트는 pytest.

## Global Constraints

- 단위: 가격 원(KRW), 거래대금/시총 억원.
- `StrategyParams` 확장 필드는 기존 기본값을 유지해 **하위호환**(플래그 off = 현행 동작).
- 표준 라이브러리만. Korean 주석, 기존 모듈 톤에 맞춤.
- 테스트 상단: `sys.path.insert(0, str(Path(__file__).resolve().parent.parent))`.
- 회차/트랙 규약: 트랙 값은 문자열 `"LARGE"` / `"SMALL"`; 어느 트랙도 아니면 `None`.
- 정규장 분수 = **390** (09:00~15:30).
- 측정 보정은 `strategy.evaluate`(분봉 경로)에만. `evaluate_daily`(일봉 백테스트)는 손대지 않는다.

---

### Task 1: 풀데이 거래대금 추정 + 트랙 분류기

**Files:**
- Create: `trader/universe/track.py`
- Test: `tests/test_track.py`

**Interfaces:**
- Produces:
  - `SESSION_MINUTES = 390`
  - `projected_trading_value(cum_value: float, elapsed_minutes: float, session_minutes: int = SESSION_MINUTES) -> float` — 경과 시간 누적 거래대금을 정규장 종일치로 선형 환산. `elapsed_minutes <= 0`이면 `cum_value` 그대로.
  - `classify_track(float_cap: float, projected_value: float, large: StrategyParams, small: StrategyParams) -> str | None` — 대형 프로파일 조건(거래대금·유통시총) 충족 시 `"LARGE"`, 아니면 중소형 프로파일 충족 시 `"SMALL"`, 둘 다 아니면 `None`. 대형 우선.

- [ ] **Step 1: Write the failing test**

```python
"""트랙 분류기 + 풀데이 거래대금 추정 테스트."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.strategy.params import StrategyParams
from trader.universe.track import (
    SESSION_MINUTES, classify_track, projected_trading_value,
)

LARGE = StrategyParams(min_trading_value=500, min_float_cap=3000, max_float_cap=15000)
SMALL = StrategyParams(min_trading_value=150, min_float_cap=500, max_float_cap=3000)


def test_projected_scales_to_full_session():
    # 360분 경과에 360억 → 종일 390억
    assert abs(projected_trading_value(360, 360) - 390) < 1e-6


def test_projected_guards_zero_elapsed():
    assert projected_trading_value(100, 0) == 100


def test_projected_full_session_is_identity():
    assert abs(projected_trading_value(500, SESSION_MINUTES) - 500) < 1e-6


def test_classify_large_when_liquid_and_bigcap():
    assert classify_track(float_cap=8000, projected_value=600, large=LARGE, small=SMALL) == "LARGE"


def test_classify_small_when_midcap():
    assert classify_track(float_cap=1500, projected_value=200, large=LARGE, small=SMALL) == "SMALL"


def test_classify_none_when_too_illiquid():
    # 중소형 거래대금 하한(150) 미달
    assert classify_track(float_cap=1500, projected_value=100, large=LARGE, small=SMALL) is None


def test_classify_none_when_between_windows():
    # 유통시총 3000~15000 사이지만 거래대금이 대형 하한 미달 & 시총이 중소형 상한 초과
    assert classify_track(float_cap=4000, projected_value=200, large=LARGE, small=SMALL) is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_track.py -v`
Expected: FAIL with `ModuleNotFoundError: trader.universe.track`

- [ ] **Step 3: Write minimal implementation**

```python
"""트랙 분류 + 풀데이 거래대금 추정.

측정 불일치 해소: 진입 시점의 '15:00까지 누적 거래대금'을 정규장 종일치로
환산해, 스크리닝이 쓰는 '어제 하루치'와 같은 잣대로 비교한다.
트랙 배정: 대형(보수·지지) 우선, 아니면 중소형(공격·돌파), 둘 다 아니면 None.
"""

from __future__ import annotations

from trader.strategy.params import StrategyParams

SESSION_MINUTES = 390  # 09:00~15:30 정규장


def projected_trading_value(
    cum_value: float, elapsed_minutes: float, session_minutes: int = SESSION_MINUTES
) -> float:
    """경과 시간까지의 누적 거래대금을 종일치로 선형 환산."""
    if elapsed_minutes <= 0:
        return cum_value
    return cum_value * session_minutes / elapsed_minutes


def _fits(profile: StrategyParams, float_cap: float, value: float) -> bool:
    return (
        value >= profile.min_trading_value
        and profile.min_float_cap <= float_cap <= profile.max_float_cap
    )


def classify_track(
    float_cap: float, projected_value: float,
    large: StrategyParams, small: StrategyParams,
) -> str | None:
    """유통시총·추정거래대금으로 트랙 배정. 대형 우선."""
    if _fits(large, float_cap, projected_value):
        return "LARGE"
    if _fits(small, float_cap, projected_value):
        return "SMALL"
    return None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_track.py -v`
Expected: PASS (7 passed)

- [ ] **Step 5: Commit**

```bash
git add trader/universe/track.py tests/test_track.py
git commit -m "feat(track): 풀데이 거래대금 추정 + 대형/중소형 트랙 분류기"
```

---

### Task 2: `require_recover_after_break` 게이트 (중소형 트랙 돌파 필수)

**Files:**
- Modify: `trader/strategy/params.py`
- Modify: `trader/strategy/strategy.py:80-92` (시가 위 통과 직후, 스코어 계산 구간)
- Test: `tests/test_rules.py` (기존 파일에 추가)

**Interfaces:**
- Consumes: 기존 `evaluate`, `IntradayState.recovered_after_break`
- Produces:
  - `StrategyParams.require_recover_after_break: bool = False` — True면 시가 재돌파(세력 개입, Rule 4)가 없을 때 진입 차단.
  - `evaluate`가 이 플래그를 존중: 시가 위 통과 후 `require_recover_after_break and not state.recovered_after_break`면 SKIP.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_rules.py 에 추가 (상단 import·헬퍼는 기존 파일 것 재사용)
from trader.strategy.params import StrategyParams
from trader.strategy.strategy import evaluate


def _daydata_held_open_no_break(make_day):
    """상승 후 시가 지지(재돌파 아님) 하루치를 만든다 — 헬퍼 팩토리 사용."""
    # 이 테스트는 기존 test_rules.py 의 DayData 빌더를 재사용한다.
    ...


def test_require_recover_gate_blocks_without_break(day_builder):
    """중소형 게이트: 재돌파 없으면 차단."""
    # day_builder: 시가 지지형(상승 후 눌림에도 시가 위, broke_below_open=False)
    day = day_builder(pattern="held_open")  # 재돌파 아님
    p = StrategyParams(require_recover_after_break=True,
                       min_trading_value=0, min_float_cap=0, max_float_cap=1e12,
                       min_first30_volatility=0.0)
    d = evaluate(day, p)
    assert d.enter is False
    assert any("재돌파" in r or "세력" in r for r in d.reasons)


def test_require_recover_gate_allows_with_break(day_builder):
    """재돌파(세력 개입)면 게이트 통과."""
    day = day_builder(pattern="recover_after_break")
    p = StrategyParams(require_recover_after_break=True,
                       min_trading_value=0, min_float_cap=0, max_float_cap=1e12,
                       min_first30_volatility=0.0)
    d = evaluate(day, p)
    assert d.enter is True


def test_require_recover_default_off_is_backward_compatible(day_builder):
    """기본값 False면 재돌파 없어도(지지형) 기존처럼 진입 가능."""
    day = day_builder(pattern="held_open")
    p = StrategyParams(min_trading_value=0, min_float_cap=0, max_float_cap=1e12,
                       min_first30_volatility=0.0)
    d = evaluate(day, p)
    assert d.enter is True
```

> **구현자 주의:** `tests/test_rules.py`에 이미 DayData를 만드는 헬퍼/픽스처가 있다. 위 `day_builder`는 그 파일의 기존 빌더에 맞춰 조정하라(패턴: 상승 후 시가 지지 = held_open, 시가 깼다 회복 = recover_after_break). 없으면 기존 테스트에서 쓰는 방식대로 MinuteBar 리스트로 DayData를 구성하라. 핵심 단언은 그대로 유지: 게이트 on+재돌파 없음 → SKIP, on+재돌파 → ENTER, off → ENTER.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_rules.py -k require_recover -v`
Expected: FAIL with `TypeError: ... unexpected keyword argument 'require_recover_after_break'`

- [ ] **Step 3: Write minimal implementation**

`trader/strategy/params.py` — Rule 8 근처에 필드 추가:

```python
    # --- 트랙 게이트: 시가 재돌파(세력 개입) 필수 (중소형 트랙용) ---
    require_recover_after_break: bool = False
```

`trader/strategy/strategy.py` — 시가 위 통과 직후(현재 80~92행, `score = 0.0` 다음의 재돌파/지지 분기 계산 뒤) 게이트 삽입:

```python
    # ---- 트랙 게이트: 재돌파(세력 개입) 필수 ----
    if params.require_recover_after_break and not state.recovered_after_break:
        reasons.append("재돌파(세력 개입) 미확인 → 중소형 트랙 진입 차단")
        return Decision(False, score, decision_price, vol, reasons)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_rules.py -v`
Expected: PASS (기존 + 신규 3건)

- [ ] **Step 5: Commit**

```bash
git add trader/strategy/params.py trader/strategy/strategy.py tests/test_rules.py
git commit -m "feat(strategy): require_recover_after_break 게이트 (중소형 돌파 필수)"
```

---

### Task 3: 라이브 경로 거래대금 추정 보정 (측정 불일치 제거)

**Files:**
- Modify: `trader/strategy/strategy.py:32-56` (evaluate: 유니버스 검사부)
- Test: `tests/test_screener_risk.py` (기존 파일에 추가) 또는 `tests/test_rules.py`

**Interfaces:**
- Consumes: `projected_trading_value` (Task 1), `IntradayState.cum_value`, `params.decision_time`
- Produces: `evaluate`가 `passes_universe`에 **추정 종일 거래대금**을 넘긴다. 경과 분수 = 첫 분봉 시각 → 마지막 decision 분봉 시각(분). 분봉이 1개뿐이거나 경과 0이면 원값 사용.

**구현 노트:** decision 분봉 루프에서 첫 분봉 `ts`와 마지막 decision 분봉 `ts`를 잡아 경과 분수를 계산한다. `passes_universe` 시그니처는 그대로 두고, 넘기는 값만 `projected_trading_value(state.cum_value, elapsed_min)`으로 바꾼다.

- [ ] **Step 1: Write the failing test**

```python
# 신규 파일 tests/test_projected_universe.py
"""라이브 경로 거래대금 추정 보정 테스트."""

from __future__ import annotations

import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.data.models import DailyContext, DayData, MinuteBar, StockMeta
from trader.strategy.params import StrategyParams
from trader.strategy.strategy import evaluate


def _rising_day(cum_value_per_bar: float, n_bars: int) -> DayData:
    """09:00부터 n_bars 분봉, 완만 상승(시가 위 유지)·각 봉 거래대금 동일."""
    start = datetime.combine(date(2025, 6, 2), time(9, 0))
    bars = []
    price = 10000.0
    for i in range(n_bars):
        o = price
        price = price * 1.001  # 완만 상승
        h, l, c = price * 1.002, o * 0.999, price
        bars.append(MinuteBar(start + timedelta(minutes=i), o, h, l, c, 100, cum_value_per_bar))
    meta = StockMeta("000000", "테스트", float_market_cap=1000)
    daily = DailyContext(trade_date=date(2025, 6, 2), prev_close=10000,
                         ma5=10000, ma20=9900, ma60=9800)
    return DayData(meta=meta, trade_date=date(2025, 6, 2), bars=bars, daily=daily)


def test_projection_lets_borderline_name_pass():
    # 360분 동안 봉당 1억 → 누적 360억. 하한 390억이면 raw로는 탈락,
    # 추정(360*390/360=390)으로는 통과.
    day = _rising_day(cum_value_per_bar=1.0, n_bars=360)
    p = StrategyParams(min_trading_value=390, min_float_cap=0, max_float_cap=1e12,
                       min_first30_volatility=0.0, decision_time=time(15, 0))
    d = evaluate(day, p)
    # 유니버스에서 '거래대금 부족'으로 컷되지 않아야 한다
    assert not any("거래대금 부족" in r for r in d.reasons)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_projected_universe.py -v`
Expected: FAIL — raw 누적 360억 < 390억 이라 "거래대금 부족" 사유가 남는다.

- [ ] **Step 3: Write minimal implementation**

`trader/strategy/strategy.py` evaluate 내 유니버스 검사부. decision 루프에서 경과 분수를 계산하도록 수정:

```python
    # Rule 6: 진입 판단은 decision_time 까지의 정보만 사용
    decision_price = day.open_price
    decision_bars = []
    first_ts = None
    last_ts = None
    for bar in day.bars:
        if bar.ts.time() > params.decision_time:
            break
        if first_ts is None:
            first_ts = bar.ts
        last_ts = bar.ts
        state.update(bar)
        decision_price = bar.close
        decision_bars.append(bar)
    state.finalize()

    vol = intraday_vol(decision_bars, fallback=params.vol_fallback)
    reasons: list[str] = []

    # 측정 불일치 제거: 누적 거래대금을 정규장 종일치로 환산해 검사
    elapsed_min = (last_ts - first_ts).total_seconds() / 60.0 if first_ts and last_ts else 0.0
    from trader.universe.track import projected_trading_value
    proj_value = projected_trading_value(state.cum_value, elapsed_min)

    ok_univ, why = passes_universe(day.meta, proj_value, params)
    if not ok_univ:
        reasons.append(why)
        return Decision(False, 0.0, decision_price, vol, reasons)
```

> 기존 `passes_universe(day.meta, state.cum_value, params)` 호출을 위 `proj_value` 버전으로 교체한다. import는 파일 상단으로 올려도 된다.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_projected_universe.py tests/test_rules.py -v`
Expected: PASS (신규 통과 + 기존 회귀 없음)

- [ ] **Step 5: Commit**

```bash
git add trader/strategy/strategy.py tests/test_projected_universe.py
git commit -m "fix(strategy): 진입 거래대금을 종일 추정치로 환산 (측정 불일치 제거)"
```

---

### Task 4: 트랙 프로파일 설정 로더

**Files:**
- Modify: `trader/config.py` (load_track_params 추가)
- Modify: `config/settings.example.yaml` (tracks 섹션 추가)
- Test: `tests/test_config_tracks.py`

**Interfaces:**
- Consumes: `load_strategy_params`, `StrategyParams`
- Produces:
  - `load_track_params(path=DEFAULT_PATH) -> dict[str, StrategyParams]` — `{"LARGE": ..., "SMALL": ...}`. 베이스는 `strategy:` 블록, 각 트랙은 `tracks.large` / `tracks.small` 오버라이드. `tracks:` 섹션이 없으면 스펙 제안값으로 폴백(LARGE: min_trading_value=500, float 3000~15000; SMALL: min_trading_value=150, float 500~3000, require_recover_after_break=True, hold_days=1).

- [ ] **Step 1: Write the failing test**

```python
"""트랙 프로파일 로더 테스트."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.config import load_track_params


def test_load_track_params_fallback_defaults(tmp_path):
    # settings.yaml 없음 → 스펙 제안값 폴백
    profiles = load_track_params(tmp_path / "none.yaml")
    assert set(profiles) == {"LARGE", "SMALL"}
    large, small = profiles["LARGE"], profiles["SMALL"]
    assert large.min_trading_value == 500 and large.min_float_cap == 3000 and large.max_float_cap == 15000
    assert small.min_trading_value == 150 and small.min_float_cap == 500 and small.max_float_cap == 3000
    assert small.require_recover_after_break is True
    assert large.require_recover_after_break is False


def test_load_track_params_yaml_override(tmp_path):
    y = tmp_path / "settings.yaml"
    y.write_text(
        "strategy:\n  hold_days: 1\n"
        "tracks:\n"
        "  large:\n    min_trading_value: 800\n    hold_days: 2\n"
        "  small:\n    min_trading_value: 120\n    require_recover_after_break: true\n"
    )
    profiles = load_track_params(y)
    assert profiles["LARGE"].min_trading_value == 800
    assert profiles["LARGE"].hold_days == 2
    assert profiles["SMALL"].min_trading_value == 120
    assert profiles["SMALL"].require_recover_after_break is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_config_tracks.py -v`
Expected: FAIL with `ImportError: cannot import name 'load_track_params'`

- [ ] **Step 3: Write minimal implementation**

`trader/config.py`에 추가 (기존 `load_strategy_params` 패턴 재사용):

```python
# 트랙 폴백 기본값 (스펙 제안값)
_TRACK_DEFAULTS = {
    "large": {"min_trading_value": 500, "min_float_cap": 3000, "max_float_cap": 15000,
              "require_recover_after_break": False, "hold_days": 2},
    "small": {"min_trading_value": 150, "min_float_cap": 500, "max_float_cap": 3000,
              "require_recover_after_break": True, "hold_days": 1},
}


def _apply_overrides(base: StrategyParams, ov: dict) -> StrategyParams:
    fields = {f.name for f in dataclasses.fields(base)}
    clean = {}
    for k, v in ov.items():
        if k not in fields:
            continue
        if k == "decision_time":
            hh, mm = str(v).split(":")
            clean[k] = time(int(hh), int(mm))
        else:
            clean[k] = v
    return dataclasses.replace(base, **clean)


def load_track_params(path: Path = DEFAULT_PATH) -> dict[str, StrategyParams]:
    """대형/중소형 트랙 프로파일 로드. 베이스=strategy 블록, 트랙별 오버라이드."""
    base = load_strategy_params(path)
    tracks = (_load_yaml(path).get("tracks", {}) or {})
    out: dict[str, StrategyParams] = {}
    for key, up in (("LARGE", "large"), ("SMALL", "small")):
        ov = dict(_TRACK_DEFAULTS[up])          # 폴백 기본
        ov.update(tracks.get(up, {}) or {})     # yaml 오버라이드 우선
        out[key] = _apply_overrides(base, ov)
    return out
```

`config/settings.example.yaml` — `strategy:` 다음, `trading:` 앞에 추가:

```yaml
# 이중 트랙 진입: 유동성 구간별로 유니버스·규칙을 분리
tracks:
  large:              # 대형(보수·지지)
    min_trading_value: 500     # 억원 (종일 추정 기준)
    min_float_cap: 3000
    max_float_cap: 15000
    require_recover_after_break: false
    hold_days: 2
  small:              # 중소형(공격·돌파)
    min_trading_value: 150
    min_float_cap: 500
    max_float_cap: 3000
    require_recover_after_break: true   # 시가 재돌파(세력) 필수
    hold_days: 1
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_config_tracks.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: Commit**

```bash
git add trader/config.py config/settings.example.yaml tests/test_config_tracks.py
git commit -m "feat(config): 대형/중소형 트랙 프로파일 로더 + settings 예시"
```

---

### Task 5: WatchItem 트랙 태그 + 이중 창 스크리너

**Files:**
- Modify: `trader/live/paper_trader.py:50-54` (WatchItem에 track 필드)
- Modify: `trader/universe/screener.py` (두 프로파일로 스크린 + 태그)
- Modify: `trader/config.py:85-114` (save/load_watchlist가 track 왕복)
- Test: `tests/test_screener_risk.py` (기존 파일에 추가)

**Interfaces:**
- Consumes: `classify_track` (Task 1), `load_track_params` (Task 4)
- Produces:
  - `WatchItem.track: str = ""` — 스크리너가 배정한 트랙(`"LARGE"`/`"SMALL"`), 없으면 빈 문자열.
  - `screen(client, large, small, float_ratio=1.0, rankings=("3","4")) -> list[ScreenResult]` — 시그니처 변경: 단일 `params` 대신 두 프로파일. 각 후보를 `classify_track`으로 배정, 트랙 없는 종목은 제외. `ScreenResult`에 `track: str` 필드 추가.
  - `to_watchlist`가 `track`을 `WatchItem`에 전달.
  - `save_watchlist`/`load_watchlist`가 `track` 필드를 JSON에 포함/복원(없으면 "").

**구현 노트:** 스크리너의 거래대금(`acml_tr_pbmn`, 어제 종일)은 이미 종일치이므로 추정 보정 불필요 — `classify_track`에 그대로 넘긴다(라이브 진입과 같은 잣대).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_screener_risk.py 에 추가
from trader.strategy.params import StrategyParams
from trader.universe.screener import ScreenResult, screen, to_watchlist


class _FakeClient:
    def __init__(self, rows):
        self._rows = rows
    def volume_rank(self, blng):
        return self._rows


def _row(code, name, price, shares, trval_won):
    return {"mksc_shrn_iscd": code, "hts_kor_isnm": name,
            "stck_prpr": price, "lstn_stcn": shares, "acml_tr_pbmn": trval_won}


def test_screen_tags_tracks():
    LARGE = StrategyParams(min_trading_value=500, min_float_cap=3000, max_float_cap=15000)
    SMALL = StrategyParams(min_trading_value=150, min_float_cap=500, max_float_cap=3000)
    EOK = 1e8
    rows = [
        # 대형: 시총 8000억, 거래대금 600억
        _row("111", "대형종목", 10000, int(8000*EOK/10000), 600*EOK),
        # 중소형: 시총 1500억, 거래대금 200억
        _row("222", "중소형종목", 5000, int(1500*EOK/5000), 200*EOK),
        # 탈락: 거래대금 100억(중소형 하한 미달)
        _row("333", "미달종목", 3000, int(1000*EOK/3000), 100*EOK),
    ]
    results = screen(_FakeClient(rows), LARGE, SMALL, rankings=("3",))
    by_code = {r.code: r for r in results}
    assert by_code["111"].track == "LARGE"
    assert by_code["222"].track == "SMALL"
    assert "333" not in by_code
    wl = to_watchlist(results)
    assert {w.code: w.track for w in wl} == {"111": "LARGE", "222": "SMALL"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_screener_risk.py -k track -v`
Expected: FAIL — `screen` 시그니처 불일치 / `ScreenResult.track` 없음.

- [ ] **Step 3: Write minimal implementation**

`trader/live/paper_trader.py` WatchItem:

```python
@dataclass
class WatchItem:
    code: str
    name: str
    float_ratio: float = 1.0
    track: str = ""   # 스크리너 배정 트랙 ("LARGE"/"SMALL"), 없으면 ""
```

`trader/universe/screener.py` — `ScreenResult`에 `track: str` 추가, `screen` 재작성:

```python
@dataclass
class ScreenResult:
    code: str
    name: str
    trading_value: float
    market_cap: float
    float_cap: float
    price: float
    track: str = ""


def screen(
    client: KISClient,
    large: StrategyParams,
    small: StrategyParams,
    float_ratio: float = 1.0,
    rankings: tuple[str, ...] = ("3", "4"),
) -> list[ScreenResult]:
    """랭킹 풀을 모아 트랙별 유니버스로 분류. 거래대금 내림차순."""
    from trader.universe.track import classify_track

    pool: dict[str, dict] = {}
    for blng in rankings:
        try:
            for r in client.volume_rank(blng):
                code = r.get("mksc_shrn_iscd")
                if code:
                    pool[code] = r
        except Exception as e:  # noqa: BLE001
            print(f"  ⚠️ 랭킹({blng}) 조회 실패: {e}")

    results: list[ScreenResult] = []
    for code, r in pool.items():
        name = r.get("hts_kor_isnm", code)
        if _is_excluded(name):
            continue
        price = float(r.get("stck_prpr", 0) or 0)
        shares = float(r.get("lstn_stcn", 0) or 0)
        trval = float(r.get("acml_tr_pbmn", 0) or 0) / EOK
        mktcap = price * shares / EOK
        float_cap = mktcap * float_ratio
        track = classify_track(float_cap, trval, large, small)
        if track is None:
            continue
        results.append(ScreenResult(code, name, trval, mktcap, float_cap, price, track))

    results.sort(key=lambda x: x.trading_value, reverse=True)
    return results


def to_watchlist(results: list[ScreenResult], float_ratio: float = 1.0) -> list[WatchItem]:
    return [WatchItem(r.code, r.name, float_ratio=float_ratio, track=r.track) for r in results]
```

`trader/config.py` — save/load_watchlist가 track 왕복:

```python
# save_watchlist 내 dict 컴프리헨션에 "track": w.track 추가
# load_watchlist 의 WatchItem(...) 에 track=str(it.get("track", "")) 추가
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_screener_risk.py -v`
Expected: PASS (기존 + 신규)

- [ ] **Step 5: Commit**

```bash
git add trader/live/paper_trader.py trader/universe/screener.py trader/config.py tests/test_screener_risk.py
git commit -m "feat(screener): 이중 창 스크린 + WatchItem 트랙 태그 왕복"
```

---

### Task 6: PaperTrader 트랙별 진입 + 슬롯 배분

**Files:**
- Modify: `trader/live/paper_trader.py` (evaluate_watchlist/run_entry)
- Modify: `scripts/paper_trade.py` (트랙 프로파일 + 슬롯 주입)
- Test: `tests/test_paper_trader_tracks.py`

**Interfaces:**
- Consumes: `load_track_params` (Task 4), `WatchItem.track` (Task 5), `classify_track`/`projected_trading_value`(간접)
- Produces:
  - `PaperTrader.__init__`가 단일 `params` 대신 트랙 프로파일 dict를 받도록 확장: 새 인자 `track_params: dict[str, StrategyParams] | None = None`, `track_slots: dict[str, int] | None = None`. 하위호환: `track_params`가 None이면 기존 단일 `params`로 동작(모든 종목을 `params`로 평가, 기존 슬롯 로직).
  - `evaluate_watchlist`가 각 `WatchItem`을 자기 트랙 프로파일로 평가(태그 없으면 분류기로 배정, 그래도 없으면 스킵). 트랙 미설정 시 기본 `params`.
  - `run_entry`가 트랙별 슬롯 한도(`track_slots`, 예: `{"LARGE":3,"SMALL":2}`)를 각각 존중해 진입.

**구현 노트:** 종목별 트랙 결정 우선순위: (1) `WatchItem.track`이 있으면 그것, (2) 없으면 `classify_track`(그러려면 유통시총·추정거래대금 필요 — meta.float_market_cap + day의 추정거래대금). 단순화를 위해 스크리너가 태그를 이미 붙였다고 가정하고, 태그 없으면 기본 `params`로 평가(하위호환). 슬롯: `track_slots` 없으면 기존 `max_positions` 단일 풀.

- [ ] **Step 1: Write the failing test**

```python
"""PaperTrader 트랙별 진입/슬롯 테스트."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.live.paper_trader import PaperTrader, PositionStore, WatchItem
from trader.strategy.params import StrategyParams
from trader.strategy.strategy import Decision


class _StubTrader(PaperTrader):
    """evaluate_watchlist를 스텁으로 대체해 슬롯 배분만 검증."""
    def __init__(self, decisions, **kw):
        super().__init__(**kw)
        self._decisions = decisions  # list[(WatchItem, Decision)]
    def evaluate_watchlist(self, watchlist, trade_date, record=True):
        return self._decisions


def _dec(enter, score):
    return Decision(enter=enter, score=score, price=10000, daily_vol=0.03, reasons=[])


def test_run_entry_respects_per_track_slots(tmp_path):
    store = PositionStore(tmp_path / "pos.json")
    items = [
        (WatchItem("A", "a", track="LARGE"), _dec(True, 2.0)),
        (WatchItem("B", "b", track="LARGE"), _dec(True, 1.5)),
        (WatchItem("C", "c", track="LARGE"), _dec(True, 1.0)),  # 대형 슬롯 2 초과분
        (WatchItem("D", "d", track="SMALL"), _dec(True, 2.0)),
        (WatchItem("E", "e", track="SMALL"), _dec(True, 1.0)),
    ]
    t = _StubTrader(
        decisions=items,
        client=None, params=StrategyParams(), capital=1e7,
        dry_run=True, store=store,
        track_slots={"LARGE": 2, "SMALL": 2},
    )
    bought = t.run_entry([w for w, _ in items], date(2025, 6, 2))
    # 대형 2개(A,B), 중소형 2개(D,E) — C는 대형 슬롯 초과로 제외
    assert set(bought) == {"A", "B", "D", "E"}
    assert "C" not in bought
```

> 구현자 주의: `run_entry`의 dry-run 경로도 `bought`에 코드를 append해야 이 테스트가 성립한다(기존 코드가 이미 그렇게 동작). `_order`/`_resolve_fill`는 dry-run이라 부작용 없음.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_paper_trader_tracks.py -v`
Expected: FAIL — `track_slots` 인자 없음 / 슬롯 분리 미구현.

- [ ] **Step 3: Write minimal implementation**

`trader/live/paper_trader.py` `__init__`에 인자 추가:

```python
        track_params: dict[str, StrategyParams] | None = None,
        track_slots: dict[str, int] | None = None,
    ) -> None:
        ...
        self.track_params = track_params
        self.track_slots = track_slots
```

`evaluate_watchlist` — 종목별 트랙 프로파일 선택:

```python
    def _params_for(self, w: WatchItem) -> StrategyParams:
        if self.track_params and w.track in self.track_params:
            return self.track_params[w.track]
        return self.params

    # evaluate_watchlist 내부: d = evaluate(day, self._params_for(w))
```

`run_entry` — 트랙별 슬롯 배분:

```python
    def run_entry(self, watchlist, trade_date):
        evals = self.evaluate_watchlist(watchlist, trade_date)
        for w, d in evals:
            print(f"  [{w.code} {w.name}] {d}")
        held = set(self.store.positions)
        enters = [(w, d) for w, d in evals if d.enter and w.code not in held]
        enters.sort(key=lambda x: x[1].score, reverse=True)

        bought: list[str] = []
        if self.track_slots:
            # 트랙별로 남은 슬롯만큼 진입
            held_by_track: dict[str, int] = {}
            for pos in self.store.positions.values():
                held_by_track[pos.get("track", "")] = held_by_track.get(pos.get("track", ""), 0) + 1
            taken: dict[str, int] = {}
            for w, d in enters:
                cap = self.track_slots.get(w.track, 0)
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
```

`_buy_one` — 기존 `run_entry`의 종목별 매수 블록(사이징→주문→체결→기록)을 추출한 헬퍼. `store.open` 시 `track`도 저장:

```python
    def _buy_one(self, w: WatchItem, d, trade_date) -> bool:
        p = self._params_for(w)
        if p.use_vol_sizing:
            qty = vol_target_qty(price=d.price, daily_vol=d.daily_vol, capital=self.capital,
                                 target_vol_ratio=p.vol_target_ratio,
                                 max_ratio=p.vol_max_ratio, min_ratio=p.vol_min_ratio)
        else:
            alloc = self.capital / self.max_positions
            qty = int(math.floor(alloc / d.price)) if d.price > 0 else 0
        if qty <= 0:
            return False
        ok, odno = self._order(w.code, qty, side="buy")
        if not ok:
            return False
        fill_price, fill_qty = self._resolve_fill(odno, w.code, d.price, qty)
        if not self.dry_run:
            self.store.open(w.code, trade_date, fill_price, fill_qty, name=w.name)
            self.store.positions[w.code]["track"] = w.track  # 트랙 기록
            self.store.save()
            self._log_trade("buy", w.code, w.name, fill_qty, fill_price,
                            reason=f"[{w.track}] score {d.score:+.2f}")
        print(f"  매수: {w.code} {w.name} {fill_qty}주 @ {fill_price:,.0f} "
              f"([{w.track}] score {d.score:+.2f})")
        return True
```

> `PositionStore.open`은 이미 dict를 저장하므로, 위처럼 open 후 track 키를 추가하고 save한다. (open 시그니처를 바꿔도 되지만 최소 변경 유지.)

`scripts/paper_trade.py` — 트랙 프로파일/슬롯 주입:

```python
    from trader.config import load_track_params  # 상단
    track_params = load_track_params()
    trader = PaperTrader(
        client=client, params=params, capital=tcfg["capital"],
        max_positions=tcfg["max_positions"], dry_run=not args.execute,
        track_params=track_params,
        track_slots={"LARGE": 3, "SMALL": 2},
    )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_paper_trader_tracks.py tests/ -q`
Expected: 신규 PASS + 전체 회귀 없음.

- [ ] **Step 5: Commit**

```bash
git add trader/live/paper_trader.py scripts/paper_trade.py tests/test_paper_trader_tracks.py
git commit -m "feat(paper): 트랙별 프로파일 평가 + 트랙 슬롯 배분"
```

---

### Task 7: 통합 스모크 + 스크린 스크립트 정합 + cron 문서

**Files:**
- Modify: `scripts/screen.py` (load_track_params 사용)
- Modify: `scripts/setup_cron.sh` (주석: 개선 검증 후 --execute)
- Test: 수동 임포트 스모크 + 전체 스위트

**구현 노트:** `scripts/screen.py`가 단일 `params` 대신 `load_track_params()`의 두 프로파일로 `screen()`을 호출하도록 바꾼다. 출력에 트랙 컬럼 추가.

- [ ] **Step 1: screen.py 수정**

```python
    from trader.config import load_track_params  # 상단
    profiles = load_track_params()
    results = screen(quote_client, profiles["LARGE"], profiles["SMALL"], float_ratio=args.float_ratio)
    # 출력 루프에 r.track 컬럼 추가
```

`scripts/setup_cron.sh` — 상단 주의 주석에 한 줄 추가:

```bash
#   - 이중 트랙 진입 도입 후, dry-run 으로 대형/중소형 양쪽 ENTER 를
#     signals.jsonl 로 확인한 뒤에만 --execute 로 전환하라.
```

- [ ] **Step 2: 임포트/문법 스모크**

Run: `python -c "import ast; ast.parse(open('scripts/screen.py').read()); ast.parse(open('scripts/paper_trade.py').read()); print('OK')"`
Expected: `OK`

- [ ] **Step 3: 비KIS 임포트 해석 확인**

Run: `python -c "from trader.config import load_track_params; from trader.universe.screener import screen; from trader.universe.track import classify_track, projected_trading_value; from trader.live.paper_trader import PaperTrader, WatchItem; print('imports OK')"`
Expected: `imports OK`

- [ ] **Step 4: 전체 스위트 회귀**

Run: `python -m pytest tests/ -q`
Expected: 전부 PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/screen.py scripts/setup_cron.sh
git commit -m "feat(screen): 트랙 프로파일로 스크린 + cron 롤아웃 주석"
```

---

## Self-Review

**Spec coverage:**
- 0단계 측정 불일치 제거 → Task 1(추정 함수) + Task 3(evaluate 보정) ✅
- 대형/중소형 트랙 정의(유니버스 창) → Task 1(분류기) + Task 4(프로파일) ✅
- 진입 규칙 차이(재돌파 필수) → Task 2 게이트 ✅
- 슬롯 분리(3/2) → Task 6 track_slots ✅
- 스크리닝 정합(트랙 태그) → Task 5 ✅
- 롤아웃(--execute는 마지막, 문서) → Task 7 + setup_cron 주석 ✅
- 하위호환(플래그 off/track_params None = 현행) → Task 2·6에 명시 ✅

**Placeholder scan:** Task 2 테스트의 `day_builder`는 기존 `tests/test_rules.py` 빌더에 맞추라는 지시와 함께 대체 방법(MinuteBar로 DayData 구성)을 명시 — 구현자가 확정할 실제 코드 경로 제공. 그 외 플레이스홀더 없음.

**Type consistency:** `classify_track`/`projected_trading_value`(Task1) 시그니처가 Task3·5에서 동일 사용. `WatchItem.track`(Task5) → `_params_for`/`run_entry`(Task6) 일치. `load_track_params -> dict[str,StrategyParams]`(Task4) → Task6·7 사용 일치. `screen(client, large, small, ...)`(Task5) → Task7 호출 일치. `StrategyParams.require_recover_after_break`(Task2) → Task4 프로파일·Task2 evaluate 일치.
