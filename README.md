# 종가 베팅 자동매매 시스템

국내 주식 **시가 기준 종가 베팅** 전략의 백테스트 → 모의투자 → 실거래 파이프라인.
증권사는 **한국투자증권(KIS) Open API**, 언어는 **Python**.

> 현재 단계: **백테스트** (실제 돈/주문 없음). 전략이 검증되면 모의투자 → 실거래로 확장.

## 전략 규칙 (코드로 구현됨)

| # | 규칙 | 구현 위치 | 동작 |
|---|------|-----------|------|
| 1 | 장 시작 30분 변동성 없으면 당일 탈락 | `strategy/rules.py` `first30_volatility` | 변동성 < 1.5% → 제외 |
| 2 | 상승 후 하락, 시가 이탈하면 진입 금지 | `strategy/strategy.py` | 종가 시가 하회 + 상승이력 → 금지 |
| 3 | 하락해도 시가 지키면 2차 슈팅 기대 | `rules.py` `held_open_on_dip` | 점수 가산 |
| 4 | 시가 깼다가 재돌파 = 세력 개입 | `rules.py` `recovered_after_break` | 점수 가산(높음) |
| 5 | 반등해도 시가 못 뚫으면 진입 보류 | `strategy.py` | 종가 시가 하회 → 보류 |
| 6 | 진입은 장 마감 직전 결정 | `strategy.py` `decision_time` | 15:00 이후 가격 기준 |
| 7 | 거래대금 500억↑, 유통시총 1000~3000억 | `universe/filter.py` | 유니버스 필터 |
| 8 | 역배열 하락주 바닥 예측 금지, 이평선 정배열까지 대기 | `strategy.py` | 역배열 → 진입 차단 |
| + | (확장) 외국인·기관 순매수 = 수급 확인 | `kis_loader.py`·`strategy.py` | 순매수 시 가산, 강한 순매도 시 선택적 차단 |

임계값은 모두 `trader/strategy/params.py` 에서 조정한다.

## 빠른 시작

```bash
# (선택) 가상환경
python3 -m venv .venv && source .venv/bin/activate

# 백테스트는 표준 라이브러리만으로 동작 (의존성 설치 불필요)
python3 scripts/run_backtest.py

# 테스트 (pytest 필요)
pip install -r requirements.txt
python3 -m pytest -q
```

`run_backtest.py` 는 합성 데이터(5가지 장중 시나리오)로 전략을 돌려 규칙이
의도대로 동작하는지 보여준다. 실데이터가 붙으면 같은 엔진을 그대로 사용한다.

## 구조

```
trader/
  config.py             settings.yaml 로더 (KIS키/파라미터/watchlist)
  data/
    models.py           분봉·일봉·종목 메타 (단위: 가격=원, 거래대금/시총=억원)
    kis_loader.py       KIS 일봉→이평선, 당일 분봉 조립, DayData 구성
    recorder.py         분봉 저장/로드 (백테스트 히스토리 누적)
  universe/
    filter.py           Rule 7 유니버스 필터
    screener.py         거래대금·회전율 랭킹 기반 자동 종목 스크리너
  strategy/
    params.py           모든 임계값/파라미터
    rules.py            장중 시가 기준 상태 추적 (Rule 1~5 신호)
    strategy.py         8개 규칙 종합 → 진입 결정 + 확신도 점수
  backtest/
    engine.py           진입/청산 시뮬레이션
    metrics.py          승률·PF·Sharpe 등 성과 지표
    tune.py             파라미터 그리드 튜닝 (train/test 분할)
    sample_data.py      시나리오 기반 합성 데이터 생성기
  live/paper_trader.py  모의투자 트레이더 (진입/청산/손절익절/포지션/체결로그)
  dashboard/            라이브 대시보드 (표준 라이브러리 HTTP 서버)
  broker/kis.py         KIS REST 클라이언트 (시세·순위 조회 + 주문, 재시도 내장)
scripts/
  verify_kis.py         KIS 연결 점검 (토큰+현재가)
  screen.py             자동 종목 스크리닝 → watchlist 생성
  run_backtest.py       백테스트 실행 (합성/적재 분봉)
  backtest_daily.py     실데이터 일봉 근사 백테스트 (분봉 누적 전 임시 점검용)
  tune.py               파라미터 튜닝 실행
  record_today.py       장 마감 후 당일 분봉 적재 (cron 권장)
  paper_trade.py        모의투자 entry/exit/status
  dashboard.py          라이브 대시보드 서버
  setup_cron.sh         일일 워크플로우 cron 등록 (멱등)
tests/                  규칙·로더·튜닝·스크리너·리스크 단위 테스트 (16개)
```

## 라이브 대시보드

```bash
python3 scripts/dashboard.py          # http://127.0.0.1:8787
```
브라우저로 열면 자동 갱신: **보유 포지션 실시간 손익**, **8규칙 진입 신호**,
**관심종목 시가대비/거래대금**, **최근 체결**. 추가 의존성 없음(표준 라이브러리).

## 일일 자동화 (cron)

```bash
bash scripts/setup_cron.sh            # 평일 스케줄 등록 (멱등)
```
등록되는 작업: 08:40 스크리닝 → 09:00~15:59 3분마다 손절/익절 점검 →
15:00 진입 판단 → 15:35 분봉 적재. 기본 dry-run이며, 실제 모의주문은
entry/exit 줄에 `--execute` 추가 후 재실행. (cron은 머신 로컬시간=KST 전제)

## ⚠️ 데이터에 관한 핵심 제약

KIS 분봉 API(`inquire-time-itemchartprice`)는 **당일 데이터만** 준다 (호출당 ~30건,
시간 역순 페이징). 과거 분봉을 길게 주지 않는다. 반면 **일봉**은 과거 수년치를
받을 수 있다(이평선/역배열 판단엔 충분).

이 전략은 분봉이 필수이므로, 분봉 기반 백테스트를 하려면 **오늘부터 매일 분봉을
적재**해 히스토리를 쌓아야 한다:

```bash
# 평일 15:35경 cron 등록 (예시)
35 15 * * 1-5  cd /path/to/trader && python3 scripts/record_today.py
```

적재 데이터가 쌓이면 `--source recorded` 로 실데이터 백테스트/튜닝이 가능하다.

## 워크플로우 (1·2·3)

### 0. 자격증명 (.env)
KIS 키는 `.env`(gitignore됨)의 환경변수로 읽는다. 우선순위: **.env > settings.yaml**.
```
KIS_APP_KEY=...
KIS_APP_SECRET=...
KIS_ACCOUNT_NO=12345678    # 주문 시 필요. 시세조회/dry-run엔 불필요
KIS_PAPER=true             # true=모의투자, false=실거래
```
연결 점검:
```bash
pip install -r requirements.txt
python3 scripts/verify_kis.py          # 토큰 발급 + 현재가 조회로 연결 확인
```

### 1. 실데이터 연동 + 자동 종목 선별
```bash
cp config/settings.example.yaml config/settings.yaml   # 자금/파라미터 (키는 .env)
python3 scripts/screen.py              # 거래대금·시총 조건으로 watchlist 자동 생성
python3 scripts/record_today.py        # 당일 분봉 적재 (매일 누적)
```
`screen.py` 가 만든 `data/watchlist.json` 을 paper_trade·대시보드가 자동 사용한다.

### 2. 파라미터 튜닝
```bash
python3 scripts/tune.py --source sample             # 합성 데이터로 동작 확인
python3 scripts/tune.py --source recorded           # 적재된 실데이터로 튜닝
```
train(앞 70%)에서 고른 조합의 test 성과를 함께 출력해 **과최적화를 점검**한다.
거래 수가 적은 조합(`--min-trades`)은 신뢰하지 말 것.

### 3. 모의투자
```bash
python3 scripts/paper_trade.py exit                 # 장중: 보유기간 충족분 청산 (dry-run)
python3 scripts/paper_trade.py entry                # 15:00 직전: 후보 평가 후 진입 (dry-run)
python3 scripts/paper_trade.py entry --execute      # 실제 모의주문 전송
python3 scripts/paper_trade.py status               # 포지션 확인
```
실시간 분봉을 받아 15:00에 `evaluate()` 로 진입 판단, 모의 계좌 시장가 매수,
`hold_days` 뒤 시가 청산. `settings.yaml` 의 `paper: true` 가 모의투자 도메인을 쓴다.

### 실거래 전환
모의투자로 충분히 검증한 뒤에만: `settings.yaml` `paper: false` + `KISClient(..., allow_live=True)`.
> 실거래 주문은 `place_order` 가 `allow_live` 가드로 잠겨 있다. 비밀값은
> `config/settings.yaml`(.gitignore)에만 둔다.

## 알아둘 한계
- **유통시총**: KIS는 유통시총을 직접 주지 않는다. 상장시총(`hts_avls`)에 watchlist의
  `float_ratio`(유통비율)를 곱해 근사한다. 비율을 모르면 1.0(상장시총 그대로, 보수적).
- **분봉 거래대금**: 봉별 거래대금이 따로 없어 `종가×거래량` 으로 근사한다.
- **백테스트 성과**: 과거일 뿐 미래 보장이 아니다. 슬리피지·체결 가정에 민감하다.
