"""config/settings.yaml 로더. 비밀값(KIS 키)과 운영 설정을 한 곳에서 읽는다."""

from __future__ import annotations

import dataclasses
import os
from datetime import time
from pathlib import Path

from trader.broker.kis import KISConfig
from trader.live.paper_trader import WatchItem
from trader.strategy.params import StrategyParams

DEFAULT_PATH = Path("config/settings.yaml")
DEFAULT_ENV = Path(".env")


def load_dotenv(path: Path = DEFAULT_ENV) -> None:
    """.env 의 KEY=VALUE 를 환경변수로 로드 (이미 설정된 값은 유지). 의존성 없음."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)  # 값에 '=' 포함(base64 시크릿) 대응
        os.environ.setdefault(key.strip(), value.strip())


def _load_yaml(path: Path) -> dict:
    if not path.exists():
        return {}  # 없으면 빈 설정 → 전략/매매는 기본값. (PyYAML 불필요)
    try:
        import yaml
    except ImportError as e:  # pragma: no cover
        raise ImportError("설정 로드에 PyYAML 필요: pip install pyyaml") from e
    return yaml.safe_load(path.read_text()) or {}


def load_kis_config(path: Path = DEFAULT_PATH) -> KISConfig:
    """KIS 자격증명 로드. 우선순위: 환경변수(.env) > settings.yaml.

    환경변수: KIS_APP_KEY, KIS_APP_SECRET, KIS_ACCOUNT_NO,
              KIS_ACCOUNT_PROD(기본 01), KIS_PAPER(기본 true).
    계좌번호는 주문 시에만 필요하므로 시세조회/dry-run 단계에선 비어 있어도 된다.
    """
    load_dotenv()
    app_key = os.environ.get("KIS_APP_KEY")
    app_secret = os.environ.get("KIS_APP_SECRET")
    if app_key and app_secret:
        return KISConfig(
            app_key=app_key,
            app_secret=app_secret,
            account_no=os.environ.get("KIS_ACCOUNT_NO", ""),
            account_prod=os.environ.get("KIS_ACCOUNT_PROD", "01"),
            paper=os.environ.get("KIS_PAPER", "true").lower() != "false",
        )
    # 폴백: settings.yaml
    k = _load_yaml(path).get("kis", {})
    return KISConfig(
        app_key=k["app_key"],
        app_secret=k["app_secret"],
        account_no=str(k.get("account_no", "")),
        account_prod=str(k.get("account_prod", "01")),
        paper=bool(k.get("paper", True)),
    )


def load_strategy_params(path: Path = DEFAULT_PATH) -> StrategyParams:
    s = _load_yaml(path).get("strategy", {}) or {}
    overrides: dict = {}
    base = StrategyParams()
    for f in dataclasses.fields(base):
        if f.name in s and f.name != "decision_time":
            overrides[f.name] = s[f.name]
    if "decision_time" in s:  # "15:00" → time
        hh, mm = str(s["decision_time"]).split(":")
        overrides["decision_time"] = time(int(hh), int(mm))
    return dataclasses.replace(base, **overrides)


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


WATCHLIST_JSON = Path("data/watchlist.json")


def save_watchlist(items: list[WatchItem], path: Path = WATCHLIST_JSON) -> None:
    """스크리너가 만든 watchlist를 JSON으로 저장 (config.load_watchlist가 우선 사용)."""
    import json

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            [
                {"code": w.code, "name": w.name, "float_ratio": w.float_ratio, "track": w.track}
                for w in items
            ],
            ensure_ascii=False,
            indent=2,
        )
    )


def load_watchlist(path: Path = DEFAULT_PATH) -> list[WatchItem]:
    """watchlist 로드. 우선순위: data/watchlist.json(스크리너 산출) > settings.yaml."""
    import json

    if WATCHLIST_JSON.exists():
        items = json.loads(WATCHLIST_JSON.read_text())
    else:
        items = _load_yaml(path).get("watchlist", []) or []
    return [
        WatchItem(
            code=str(it["code"]),
            name=it.get("name", str(it["code"])),
            float_ratio=float(it.get("float_ratio", 1.0)),
            track=str(it.get("track", "")),
        )
        for it in items
    ]


def load_trading_config(path: Path = DEFAULT_PATH) -> dict:
    t = _load_yaml(path).get("trading", {}) or {}
    slots = t.get("track_slots") or {"LARGE": 3, "SMALL": 2}
    track_slots = {str(k): int(v) for k, v in slots.items()}
    return {
        "capital": float(t.get("capital", 10_000_000)),
        "max_positions": int(t.get("max_positions", 5)),
        # 트랙별 동시 보유 슬롯. 합이 max_positions와 같도록 설정하는 것을 권장
        # (합 > max_positions면 전체 한도가 우선, 합 < max_positions면 슬롯이 우선).
        "track_slots": track_slots,
    }
