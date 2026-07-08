"""대시보드 HTML (자체 완결, 외부 의존성 없음)."""

PAGE_HTML = r"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>종가베팅 트레이더 대시보드</title>
<style>
  :root { --bg:#0d1117; --card:#161b22; --line:#30363d; --fg:#c9d1d9; --mut:#8b949e;
          --up:#3fb950; --down:#f85149; --accent:#58a6ff; }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--fg);
         font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }
  header { display:flex; align-items:baseline; gap:16px; flex-wrap:wrap;
           padding:14px 20px; border-bottom:1px solid var(--line); }
  h1 { font-size:18px; margin:0; }
  .pill { background:var(--card); border:1px solid var(--line); border-radius:999px;
          padding:2px 10px; color:var(--mut); font-size:12px; }
  .wrap { padding:18px 20px; display:grid; gap:18px;
          grid-template-columns:repeat(auto-fit,minmax(420px,1fr)); }
  .card { background:var(--card); border:1px solid var(--line); border-radius:10px;
          padding:14px 16px; }
  .card h2 { font-size:14px; margin:0 0 10px; color:var(--mut);
             text-transform:uppercase; letter-spacing:.5px; }
  table { width:100%; border-collapse:collapse; }
  th,td { text-align:right; padding:6px 8px; border-bottom:1px solid var(--line);
          white-space:nowrap; }
  th:first-child,td:first-child { text-align:left; }
  th { color:var(--mut); font-weight:600; font-size:12px; }
  .up { color:var(--up); } .down { color:var(--down); } .mut { color:var(--mut); }
  .big { font-size:26px; font-weight:700; }
  .tag { font-size:11px; padding:1px 7px; border-radius:5px; }
  .tag.enter { background:rgba(63,185,80,.15); color:var(--up); border:1px solid var(--up); }
  .tag.skip { background:rgba(139,148,158,.12); color:var(--mut); border:1px solid var(--line); }
  .empty { color:var(--mut); padding:8px; }
  footer { padding:10px 20px; color:var(--mut); font-size:12px; }
  .dot { display:inline-block; width:8px; height:8px; border-radius:50%; background:var(--up);
         margin-right:6px; animation:blink 2s infinite; }
  @keyframes blink { 50%{opacity:.3;} }
</style>
</head>
<body>
<header>
  <h1>종가베팅 트레이더</h1>
  <span class="pill" id="domain">—</span>
  <span class="pill" id="account">—</span>
  <span class="pill"><span class="dot"></span><span id="ts">연결 중…</span></span>
  <span style="margin-left:auto" id="total"></span>
</header>

<div class="wrap">
  <div class="card" style="grid-column:1/-1">
    <h2>보유 포지션 (실시간 손익)</h2>
    <table id="pos"><thead><tr>
      <th>종목</th><th>수량</th><th>진입가</th><th>현재가</th><th>수익률</th><th>평가손익</th><th>진입일</th>
    </tr></thead><tbody></tbody></table>
    <div class="empty" id="pos-empty" hidden>보유 포지션 없음</div>
  </div>

  <div class="card">
    <h2>진입 신호 (8규칙 평가) <span class="mut" id="sig-ts"></span></h2>
    <table id="sig"><thead><tr>
      <th>종목</th><th>판정</th><th>점수</th><th>가격</th><th>사유</th>
    </tr></thead><tbody></tbody></table>
    <div class="empty" id="sig-empty">평가 대기 중… (최초 로딩에 수십 초)</div>
  </div>

  <div class="card">
    <h2>관심종목 실시간</h2>
    <table id="watch"><thead><tr>
      <th>종목</th><th>현재가</th><th>시가대비</th><th>전일대비</th><th>거래대금</th><th>시총</th>
    </tr></thead><tbody></tbody></table>
    <div class="empty" id="watch-empty" hidden>관심종목 없음 (screen.py 실행)</div>
  </div>

  <div class="card" style="grid-column:1/-1">
    <h2>최근 체결</h2>
    <table id="trades"><thead><tr>
      <th>시각</th><th>구분</th><th>종목</th><th>수량</th><th>가격</th><th>수익률</th><th>사유</th>
    </tr></thead><tbody></tbody></table>
    <div class="empty" id="trades-empty" hidden>체결 내역 없음</div>
  </div>

  <div class="card" style="grid-column:1/-1">
    <h2>평가 이력 (진입 시도 기록)</h2>
    <table id="sighist"><thead><tr>
      <th>시각</th><th>종목</th><th>판정</th><th>점수</th><th>가격</th><th>변동성</th><th>이유</th>
    </tr></thead><tbody></tbody></table>
    <div class="empty" id="sighist-empty" hidden>평가 이력 없음 (paper_trade.py entry 실행 후 기록됨)</div>
  </div>
</div>
<footer>status 7초 · signals 90초 자동 갱신 · 가격은 모의투자 도메인 기준일 수 있음</footer>

<script>
const won = n => (n||0).toLocaleString('ko-KR', {maximumFractionDigits:0});
const pct = n => ((n>=0?'+':'') + (100*(n||0)).toFixed(2) + '%');
const cls = n => n>0?'up':(n<0?'down':'mut');

function fill(id, rows, render) {
  const tb = document.querySelector('#'+id+' tbody');
  const emp = document.getElementById(id+'-empty');
  tb.innerHTML = '';
  if (!rows || !rows.length) { if(emp) emp.hidden=false; return; }
  if (emp) emp.hidden = true;
  rows.forEach(r => { const tr=document.createElement('tr'); tr.innerHTML=render(r); tb.appendChild(tr); });
}

async function loadStatus() {
  try {
    const s = await (await fetch('/api/status')).json();
    document.getElementById('domain').textContent = s.domain;
    document.getElementById('account').textContent = '계좌 ' + s.account;
    document.getElementById('ts').textContent = s.ts.replace('T',' ');
    document.getElementById('total').innerHTML =
      '평가손익 <span class="big '+cls(s.total_pnl)+'">'+won(s.total_pnl)+'원</span> '
      + '<span class="'+cls(s.total_ret)+'">('+pct(s.total_ret)+')</span>';
    fill('pos', s.positions, p =>
      '<td>'+p.name+'<span class="mut"> '+p.code+'</span></td><td>'+won(p.qty)+'</td>'
      +'<td>'+won(p.entry)+'</td><td>'+won(p.current)+'</td>'
      +'<td class="'+cls(p.ret)+'">'+pct(p.ret)+'</td>'
      +'<td class="'+cls(p.pnl)+'">'+won(p.pnl)+'</td><td class="mut">'+p.entry_date+'</td>');
    fill('watch', s.watch, w =>
      '<td>'+w.name+'<span class="mut"> '+w.code+'</span></td><td>'+won(w.price)+'</td>'
      +'<td class="'+cls(w.vs_open)+'">'+pct(w.vs_open)+'</td>'
      +'<td class="'+cls(w.vs_prev)+'">'+pct(w.vs_prev)+'</td>'
      +'<td>'+won(w.trading_value)+'억</td><td class="mut">'+won(w.market_cap)+'억</td>');
    fill('trades', s.trades, t =>
      '<td class="mut">'+(t.ts||'').replace('T',' ')+'</td>'
      +'<td class="'+(t.side==='buy'?'up':'down')+'">'+(t.side==='buy'?'매수':'매도')+(t.dry_run?'*':'')+'</td>'
      +'<td>'+(t.name||t.code)+'</td><td>'+won(t.qty)+'</td><td>'+won(t.price)+'</td>'
      +'<td class="'+cls(t.return)+'">'+(t.return!=null?pct(t.return):'-')+'</td>'
      +'<td class="mut">'+(t.reason||'')+'</td>');
    fill('sighist', s.signal_history||[], r => {
      const allReasons = (r.reasons||[]).join(' · ');
      const lastReason = (r.reasons||[]).slice(-1)[0] || '';
      return '<td class="mut">'+(r.ts||'').replace('T',' ')+'</td>'
        +'<td>'+r.name+'<span class="mut"> '+r.code+'</span></td>'
        +'<td><span class="tag '+(r.enter?'enter':'skip')+'">'+(r.enter?'✓ 진입':'✗ 보류')+'</span></td>'
        +'<td class="'+(r.score>0?'up':'mut')+'">'+(r.score>=0?'+':'')+r.score.toFixed(2)+'</td>'
        +'<td>'+won(r.price)+'</td>'
        +'<td class="mut">'+(r.daily_vol?(100*r.daily_vol).toFixed(1)+'%':'-')+'</td>'
        +'<td class="mut" style="text-align:left;max-width:320px;overflow:hidden;text-overflow:ellipsis" title="'+allReasons+'">'+lastReason+'</td>';
    });
  } catch(e) { document.getElementById('ts').textContent = '오류: '+e; }
}

async function loadSignals() {
  try {
    const s = await (await fetch('/api/signals')).json();
    document.getElementById('sig-ts').textContent = '· '+s.ts.replace('T',' ').slice(11);
    fill('sig', s.signals, r =>
      '<td>'+r.name+'<span class="mut"> '+r.code+'</span></td>'
      +'<td><span class="tag '+(r.enter?'enter':'skip')+'">'+(r.enter?'진입':'보류')+'</span></td>'
      +'<td class="'+cls(r.score)+'">'+(r.score>=0?'+':'')+r.score.toFixed(2)+'</td>'
      +'<td>'+won(r.price)+'</td><td class="mut" style="text-align:left">'+r.reason+'</td>');
  } catch(e) {}
}

loadStatus(); loadSignals();
setInterval(loadStatus, 7000);
setInterval(loadSignals, 90000);
</script>
</body>
</html>"""
