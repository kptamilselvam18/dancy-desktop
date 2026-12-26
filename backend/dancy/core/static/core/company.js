/* Company page: loads live data from the API and renders each section. */
(function () {
  const { fmt, esc, json } = DancY;
  const app = document.getElementById('app');
  const SYM = app.dataset.symbol, AUTH = app.dataset.auth === '1';
  const $ = (id) => document.getElementById(id);
  const api = (p) => `/api/company/${encodeURIComponent(SYM)}/${p}`;
  const cr = (v) => (v == null ? '—' : 'Rs ' + fmt(v, 0) + ' Cr');
  const rs = (v) => (v == null ? '—' : 'Rs ' + fmt(v));
  const pc = (v) => (v == null ? '—' : fmt(v, 2) + ' %');

  function renderHeader(d) {
    const q = d.quote;
    document.title = `${d.name} share price | DancY`;
    $('name').textContent = d.name;
    $('price').textContent = rs(q.price);
    const up = (q.change || 0) >= 0;
    $('chg').innerHTML = q.change == null ? '' :
      `<span class="${up ? 'up' : 'down'}">${up ? '▲' : '▼'} ${fmt(Math.abs(q.change))} (${fmt(q.change_pct, 2)}%)</span>`;
    $('asof').textContent = q.source === 'NSE MCP' ? ' · NSE MCP · ' + q.asof : q.saved ? ' · Saved snapshot ' + new Date(q.saved).toLocaleDateString('en-IN') : ' · updated ' + new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' });
    const site = d.website ? `<a href="${esc(d.website)}" target="_blank" rel="noopener">${esc(d.website.replace(/^https?:\/\//, ''))}</a>` : '';
    $('tags').innerHTML = [`NSE: ${esc(d.symbol)}`, d.isin && `ISIN ${esc(d.isin)}`,
      esc(d.sector), esc(d.industry), site].filter(Boolean).join(' · ');
    const about = $('about');
    about.textContent = d.about || 'No description available.';
    about.classList.remove('muted');
    about.title = 'Click to expand';
    about.onclick = () => about.classList.toggle('open');
  }

  function renderRatios(d) {
    const m = d.metrics;
    const items = [
      ['Market Cap', cr(m.market_cap)], ['Current Price', rs(m.current_price)],
      ['High / Low', `${rs(m.high_52w)} / ${fmt(m.low_52w)}`], ['Stock P/E', fmt(m.pe)],
      ['Book Value', rs(m.book_value)], ['Dividend Yield', pc(m.dividend_yield)],
      ['ROCE', pc(m.roce)], ['ROE', pc(m.roe)], ['Face Value', rs(d.face_value)],
      ['Price to Book', fmt(m.pb)], ['Debt to Equity', fmt(m.debt_to_equity)], ['EPS', rs(m.eps)],
      ['Sales (TTM)', cr(m.sales)], ['Profit (TTM)', cr(m.net_profit)], ['OPM', pc(m.opm)],
      ['Insider estimate', pc(m.promoter_holding)], ['PEG Ratio', fmt(m.peg)], ['1Y Return', pc(m.return_1y)],
    ];
    $('topRatios').innerHTML = items.map(([k, v]) => `<li><span>${k}</span><span>${v}</span></li>`).join('');
    const li = (a) => a.length ? a.map((x) => `<li>${esc(x)}</li>`).join('') : '<li class="muted">Nothing notable.</li>';
    $('pros').innerHTML = li(d.pros);
    $('cons').innerHTML = li(d.cons);
  }

  function renderGrowth(groups) {
    $('growth').innerHTML = groups.map((g) => `<table><tr><th colspan="2">${esc(g.title)}</th></tr>${
      g.items.map(([k, v]) => `<tr><td>${esc(k)}:</td><td class="r">${v == null ? '—' : fmt(v, 0) + '%'}</td></tr>`).join('')}</table>`).join('');
  }

  function renderPeers(d) {
    const cols = [['current_price', 'CMP Rs'], ['pe', 'P/E'], ['market_cap', 'Mar Cap Cr'], ['dividend_yield', 'Div Yld %'],
      ['net_profit', 'NP TTM Cr'], ['sales', 'Sales TTM Cr'], ['roce', 'ROCE %'], ['roe', 'ROE %'], ['debt_to_equity', 'D/E']];
    $('peerInfo').textContent = d.industry ? `Industry: ${d.industry}` : '';
    if (!d.peers.length) { $('peerTable').innerHTML = '<tr><td class="muted">Peers appear once the industry universe is refreshed.</td></tr>'; return; }
    const syms = d.peers.map((p) => p.symbol).slice(0, 6).join(',');
    $('peerInfo').innerHTML += ` · <a href="/compare/?s=${encodeURIComponent(syms)}">Compare in detail</a>`;
    $('peerTable').innerHTML = `<thead><tr><th>S.No.</th><th>Name</th>${cols.map((c) => `<th class="r">${c[1]}</th>`).join('')}</tr></thead><tbody>` +
      d.peers.map((p, i) => `<tr${p.symbol === SYM ? ' class="strong"' : ''}><td>${i + 1}</td><td><a href="/company/${p.symbol}/">${esc(p.name)}</a></td>${
        cols.map((c) => `<td class="r">${fmt(p[c[0]])}</td>`).join('')}</tr>`).join('') + '</tbody>';
  }

  const COLORS = { Promoters: '#4f46e5', Institutions: '#10b981', 'Public & Others': '#f59e0b' };
  function renderHolders(h) {
    if (!h) { $('holders').innerHTML = '<p class="muted">Shareholding data unavailable.</p>'; return; }
    const keys = Object.keys(COLORS);
    $('holders').innerHTML = `<div><div class="bar">${keys.map((k) => `<span style="width:${h[k]}%;background:${COLORS[k]}"></span>`).join('')}</div>
      ${keys.map((k) => `<div class="hrow"><span><span class="dot" style="background:${COLORS[k]}"></span>${k}</span><b>${fmt(h[k], 2)}%</b></div>`).join('')}</div>
      <p class="muted small">Latest holding split from Yahoo Finance. The promoter field is an insider estimate and may differ from NSE filings.${
        h.institutions_count ? ` ${fmt(h.institutions_count, 0)} institutions hold shares.` : ''}</p>`;
  }

  const STRONG = ['Operating Profit', 'Net Profit', 'Total Liabilities', 'Total Assets', 'Net Cash Flow'];
  function renderTable(el, t) {
    if (!t || !t.rows.length) { el.innerHTML = '<p class="muted">Not available for this company.</p>'; return; }
    const cell = (v, kind) => v == null ? '—' : kind === 'pct' ? fmt(v, 0) + '%' :
      kind === 'days' ? fmt(v, 0) : kind === 'eps' ? fmt(v, 2) : fmt(v, 0);
    el.innerHTML = `<table class="tbl data"><thead><tr><th></th>${t.periods.map((p) => `<th class="r">${p}</th>`).join('')}</tr></thead><tbody>${
      t.rows.map((r) => `<tr class="${STRONG.includes(r.name) ? 'strong' : ''}${r.kind === 'pct' ? ' pctrow' : ''}"><td>${esc(r.name)}</td>${
        r.values.map((v) => `<td class="r">${cell(v, r.kind)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;

    const choices=t.rows.filter(r=>r.values.filter(Number.isFinite).length>1);
    if(!choices.length)return;
    const panel=document.createElement('details');
    panel.style.margin='12px 0';
    panel.innerHTML='<summary style="cursor:pointer">Fundamental trends and changes</summary><select style="padding:7px;margin:10px 0" aria-label="Financial metric"></select><div></div>';
    const picker=panel.querySelector('select'), box=panel.querySelector('div');
    choices.forEach((r,i)=>picker.add(new Option(r.name,i)));
    function draw(){
      const row=choices[picker.selectedIndex], nums=row.values.filter(Number.isFinite);
      const min=Math.min(0,...nums), max=Math.max(0,...nums);
      const x=v=>100*(v-min)/(max-min||1);
      box.innerHTML='<table class="tbl"><thead><tr><th>Period</th><th>Value</th><th>Change from previous period</th><th style="width:35%">Trend</th></tr></thead><tbody>'+row.values.map((v,i)=>{
        const prev=row.values[i-1], valid=Number.isFinite(v);
        let delta='—';
        if(valid && Number.isFinite(prev)){
          if(row.kind==='pct') delta=fmt(v-prev,2)+' pp';
          else if(prev>0) delta=fmt((v/prev-1)*100,2)+'%';
          else delta=fmt(v-prev,2)+' absolute';
        }
        return '<tr><td>'+esc(t.periods[i])+'</td><td>'+cell(v,row.kind)+'</td><td>'+delta+'</td><td>'+(valid?'<div style="height:10px;background:var(--chip)"><div style="height:100%;margin-left:'+Math.min(x(v),x(0))+'%;width:'+Math.abs(x(v)-x(0))+'%;background:var(--'+(v<0?'down':'accent')+')"></div></div>':'')+'</td></tr>';
      }).join('')+'</tbody></table>';
    }
    picker.onchange=draw; draw(); el.prepend(panel);
  }

  function renderDocs(d) {
    $('news').innerHTML = d.news.length ? d.news.map((n) => `<li><a href="${esc(n.url)}" target="_blank" rel="noopener">${esc(n.title)}</a>
      <br><span class="muted small">${esc(n.source)} ${esc(n.date)}</span></li>`).join('') : '<li class="muted">No recent news.</li>';
    $('corpActions').innerHTML = d.actions.length ? d.actions.map((a) => `<li><b>${esc(a.type)}</b> ${esc(a.detail)}
      <span class="muted small" style="float:right">${esc(a.date)}</span></li>`).join('') : '<li class="muted">No dividends or splits on record.</li>';
  }

  let chart, chartRequest=0;
  function drawLocal(canvas,h,message,caption){
    const ctx=canvas.getContext('2d'), last=h.close.length-1;
    const lines=[[h.close,css('--accent')],[h.dma50,'#f59e0b'],[h.dma200,'#10b981']];
    const prices=lines.flatMap(([values])=>values.filter(Number.isFinite));
    const low=Math.min(...prices),high=Math.max(...prices),span=high-low||1;
    const volume=Math.max(1,...h.volume.filter(Number.isFinite));
    let w;
    function draw(i){
      const scale=window.devicePixelRatio||1;
      w=Math.max(120,canvas.parentElement.clientWidth-78);
      canvas.style.width='100%';canvas.style.height='100%';
      canvas.width=(w+78)*scale;canvas.height=300*scale;
      ctx.scale(scale,scale);ctx.font='12px Segoe UI';
      const x=j=>8+j*w/last,y=v=>215-195*(v-low)/span;
      for(let j=0;j<=4;j++){
        const v=low+span*j/4;
        ctx.fillStyle=css('--line');ctx.fillRect(8,y(v),w,1);
        ctx.fillStyle=css('--muted');ctx.fillText(fmt(v,1),w+14,y(v)+4);
      }
      ctx.fillText(h.dates[0],8,292);ctx.fillText(h.dates[last],w-55,292);
      ctx.fillStyle='rgba(130,140,165,.45)';
      h.volume.forEach((v,j)=>ctx.fillRect(x(j),270,Math.max(1,w/last*.7),-42*v/volume));
      for(const [values,color] of lines){
        ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=values===h.close?2:1.4;
        values.forEach((v,j)=>{if(Number.isFinite(v))ctx.lineTo(x(j),y(v));});ctx.stroke();
      }
      if(Number.isInteger(i)){
        ctx.fillStyle=css('--muted');ctx.fillRect(x(i),12,1,258);
        message.textContent=h.dates[i]+' | INR '+fmt(h.close[i])+' | Volume '+fmt(h.volume[i])+' | 50 DMA '+fmt(h.dma50[i])+' | 200 DMA '+fmt(h.dma200[i]);
      }else message.textContent=caption;
    }
    const observer=new ResizeObserver(()=>draw());
    observer.observe(canvas.parentElement);
    canvas.onpointermove=e=>draw(Math.max(0,Math.min(last,Math.round((e.offsetX-8)*last/w))));
    canvas.onpointerleave=()=>draw();
    draw();
    return {destroy(){observer.disconnect();canvas.onpointermove=canvas.onpointerleave=null;ctx.clearRect(0,0,canvas.width,canvas.height);canvas.removeAttribute('style');}};
  }
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  async function loadChart(period) {
    const canvas = $('priceChart');
    let message = $('chartNotice');
    if (!message) {
      message = document.createElement('p'); message.id='chartNotice';
      canvas.before(message);
    }
    const request=++chartRequest;
    message.textContent='Loading price history...';
    let h;
    try { h = await json(api('chart/?period=' + period)); } catch (e) { h=null; }
    if(request!==chartRequest)return;
    if(chart){chart.destroy();chart=null;}
    canvas.parentElement.hidden=!(h?.close?.length>=2);
    if(canvas.parentElement.hidden){
      message.textContent='No saved price series available. Select a period to retry the live feed.';
      return;
    }
    const caption=(h.saved?'Saved history (available dates only)':'Price history')+' | '+h.dates[0]+' to '+h.dates.at(-1);
    message.textContent=caption;
    if(!window.Chart){chart=drawLocal(canvas,h,message,caption);return;}
    const line = (data, color, w) => ({ type: 'line', data, borderColor: color, borderWidth: w, pointRadius: 0, yAxisID: 'y', spanGaps: true, tension: 0.1 });
    const cfg = {
      data: { labels: h.dates, datasets: [
        { ...line(h.close, css('--accent'), 2), label: 'Price' },
        { ...line(h.dma50, '#f59e0b', 1.2), label: '50 DMA' },
        { ...line(h.dma200, '#10b981', 1.2), label: '200 DMA' },
        { type: 'bar', label: 'Volume', data: h.volume, backgroundColor: 'rgba(156,163,175,.35)', yAxisID: 'v' },
      ] },
      options: { responsive: true, maintainAspectRatio: false, animation: false,
        interaction: { mode: 'index', intersect: false },
        plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${fmt(c.raw)}` } } },
        scales: {
          x: { ticks: { maxTicksLimit: 8, color: css('--muted') }, grid: { display: false } },
          y: { position: 'right', ticks: { color: css('--muted') }, grid: { color: css('--line') } },
          v: { position: 'left', display: false, max: Math.max(...h.volume.filter(Boolean)) * 4 },
        } },
    };
    if (chart) chart.destroy();
    chart = new Chart($('priceChart'), cfg);
  }
  document.querySelectorAll('#periods button').forEach((b) => b.addEventListener('click', () => {
    document.querySelectorAll('#periods button').forEach((x) => x.classList.toggle('on', x === b));
    loadChart(b.dataset.p);
  }));
  document.addEventListener('themechange', () => loadChart(document.querySelector('#periods .on').dataset.p));

  function setupUser(d) {
    const w = $('watch');
    w.hidden = false;
    const label = (on) => { w.textContent = on ? '✓ Following' : '+ Follow'; };
    label(d.watching);
    w.onclick = async () => {
      if (!AUTH) { location.href = '/login/?next=' + encodeURIComponent(location.pathname); return; }
      const r = await json(api('watch/'), { method: 'POST', headers: { 'X-CSRFToken': DancY.csrf() } });
      label(r.watching);
    };
    if (AUTH && $('noteText')) {
      $('noteText').value = d.note || '';
      $('saveNote').onclick = async () => {
        const body = new URLSearchParams({ text: $('noteText').value });
        await json(api('note/'), { method: 'POST', body, headers: { 'X-CSRFToken': DancY.csrf() } });
        $('noteMsg').textContent = 'Saved';
        setTimeout(() => ($('noteMsg').textContent = ''), 2000);
      };
    }
  }

  // Refresh the live price every 60s while the tab is visible
  setInterval(async () => {
    if (document.hidden) return;
    try { const { quote } = await json(api('quote/')); if (quote && window._lastSummary) {
      window._lastSummary.quote = quote; renderHeader(window._lastSummary); } } catch (e) {}
  }, 60000);

  (async function main() {
    const status=$('refresh-stock');
    const initial=JSON.parse($('initial-stock').textContent);
    const savedTables=JSON.parse($('initial-statements').textContent);
    const showTables=f=>document.querySelectorAll('[data-table]').forEach(el=>renderTable(el,f?.[el.dataset.table]));
    const quoteRequest=json(api('quote/?priority=1'));
    if(initial){
      window._lastSummary=initial;
      renderHeader(initial);renderRatios(initial);
    }
    if(savedTables)showTables(savedTables);
    let latest;
    quoteRequest.then(({quote})=>{
      if(!quote)return;
      latest=quote;
      const d=window._lastSummary;
      if(d){
        d.quote=quote;d.metrics.current_price=quote.price;
        renderHeader(d);renderRatios(d);
      }else{
        $('price').textContent=rs(quote.price);
        $('asof').textContent=quote.asof||'Quote received';
      }
      status.textContent='Quote received';
    }).catch(()=>{});
    // Allow the priority quote to populate the NSE cache without blocking other panels.
    const summary=Promise.race([quoteRequest.catch(()=>null),new Promise(resolve=>setTimeout(resolve,1500))])
      .then(()=>json(api('?ticket='+encodeURIComponent(app.dataset.ticket))));
    json(api('financials/?priority=1')).then(f=>{
      if(Object.keys(f).length || !savedTables)showTables(f);
    }).catch(()=>{if(!savedTables)showTables({});});
    loadChart('1y');
    json(api('documents/')).then(renderDocs).catch(()=>{});
    try {
      const d=await summary;
      const fallback=!!d.quote.saved;
      if(latest){d.quote=latest;d.metrics.current_price=latest.price;}
      window._lastSummary=d;
      renderHeader(d);renderRatios(d);renderGrowth(d.growth);renderPeers(d);renderHolders(d.holders);setupUser(d);
      status.textContent=fallback?(latest?'Saved fundamentals':'Showing saved data'):'';
    } catch(e) {
      status.textContent=initial?'Refresh failed. Saved figures available.':'Financial data unavailable';
      $('about').textContent='Could not refresh financial details. Try again later.';
    }
  })();
})();
