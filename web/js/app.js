// The application shell: menu, routing, search, help, tour and the Update data job.
import { $, $$, api, names, esc, icon, state, store, forget, brief, ago, daysOld, glossary, terms, MEANING, WORDS, tag, day, num, toast } from './core.js';
import { logo } from './icons.js';
import { PAGES, views } from './pages.js';

const main = $('#main');
const NAV = [['Overview', ['dashboard', 'market', 'daily']], ['Invest and trade', ['swing', 'intraday', 'companies', 'derivatives', 'ipo', 'funds', 'bonds']], ['Portfolio', ['holdings', 'analysis', 'risk', 'practice']], ['Research', ['forecasts', 'news', 'patterns', 'strategies', 'simulator', 'predictions']], ['Tools', ['calculator', 'exchange', 'sources', 'audit', 'phone', 'settings']]];
const OLD = { today: 'dashboard', paper: 'practice', opportunities: 'patterns', options: 'calculator', assets: 'daily', 'assets/swing': 'swing', 'assets/intraday': 'intraday', 'assets/companies': 'companies', 'assets/ipo': 'ipo', 'assets/funds': 'funds', 'assets/bonds': 'bonds', 'assets/options': 'derivatives', 'assets/portfolio': 'holdings', 'assets/forecasts': 'forecasts', 'assets/events': 'news', 'assets/checks': 'sources' };
$('#logo').innerHTML = logo('/');
$('#shut').innerHTML = icon('close'); $('#fold').innerHTML = icon('collapse'); $('#findicon').innerHTML = $('#sicon').innerHTML = icon('search'); $('#help').innerHTML = icon('help'); $$('dialog .x').forEach(b => b.innerHTML = icon('close'));
const face = () => { const dark = theme.now === 'dark', b = $('#theme'), text = `Switch to ${dark ? 'light' : 'dark'} mode`; b.innerHTML = icon(dark ? 'sun' : 'moon'); b.title = text; b.setAttribute('aria-label', text); };
$('#theme').onclick = theme.toggle; addEventListener('quantx:theme', face); face();
$('#year').textContent = new Date().getFullYear();

const saved = () => { try { return new Set(JSON.parse(store.get('groups') ?? '["Tools"]')); } catch { return new Set(['Tools']); } };
const shutGroups = saved();
$('#nav').innerHTML = NAV.map(([g, l]) => `<details data-g="${g}" ${shutGroups.has(g) ? '' : 'open'}><summary><span>${g}</span>${icon('chevron')}</summary>${l.map(k => `<a href="#${k}" title="${PAGES[k].name}">${icon(k)}<span>${PAGES[k].name}</span></a>`).join('')}</details>`).join('');
$$('#nav summary').forEach(s => s.onclick = () => { const g = s.parentNode.dataset.g; s.parentNode.open ? shutGroups.add(g) : shutGroups.delete(g); store.set('groups', JSON.stringify([...shutGroups])); });
$('#tabs').innerHTML = [['dashboard', 'Home'], ['daily', 'Research'], ['practice', 'Practice']].map(([k, t]) => `<a href="#${k}">${icon(k)}${t}</a>`).join('') + `<button data-search>${icon('search')}Search</button><button data-menu>${icon('menu')}Menu</button>`;
const menu = open => { document.body.classList.toggle('open', open); $('#shade').hidden = !open; if (open) $('#nav a[aria-current]')?.focus(); };
$('[data-menu]').onclick = () => menu(true); $('#shut').onclick = $('#shade').onclick = () => menu(false);
$('#side').addEventListener('click', e => { if (e.target.closest('a')) menu(false); });
const mini = on => { document.body.classList.toggle('mini', on); store.set('mini', on ? '1' : ''); $('#fold').setAttribute('aria-label', on ? 'Expand the menu' : 'Collapse the menu'); };
mini(!!store.get('mini')); $('#fold').onclick = () => mini(!document.body.classList.contains('mini'));

// Routing. Each view returns its content; a slow one never overwrites the page the reader has moved on to.
let turn = 0;
const where = () => { let h; try { h = decodeURIComponent(location.hash.slice(1)); } catch { h = '?'; } const k = Object.hasOwn(OLD, h) ? OLD[h] : h || 'dashboard', [v, ...x] = k.split('/'); return Object.hasOwn(PAGES, v) ? [v, x.join('/')] : ['lost', h]; };
const LOST = { title: 'Page not found', lead: 'QuantX has no page at this address.' };
export async function show(keep = false) {
  const me = ++turn, [k, arg] = where(), P = PAGES[k] ?? LOST, y = scrollY;
  $$('#nav a, #tabs a').forEach(a => a.hash === '#' + (P.under ?? k) ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
  const g = $('#nav a[aria-current]')?.closest('details'); if (g) g.open = true;
  if (g && innerWidth >= 1000) { const n = $('#nav'), a = $('a[aria-current]', n).getBoundingClientRect(), b = n.getBoundingClientRect(); if (a.top < b.top || a.bottom > b.bottom) n.scrollTop += a.top - b.top - b.height / 2; }
  document.title = `${k !== 'lost' && arg || P.title} · QuantX AI`;
  main.setAttribute('aria-busy', 'true');
  const wait = keep ? 0 : setTimeout(() => { if (me === turn) main.innerHTML = '<div class="skel" role="status" aria-label="Loading"><i style="height:40px;width:44%"></i><i style="height:20px;width:70%"></i><i style="height:180px"></i><i style="height:260px"></i></div>'; }, 120);
  const slow = keep ? 0 : setTimeout(() => { if (me === turn) $('.skel')?.insertAdjacentHTML('afterbegin', '<p class="note">Still loading. QuantX may be reading a large file or starting up.</p>'); }, 5000);
  let v;
  try { v = P === LOST ? { html: `<div class="row"><a class="btn primary" href="#dashboard">Open the dashboard</a><button class="btn" data-search>${icon('search')}Search QuantX</button></div>` } : await views[k](arg); } catch (e) { v = { broken: e.message }; }
  clearTimeout(wait); clearTimeout(slow);
  if (me !== turn) return;
  if (v.broken) {
    main.innerHTML = `<div class="head"><div><h1>${P.title}</h1></div></div><div class="grid"><section class="card"><h2>This page could not load</h2><p style="margin:8px 0 16px">${esc(v.broken)}</p><button class="btn primary" id="again">${icon('refresh')}Try again</button></section></div>`;
    $('#again').onclick = () => { forget(); show(); };
  } else {
    main.innerHTML = `<header class="head"><div><h1>${v.title ?? P.title}</h1><p class="lead">${v.lead ?? P.lead}</p>${v.stamps ? `<div class="stamps">${v.stamps}</div>` : ''}</div><div class="side">${v.side ?? ''}${P.lists && v.lists !== false ? `<label>Stock list<select id="uni"><option value="nifty200">NIFTY 200</option><option value="nifty50">NIFTY 50</option></select></label>` : ''}</div></header>${P.how ? `<div class="how">${icon('info')}<p>${P.how}</p></div>` : ''}${v.html}${P.next ? `<div class="next"><b>Next</b>${P.next.map(([r, t]) => `<a class="more" href="#${r}">${t}${icon('arrow')}</a>`).join('')}</div>` : ''}`;
    v.after?.(() => me === turn);
    main.insertAdjacentHTML('beforeend', glossary(main));
    terms(main);
    if ($('#uni')) { $('#uni').value = state.uni; $('#uni').onchange = e => { state.uni = e.target.value; store.set('universe', state.uni); show(true); }; }
  }
  main.removeAttribute('aria-busy');
  if (keep) scrollTo(0, y);
}
addEventListener('hashchange', () => { if (location.hash === '#main') return; $$('dialog[open]').forEach(d => d.close()); scrollTo({ top: 0, behavior: 'instant' }); show().then(() => main.focus({ preventScroll: true })); });
$('#skip').onclick = e => { e.preventDefault(); main.focus(); };
document.addEventListener('quantx:refresh', () => { forget(); show(true); fresh(); });

// How old the research is, always in view.
async function fresh() {
  const f = $('#fresh');
  try { const r = await api('report'), n = daysOld(r.generated_at); f.innerHTML = `<span class="lg">Research </span>${ago(r.generated_at)}`; f.className = 'fresh' + (n > 0 ? ' old' : ''); f.title = `Made ${brief(r.generated_at)}, with share prices to ${day(r.latest_prices)}`; }
  catch { f.textContent = 'No research yet'; f.className = 'fresh old'; }
}

// The Update data job, wherever its button appears.
let timer;
const say = s => $$('[data-updating]').forEach(x => x.textContent = s);
async function follow(was) {
  clearTimeout(timer);
  let u; try { u = await api('update'); } catch (e) { if (was) { say(e.message); timer = setTimeout(() => follow(was), 5000); } return; }
  $$('[data-update]').forEach(b => b.disabled = u.running);
  if (u.running) { say(`${u.step} (step ${u.at} of ${u.steps}). You can keep using QuantX.`); timer = setTimeout(() => follow(true), 3000); }
  else if (was) { forget(); await show(true); fresh(); say(u.error ? `The update stopped: ${u.error}` : 'Up to date.'); toast(u.error ? 'The update stopped before it finished.' : 'The update is finished. You are seeing the new research.', !!u.error); }
  else if (u.error) say(`The last update stopped: ${u.error}`);
}
document.addEventListener('click', async e => {
  if (e.target.closest('[data-search]')) search();
  if (e.target.closest('[data-tour]')) { $('#guide').close(); tour(); }
  if (e.target.closest('[data-update]')) { $$('[data-update]').forEach(b => b.disabled = true); say('Starting…'); try { await api('update', {}); follow(true); } catch (x) { say(x.message); $$('[data-update]').forEach(b => b.disabled = false); } }
});
document.addEventListener('quantx:follow', () => follow(false));

// Search across pages, shares, funds, IPOs, indices and terms.
let index;
async function build() {
  const [m, n, r] = await Promise.all([api('market', undefined, 'nifty200').catch(() => null), names(), api('report').catch(() => null)]), s = r?.sections ?? {};
  return [...Object.entries(PAGES).filter(([, p]) => p.name).map(([k, p]) => ({ t: p.name, d: p.lead, r: k, i: k, w: p.also ?? '', g: 'Page' })),
    ...(m?.stocks ?? []).map(x => ({ t: x.symbol, d: `${n[x.symbol] ?? ''} · ${x.sector}`, r: 'stock/' + encodeURIComponent(x.symbol), i: 'companies', g: '₹' + num(x.close) })), ...(m?.indices ?? []).map(x => ({ t: x.name, d: `Index, ${num(x.last)}`, r: 'market', i: 'market', g: 'Index' })),
    ...(s.ipo?.issues ?? []).map(x => ({ t: x.company, d: `${x.board} IPO`, r: 'ipo', i: 'ipo', g: 'IPO' })), ...(s.funds?.categories ?? []).flatMap(c => c.funds.map(f => ({ t: f.name, d: c.name, r: 'funds', i: 'funds', g: 'Fund' }))), ...WORDS.map(w => ({ t: w[0], d: w[2], r: '', i: 'help', g: 'Definition' }))];
}
let at = 0;
async function search() {
  const d = $('#search'); if (!d.open) d.showModal(); $('#ask').value = ''; $('#ask').focus();
  $('#hits').innerHTML = '<p>Loading…</p>'; index ??= build(); const all = await index; draw(all);
  $('#ask').oninput = () => draw(all);
}
function draw(all) {
  const q = $('#ask').value.trim().toLowerCase(), rank = x => { const t = x.t.toLowerCase(); return t === q ? 0 : t.startsWith(q) ? 1 : ` ${t}`.includes(' ' + q) ? 2 : t.includes(q) ? 3 : `${x.d} ${x.w ?? ''}`.toLowerCase().includes(q) ? 4 : 9; };
  const hit = q ? all.map(x => [rank(x), x]).filter(x => x[0] < 9).sort((a, b) => a[0] - b[0]).slice(0, 12).map(x => x[1]) : all.filter(x => ['daily', 'market', 'companies', 'ipo', 'funds', 'practice'].includes(x.r) && x.g === 'Page');
  at = 0;
  $('#hits').innerHTML = hit.length ? hit.map((x, i) => `<a role="option" id="h${i}" aria-selected="${!i}" ${x.r ? `href="#${x.r}"` : 'tabindex="0"'}>${icon(x.i)}<span>${esc(x.t)}<span class="n">${esc(x.d)}</span></span><em>${esc(x.g)}</em></a>`).join('') : `<p>Nothing matches “${esc(q)}”. Shares outside the NIFTY 200 are not covered.</p>`;
  $('#ask').setAttribute('aria-activedescendant', hit.length ? 'h0' : '');
  $$('#hits a').forEach(a => a.onclick = () => { if (a.hash) $('#search').close(); });
}
$('#ask').onkeydown = e => {
  const l = $$('#hits a'); if (!l.length) return;
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); at = (at + (e.key === 'ArrowDown' ? 1 : l.length - 1)) % l.length; l.forEach((a, i) => a.setAttribute('aria-selected', i === at)); l[at].scrollIntoView({ block: 'nearest' }); $('#ask').setAttribute('aria-activedescendant', 'h' + at); }
  if (e.key === 'Enter') { e.preventDefault(); l[at].click(); }
};
$('#find').onclick = search;
addEventListener('keydown', e => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); search(); }
  if (e.key === '/' && !/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) { e.preventDefault(); search(); }
  if (e.key === 'Escape') { if (!$('#tour').hidden) endTour(); else if (document.body.classList.contains('open')) menu(false); }
});

// Welcome, and the same guide again behind the Help button.
function guide(first) {
  $('#guide .body').innerHTML = `<h2>${first ? 'Welcome to QuantX' : 'Guide to QuantX'}</h2><p class="big">QuantX studies Indian markets and tells you what the evidence supports, and what it doesn’t.</p>
    ${first ? '' : `<h3>What you will find</h3><p>Research on shares, day trading, options, IPOs, mutual funds and bonds, with market prices, company news and forecasts. Prices are delayed or end of day.</p>`}
    <h3>How to read a verdict</h3><div class="vguide">${['Buy', 'Watch', 'Avoid', 'No trade'].map(k => `<div>${tag({ action: k === 'No trade' ? 'NO-TRADE' : k.toUpperCase() })}</div><div><b>${MEANING[k][0]}.</b> ${MEANING[k][1]}</div>`).join('')}</div>
    ${first ? '<p style="margin-top:24px">Prices are delayed, forecasts are chances, and QuantX cannot place real orders. You can practise with pretend money.</p>' : `<h3>Risk and uncertainty</h3><p>Open any idea with “Inspect analysis” to see its risks, costs, past range of results and sources. A forecast is a chance, never a promise.</p>
    <h3>Practise first</h3><p>The practice account uses pretend money. QuantX cannot place real orders, and it does not know your personal circumstances.</p>`}
    <div class="gacts"><button class="btn primary" data-tour>${first ? 'Take the 1-minute tour' : 'Replay the tour'}</button><button class="btn" data-close>${first ? 'Skip and explore' : 'Close'}</button></div>`;
  $('#guide').showModal(); $('#guide .body').scrollTop = 0; store.set('welcomed', '1');
}
$('#help').onclick = () => guide(false);
const STEPS = [
  [null, 'Your dashboard', 'It answers the main questions first: how the market is, what the research says, and what to be careful about.', 'dashboard'],
  ['.verdicts', 'Today’s verdicts', 'Every idea QuantX checked, counted by result. “No trade” is a real answer: nothing justified acting.', 'dashboard'],
  ['.rcard', 'A research card', 'The evidence and the main risk sit side by side. “Inspect analysis” opens the full reasoning and sources.', 'dashboard'],
  ['#nav [data-g="Invest and trade"]', 'Find research by type', 'Choose what interests you, from short-term trades to bonds. Each page starts with the answer.'],
  ['#nav a[href="#practice"]', 'Practise safely', 'Follow the rules with pretend money. No real order can be placed.'],
  ['#find', 'Search anything', 'Look up a share, a fund, an IPO or a word you don’t know. Ctrl K opens it from any page.'],
  ['#fresh', 'Check the age', 'This shows how old the research is. If it turns amber, press Update data on the dashboard.']];
let step = 0, back;
async function tour() { back = document.activeElement; step = 0; if (where()[0] !== 'dashboard') { location.hash = 'dashboard'; await new Promise(r => setTimeout(r, 900)); } place(); }
function endTour() { $('#tour').hidden = true; $('#tour').innerHTML = ''; back?.focus?.(); }
function place() {
  const [sel, title, text] = STEPS[step], T = $('#tour'); let t = sel && $(sel);
  if (t?.closest('#side') && innerWidth < 1000) t = $('[data-menu]');
  if (t?.closest('details') && !t.matches('details')) t.closest('details').open = true;
  t?.scrollIntoView({ block: 'center', behavior: 'instant' });
  const r = t?.getBoundingClientRect(), on = r && r.width > 0;
  T.hidden = false;
  T.innerHTML = `<div class="hole" style="${on ? `left:${r.left - 6}px;top:${r.top - 6}px;width:${r.width + 12}px;height:${r.height + 12}px` : 'left:50%;top:-20px;width:0;height:0;outline:0'}"></div><div class="say"><h3>${title}</h3><p>${text}</p><div class="ta"><span>${step + 1} of ${STEPS.length}</span><button class="btn small quiet" data-t="end">Skip</button>${step ? '<button class="btn small" data-t="back">Back</button>' : ''}<button class="btn small primary" data-t="next">${step === STEPS.length - 1 ? 'Done' : 'Next'}</button></div></div>`;
  const s = $('.say', T), b = s.getBoundingClientRect(), fit = (v, max) => Math.max(12, Math.min(v, max - 12));
  let x = (innerWidth - b.width) / 2, y = (innerHeight - b.height) / 2;
  if (on) { if (r.right + 20 + b.width < innerWidth && r.width < innerWidth / 2) { x = r.right + 20; y = r.top; } else { x = r.left; y = r.bottom + 18 + b.height < innerHeight ? r.bottom + 18 : r.top - b.height - 18; } }
  s.style.left = fit(x, innerWidth - b.width) + 'px'; s.style.top = fit(y, innerHeight - b.height) + 'px';
  $$('[data-t]', T).forEach(k => k.onclick = () => { const a = k.dataset.t; if (a === 'end' || (a === 'next' && step === STEPS.length - 1)) return endTour(); step += a === 'next' ? 1 : -1; place(); });
  $('[data-t=next]', T).focus({ preventScroll: true });
}
$('#tour').onkeydown = e => { if (e.key !== 'Tab') return; const b = $$('#tour button'), i = b.indexOf(document.activeElement); e.preventDefault(); b[(i + (e.shiftKey ? b.length - 1 : 1)) % b.length].focus(); };
addEventListener('resize', () => { if (!$('#tour').hidden) place(); });

show().then(() => { if (!store.get('welcomed') && where()[0] !== 'phone') guide(true); });
fresh(); follow(false);
