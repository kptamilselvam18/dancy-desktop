/* DancY global helpers: search, theme, formatting */
(function () {
  const D = (window.DancY = {});
  D.fmt = function (v, dec) {
    if (v === null || v === undefined || Number.isNaN(v)) return '—';
    if (dec === undefined) dec = Math.abs(v) >= 1000 ? 0 : 2;
    return Number(v).toLocaleString('en-IN', { minimumFractionDigits: dec, maximumFractionDigits: dec });
  };
  D.esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  D.json = async (url, opts) => { const r = await fetch(url, opts); if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.statusText); return r.json(); };
  D.csrf = () => (document.querySelector('[name=csrfmiddlewaretoken]') || {}).value || '';

  // Theme toggle (stored per browser)
  document.querySelectorAll('[data-theme-toggle]').forEach((b) => b.addEventListener('click', () => {
    const cur = document.documentElement.dataset.theme ||
      (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
    const next = cur === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem('theme', next); } catch (e) {}
    document.dispatchEvent(new Event('themechange'));
  }));

  // Insert metric names into the query box
  document.querySelectorAll('[data-insert]').forEach((b) => b.addEventListener('click', () => {
    const q = document.querySelector('[data-query]'); if (!q) return;
    const s = q.selectionStart ?? q.value.length;
    const ins = b.dataset.insert + ' ';
    q.value = q.value.slice(0, s) + ins + q.value.slice(q.selectionEnd ?? s);
    q.focus(); q.selectionStart = q.selectionEnd = s + ins.length;
  }));

  D.loadIndices = async (id) => {
    const el = document.getElementById(id);
    try {
      const { indices } = await D.json('/api/indices/');
      el.innerHTML = indices.map((i) => `<div class="idx"><b>${D.esc(i.name)}</b>${D.fmt(i.price)}
        <span class="${i.change >= 0 ? 'up' : 'down'} small">${i.change >= 0 ? '+' : ''}${D.fmt(i.change_pct, 2)}%</span></div>`).join('');
    } catch (e) { el.innerHTML = '<span class="muted small">Index data unavailable</span>'; }
  };
})();

/* Company search autocomplete with keyboard navigation */
document.querySelectorAll('[data-search]').forEach((box) => {
  const input = box.querySelector('input'), list = box.querySelector('.suggest');
  let items = [], idx = -1, timer, seq = 0;
  const render = () => {
    list.hidden = !items.length;
    list.innerHTML = items.map((r, i) => `<li><a href="${r.url}" class="${i === idx ? 'on' : ''}">
      <span>${DancY.esc(r.name)}</span><span class="muted small">${DancY.esc(r.symbol)}</span></a></li>`).join('');
  };
  input.addEventListener('input', () => {
    clearTimeout(timer);
    const q = input.value.trim();
    if (!q) { items = []; render(); return; }
    timer = setTimeout(async () => {
      const my = ++seq;
      const { results } = await DancY.json('/api/search/?q=' + encodeURIComponent(q));
      if (my === seq) { items = results; idx = -1; render(); }
    }, 150);
  });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown') { idx = Math.min(idx + 1, items.length - 1); render(); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { idx = Math.max(idx - 1, 0); render(); e.preventDefault(); }
    else if (e.key === 'Enter') {
      const pick = items[idx] || items[0];
      if (pick) location.href = pick.url;
      else if (input.value.trim()) location.href = '/company/' + encodeURIComponent(input.value.trim().toUpperCase()) + '/';
    } else if (e.key === 'Escape') { items = []; render(); }
  });
  document.addEventListener('click', (e) => { if (!box.contains(e.target)) list.hidden = true; });
  input.addEventListener('focus', () => { if (items.length) list.hidden = false; });
});

(()=>{
 const menu=document.querySelector('.moremenu');
 document.addEventListener('click',e=>{if(menu&&!menu.contains(e.target))menu.open=false});
 document.addEventListener('keydown',e=>{
  if(e.key==='Escape'&&menu)menu.open=false;
  if(e.key==='/'&&!e.ctrlKey&&!e.altKey&&!e.metaKey&&!e.target.closest('input,textarea,select,[contenteditable]')){
   const field=document.querySelector('[data-search] input');
   if(field){e.preventDefault();field.focus()}
  }
 });
 for(const a of document.querySelectorAll('.mainlinks a'))if(a.pathname===location.pathname&&!a.hash)a.setAttribute('aria-current','page');
 const kind=new URLSearchParams(location.search).get('kind');
 for(const a of document.querySelectorAll('.coveragepage a.btn'))if(a.pathname==='/coverage/'&&new URL(a.href).searchParams.get('kind')===kind)a.setAttribute('aria-current','page');
 for(const td of document.querySelectorAll('.coveragepage td'))if(td.textContent.trim()==='✓')td.classList.add('present');
})();

function showUpdatePanel(){
  const panel=document.querySelector('.marketfold');
  if(panel && location.hash==='#updates'){
    panel.open=true;
    document.getElementById('updates')?.scrollIntoView();
  }
}
window.addEventListener('hashchange',showUpdatePanel);
window.addEventListener('DOMContentLoaded',showUpdatePanel);
