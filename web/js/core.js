// Shared pieces of the application: formats, data access, tables, research cards and definitions.
import { esc, showTip, hideTip } from './charts.js';
import { icon } from './icons.js';
export { esc, icon };
export const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
export const pct = (v, d = 1) => v == null ? '–' : (v * 100).toFixed(d).replace('-', '−') + '%';
export const spct = (v, d = 1) => v == null ? '–' : (v > 0 ? '+' : '') + pct(v, d);
export const num = (v, d = 2) => v == null ? '–' : v.toLocaleString('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d }).replace('-', '−');
export const inr = v => { if (v == null) return '–'; const a = Math.abs(v); return (v < 0 ? '−' : '') + '₹' + (a >= 1e7 ? num(a / 1e7) + ' Cr' : a >= 1e5 ? num(a / 1e5) + ' L' : num(a, 0)); };
export const col = (v, f = spct) => `<span class="${v > 0 ? 'up' : v < 0 ? 'down' : ''}">${f(v)}</span>`;
export const words = s => s.replaceAll('_', ' '), cap = s => words(s).replace(/^./, c => c.toUpperCase());
export const day = s => s ? new Date(s.slice(0, 10) + 'T00:00Z').toLocaleDateString('en-GB', { timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric' }) : '–';
// A source that gives only a date is shown as a date.
export const brief = s => !s ? '–' : /T00:00(\+05:30)?$/.test(s) ? day(s) : new Date(s).toLocaleString('en-GB', { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
export const today = () => new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' });
export const daysOld = s => Math.round((new Date(today()) - new Date(s.slice(0, 10))) / 864e5);
export const ago = s => { const n = daysOld(s); return n <= 0 ? 'today' : n === 1 ? 'yesterday' : `${n} days ago`; };
// NSE writes 24-Dec-2026
export const nseDate = s => { const d = new Date(s?.replaceAll('-', ' ') + ' UTC'); return isNaN(d) ? null : d.toISOString().slice(0, 10); };

// A browser may refuse storage. Choices then last until the page closes.
const memory = {};
export const store = {
  get: k => { try { return localStorage.getItem(k) ?? memory[k] ?? null; } catch { return memory[k] ?? null; } },
  set: (k, v) => { memory[k] = v; try { localStorage.setItem(k, v); } catch { /* kept in memory */ } },
  clear: () => { for (const k of ['universe', 'theme', 'groups', 'mini', 'welcomed']) { delete memory[k]; try { localStorage.removeItem(k); } catch { /* nothing was stored */ } } } };
export const state = { uni: store.get('universe') === 'nifty50' ? 'nifty50' : 'nifty200' };
const kept = new Map();
export const forget = () => kept.clear();
// Reads are kept for a minute so moving between pages is instant. Anything that changes data clears them.
export async function api(path, body, uni = state.uni) {
  const url = '/api/' + path + (path.includes('?') ? '&' : '?') + 'universe=' + uni;
  const go = async () => {
    let r;
    try { r = await fetch(url, body === undefined ? { signal: AbortSignal.timeout(90000) } : { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-QuantX': '1' }, body: JSON.stringify(body) }); }
    catch (e) { throw Error(e.name === 'TimeoutError' ? 'QuantX took too long to answer. It may be busy, so try again in a minute.' : 'QuantX is not answering. Check that it is still running on the computer, and that this device is connected.'); }
    if (r.status === 401) { location.reload(); throw Error('You are signed out. Sign in again.'); }
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw Error(typeof j.detail === 'string' ? j.detail : j.detail?.map(d => `${d.loc.at(-1)}: ${d.msg}`).join('; ') || r.statusText);
    return j;
  };
  if (body !== undefined) { forget(); return go(); }
  if (/^(update|phone|simulator)/.test(path)) return go();
  const old = kept.get(url);
  if (old && Date.now() - old.at < 6e4) return old.p;
  const p = go(); kept.set(url, { at: Date.now(), p }); p.catch(() => kept.delete(url));
  return p;
}
let fade;
export function toast(text, bad = false) {
  let t = $('#toast'); if (!t) { t = document.createElement('div'); t.id = 'toast'; }
  ($('dialog[open]') ?? document.body).append(t);
  t.className = bad ? 'bad' : ''; t.innerHTML = `${icon(bad ? 'Avoid' : 'Buy')}<span>${esc(text)}</span>`; $('#live').textContent = text;
  clearTimeout(fade); fade = setTimeout(() => { t.remove(); $('#live').textContent = ''; }, bad ? 9000 : 5000);
}
// Asks before anything that cannot be undone. Cancel has the focus, so a stray Enter changes nothing.
export function sure(title, text, yes) {
  const d = $('#confirm'); $('h2', d).textContent = title; $('p', d).textContent = text; $('[value=yes]', d).textContent = yes; d.returnValue = '';
  d.showModal(); $('[value=""]', d).focus();
  return new Promise(done => d.addEventListener('close', () => done(d.returnValue === 'yes'), { once: true }));
}
let named;
export const names = () => named ??= api('companies', undefined, 'nifty200').catch(() => ({}));

export const tile = (l, v, n = '') => `<div class="tile"><span class="k">${l}</span><b>${v}</b>${n ? `<span class="n">${n}</span>` : ''}</div>`;
export const tiles = (...t) => `<div class="tiles">${t.join('')}</div>`;
export const card = (cls, title, body, note = '', more = '') => `<section class="card ${cls}">${title ? `<div class="ct"><h2>${title}</h2>${more}</div>` : ''}${note ? `<p class="note">${note}</p>` : ''}${body}</section>`;
export const grid = (...c) => `<div class="grid">${c.join('')}</div>`;
export const behind = (html, label = 'See the evidence and method') => `<details class="behind"><summary>${icon('chevron')}${label}</summary><div class="grid">${html}</div></details>`;
export const empty = (title, text, action = '', ic = 'info') => `<div class="empty">${icon(ic)}<h3>${title}</h3><p>${text}</p>${action}</div>`;
export const link = (route, text) => `<a class="more" href="#${route}">${text}${icon('arrow')}</a>`;
export const stamp = s => s ? `<span class="stamp ${s.status === 'stale' ? 'old' : ''}">${esc(s.source)}, ${esc(s.status)}, ${brief(s.as_of)}</span>` : '';

// cols: [title, row => html, row => sort value, class]
export function table(host, cols, rows, { pick, tall = rows.length > 12, none = 'Nothing to show.', filter = rows.length > 15 } = {}) {
  if (typeof host === 'string') host = $(host);
  if (!host) return;
  if (!rows.length) { host.innerHTML = `<p class="note">${none}</p>`; return; }
  let by = -1, dir = -1, chosen = null, find = '';
  // On a phone a wide table becomes one block a row, each figure beside its name. Its headings are hidden there, so sorting moves to a list.
  const stack = cols.length > 2, name = c => String(c[0]).replace(/<[^>]*>/g, ''), first = c => typeof c[2](rows.find(r => c[2](r) != null) ?? rows[0]) === 'string' ? 1 : -1;
  host.innerHTML = (stack && rows.length > 5 && cols.some(c => c[2]) ? `<label class="field tsort">Sort by<select><option value="-1">Original order</option>${cols.map((c, i) => c[2] ? `<option value="${i}">${esc(name(c))}</option>` : '').join('')}</select></label>` : '') + (filter ? `<div class="tfilter">${icon('search')}<input type="search" placeholder="Filter ${rows.length} rows" aria-label="Filter this table"></div>` : '') + `<div class="scroll ${tall ? 'tall' : ''} ${stack ? 'stack' : ''}" tabindex="0"role="group" aria-label="Table, scrolls sideways if needed"></div>`;
  const box = $('.scroll', host), text = new Map(rows.map(r => [r, cols.map(c => c[1](r)).join(' ').replace(/<[^>]*>/g, ' ').toLowerCase()]));
  const draw = () => {
    let v = find ? rows.filter(r => text.get(r).includes(find)) : rows;
    if (by >= 0) v = [...v].sort((a, b) => { const p = cols[by][2](a), q = cols[by][2](b); return p == null ? 1 : q == null ? -1 : (p > q ? 1 : p < q ? -1 : 0) * dir; });
    box.innerHTML = `<table role="table"><thead role="rowgroup"><tr role="row">${cols.map((c, i) => `<th role="columnheader" scope="col" class="${c[3] ?? ''}" ${by === i ? `aria-sort="${dir > 0 ? 'ascending' : 'descending'}"` : ''}>${c[2] ? `<button data-i="${i}">${c[0]}<span class="ar">${by === i ? (dir > 0 ? '↑' : '↓') : '↕'}</span></button>` : c[0]}</th>`).join('')}</tr></thead><tbody role="rowgroup">` +
      (v.map((r, k) => `<tr role="row" ${pick ? `class="pick" tabindex="0" data-k="${k}" aria-selected="${r === chosen}"` : ''}>${cols.map(c => `<td role="cell" class="${c[3] ?? ''}" data-h="${esc(name(c))}"><div>${c[1](r)}</div></td>`).join('')}</tr>`).join('') || `<tr><td colspan="${cols.length}" class="l note">No rows match “${esc(find)}”.</td></tr>`) + '</tbody></table>';
    $$('th button', box).forEach(b => b.onclick = () => { const i = +b.dataset.i; dir = by === i ? -dir : -1; by = i; draw(); $(`th button[data-i="${i}"]`, box).focus(); });
    if (pick) $$('tr.pick', box).forEach(t => { const go = () => { chosen = v[+t.dataset.k]; $$('tr.pick', box).forEach(x => x.setAttribute('aria-selected', x === t)); pick(chosen); }; t.onclick = e => { if (!e.target.closest('a')) go(); }; t.onkeydown = e => { if (e.key === 'Enter' && e.target === t) go(); }; });
    terms(box);
  };
  if ($('.tsort', host)) $('.tsort select', host).onchange = e => { by = +e.target.value; dir = by < 0 ? -1 : first(cols[by]); draw(); };
  if (filter) $('input', host).oninput = e => { find = e.target.value.trim().toLowerCase(); draw(); };
  draw();
}
export const quotes = (host, rows) => table(host, [['Name', q => esc(q.name)], ['Last', q => num(q.last)], ...[['Day', 'day'], ['Month', 'month'], ['Year', 'year']].map(([t, k]) => [t, q => /VIX/i.test(q.name) ? spct(q[k]) : col(q[k])]), ['As of', q => q.stamp ? `${brief(q.stamp.as_of)}<span class="n">${esc(q.stamp.status)}</span>` : 'Unavailable', null, 'l']], rows);
export const stockLink = s => `<a href="#stock/${encodeURIComponent(s)}">${esc(s)}</a>`;

// Verdicts. Option actions count as Buy: the rules ask the same evidence of them.
export const MEANING = {
  Buy: ['Passed every test', 'The idea made money after costs, by more than luck explains, over enough history. It can still lose.'],
  Sell: ['You own it, and it breaks a limit', 'A share you hold has broken a limit or the reason for owning it has failed.'],
  Hold: ['You own it; no reason to leave', 'Nothing measured says to sell.'],
  Watch: ['Worth researching, not proven', 'Something looks interesting, but the evidence does not support acting on it.'],
  Avoid: ['A measured warning sign', 'The figures show a specific problem, such as weak profit or heavy debt.'],
  'No trade': ['No good reason to act', 'The evidence is missing, too short, or shows a loss after costs. Doing nothing is the tested choice.'] };
const KINDS = Object.keys(MEANING);
export const kind = a => a.action === 'NO-TRADE' ? 'No trade' : KINDS.find(k => k.toUpperCase() === a.action) ?? 'Buy';
export const tag = a => { const k = kind(a); return `<span class="tag ${k.replace(' ', '').toLowerCase()}">${icon(k)}${k === 'Buy' && a.action !== 'BUY' ? cap(a.action.toLowerCase()) : k}</span>`; };
export const tally = list => KINDS.map(k => [k, list.filter(a => kind(a) === k).length]);
export const answer = list => { const n = Object.fromEntries(tally(list)); return [n.Buy ? `${n.Buy} to buy` : 'Nothing to buy', n.Sell && `${n.Sell} to sell`, n.Hold && `${n.Hold} to hold`, n.Watch && `${n.Watch} to watch`, n.Avoid && `${n.Avoid} to avoid`].filter(Boolean).join(', '); };

// A missing price can leave a cost or score unmeasured. Say so, and do not show it as zero.
const unmeasured = a => /nan%/i.test(a.costs);
const GAP = 'Not measurable on the latest data: some shares have no price for the last day.';
const seen = [];
const register = a => { let i = seen.indexOf(a); if (i < 0) i = seen.push(a) - 1; return i; };
const risk = a => unmeasured(a) ? GAP : a.against[0] ?? a.uncertainty;
export function rcard(a, { name, flag } = {}) {
  const s = a.stamps[0], k = kind(a), i = register(a);
  if (k === 'No trade') return `<article class="rrow">${tag(a)}<div><h3>${esc(a.instrument)}</h3><p>${esc(risk(a) || a.summary)}</p><span class="n">${esc(a.asset)} · ${esc(a.horizon)}${flag ? ` · ${flag}` : ''}${s ? ` · ${brief(s.as_of)}` : ''}</span></div><button class="btn small" data-inspect="${i}">Why?<span class="sr"> ${esc(a.instrument)}</span></button></article>`;
  return `<article class="rcard ${k.toLowerCase()}"><div class="rt">${tag(a)}<span class="n">${esc(a.horizon)}</span></div><h3>${esc(a.instrument)}</h3><p class="n">${name ? `${esc(name)} · ` : ''}${esc(a.asset)}</p><p>${esc(a.summary)}</p>
    <dl><dt>Evidence</dt><dd>${esc(a.support[0] ?? 'The past record above. Nothing more specific.')}</dd><dt>Main risk</dt><dd>${esc(risk(a) || 'None recorded.')}</dd></dl>
    <div class="rf"><span class="n">${flag ? `<b class="warn">${flag}</b><br>` : ''}${s ? `Data ${brief(s.as_of)}` : 'No date recorded'}</span><button class="btn small" data-inspect="${i}">Inspect analysis<span class="sr"> of ${esc(a.instrument)}</span></button></div></article>`;
}
export function inspect(i) {
  const a = seen[i], sec = (t, x) => x.length ? `<h3>${t}</h3><ul>${x.map(y => `<li>${esc(y)}</li>`).join('')}</ul>` : '', k = kind(a), un = unmeasured(a);
  drawer(`${tag(a)}<h2>${esc(a.instrument)}</h2><p class="n">${esc(a.asset)} · ${esc(a.horizon)}</p><p class="big">${esc(a.summary)}</p>
    <p class="callout">${icon(k)}<span><b>${MEANING[k][0]}.</b> ${MEANING[k][1]}</span></p>
    ${sec('Supporting evidence', a.support)}${sec('Risks and evidence against', un ? [GAP] : a.against)}
    ${Object.keys(a.scenarios).length ? `<h3>Scenarios from past outcomes or prices</h3>${tiles(...Object.entries(a.scenarios).map(([x, v]) => tile(esc(x), col(v))))}<p class="note">These describe what has happened. They are not forecasts.</p>` : ''}
    <h3>Before acting</h3><dl class="facts">${[['Confidence', k === 'Buy' ? 'Passed the statistical bar used here' : 'Not shown: this has not passed the statistical test'], ['Uncertainty', a.uncertainty], ['Costs', un ? GAP : a.costs], ['Entry and exit', a.entry_exit], ['Set aside if', a.invalid_if]].filter(x => x[1]).map(([x, v]) => `<dt>${x}</dt><dd>${esc(v)}</dd>`).join('')}</dl>
    <h3>Sources</h3><ul class="srcs">${a.stamps.map(s => `<li><b>${esc(s.source)}</b><br>As of ${brief(s.as_of)} · ${esc(s.status)} · ${esc(s.delay)}${s.error ? ` · ${esc(s.error)}` : ''}</li>`).join('') || '<li>None recorded.</li>'}</ul>`);
}
// Answer first, then the cards. NO-TRADE results come last, in a quieter form.
export function board(list, { heading, opts = () => ({}), keep = '' } = {}) {
  const n = tally(list).filter(x => x[1]), by = k => list.filter(a => kind(a) === k);
  const cards = KINDS.filter(k => k !== 'No trade').flatMap(by), rest = by('No trade');
  return `<section class="board"><div class="answer"><h2>${heading ?? answer(list)}</h2><div class="chips" role="group" aria-label="Show by verdict"><button class="chip" aria-pressed="true" data-k="">All ${list.length}</button>${n.map(([k, c]) => `<button class="chip" aria-pressed="false" data-k="${k}">${k} ${c}</button>`).join('')}</div></div>${keep}
    ${cards.length ? `<div class="rcards">${cards.map(a => `<div data-kind="${kind(a)}">${rcard(a, opts(a))}</div>`).join('')}</div>` : ''}${rest.length ? `<div class="rrows" data-kind="No trade">${cards.length ? '<h3 class="quiet">Checked, with no reason to act</h3>' : ''}${rest.map(a => rcard(a, opts(a))).join('')}</div>` : ''}</section>`;
}
document.addEventListener('click', e => {
  const i = e.target.closest('[data-inspect]'), c = e.target.closest('.board .chip');
  if (i) inspect(+i.dataset.inspect);
  if (c) { const b = c.closest('.board'); $$('.chip', b).forEach(x => x.setAttribute('aria-pressed', x === c)); $$('[data-kind]', b).forEach(x => { x.hidden = !!c.dataset.k && x.dataset.kind !== c.dataset.k; }); }
  const x = e.target.closest('[data-close]'); if (x) x.closest('dialog').close();
  if (e.target.matches('dialog.light')) e.target.close();
});
export function drawer(html) {
  const d = $('#drawer'); $('.body', d).innerHTML = html; if (!d.open) d.showModal(); $('.body', d).scrollTop = 0; terms(d);
}

// Definitions, shown wherever a table heading or figure uses the word.
export const WORDS = [
  ['Active return', /active[- ]return|against benchmark/i, 'How much better or worse a strategy did than its benchmark.'], ['Active t', /active t\b/i, 'How far the active return is from luck. Nearer to 0 means luck could explain it.'], ['Alpha', /\balpha\b/i, 'Return left after removing what the market as a whole explains.'],
  ['Benchmark', /benchmark/i, 'The simple choice a strategy has to beat, such as buying every stock equally.'], ['Beta', /\bbeta\b/i, 'How strongly something moves with the market. 1 means about the same.'], ['Bid and ask', /^(bid|ask)$/i, 'The best price a buyer offers, and the best price a seller accepts.'],
  ['Breakeven', /break[s ]*even/i, 'The price at which a position neither gains nor loses.'], ['Deflated Sharpe', /deflated sharpe/i, 'The chance that a result is real after allowing for how many ideas were tried.'], ['Sharpe', /sharpe/i, 'Return earned for the risk taken. Above 1 is good; below 0 is worse than cash.'], ['CAGR', /\bCAGR\b|return a year/i, 'Average yearly growth, counting growth on growth.'],
  ['Call and put', /\b(call|put)s?\b/i, 'A call gains when the price rises above its strike; a put gains when it falls below.'], ['Credit risk', /credit risk/i, 'The chance that a borrower fails to pay. Government bonds carry very little of it.'], ['Debt/equity', /debt\/equity/i, 'What a company owes, compared with what its owners have put in and kept in it.'], ['Delta', /^delta/i, 'How much an option’s price moves when the index moves by 1.'], ['Drawdown', /drawdown|worst fall/i, 'The fall from the highest point reached so far.'],
  ['Error', /^(usual-rate )?error$/i, 'How far stated chances were from what happened. Lower is better.'], ['Expected shortfall', /expected shortfall/i, 'The average loss on the worst days.'], ['Expiry', /\bexpiry\b/i, 'The day an option or future ends.'], ['Gamma', /^gamma/i, 'How quickly delta changes as the index moves.'], ['Implied volatility', /implied volatility/i, 'How much movement option prices assume.'], ['India VIX', /\bVIX\b/, 'How much movement NIFTY options expect over the next month. Higher means more nervous.'],
  ['Maturity', /maturity|^years$/i, 'When a bond repays its face value.'], ['NAV', /\bNAV\b/, 'The value of one unit of a fund.'], ['NIFTY 50 and NIFTY 200', /NIFTY (50|200)/i, 'Lists of 50 and 200 of the largest companies on the National Stock Exchange.'], ['Open interest', /open interest/i, 'Contracts that are still open.'], ['Overfitting', /overfit/i, 'Fitting a rule so closely to the past that it fails later.'], ['P/E', /\bP\/E\b/, 'Share price divided by yearly profit per share. Higher means more expensive.'],
  ['Rate sensitivity', /rate sensitivity/i, 'About how much a bond’s price falls if interest rates rise by one point.'], ['Realised volatility', /realised/i, 'How much the price actually moved recently.'], ['ROE', /\bROE\b|return on equity/i, 'Yearly profit as a share of what owners have in the company.'], ['Score', /\bscore\b/i, 'For a tested rule, how far the result is from luck: 3.2 or more is needed to act. For a stock pattern, a rank out of 100 for what to research first.'], ['Session', /\bsessions?\b/i, 'A day when the exchange is open.'],
  ['SIP', /\bSIP\b/, 'Investing a fixed amount every month.'], ['Spread', /\bspread\b/i, 'The gap between the best buying and selling prices.'], ['Stop', /\bstop\b/i, 'A price at which a losing share is sold.'], ['t-statistic', /t-stat/i, 'How far a result is from luck. Nearer to 0 means luck could explain it.'], ['Theta', /^theta/i, 'What an option loses in value each day that passes.'], ['Value at risk (VaR)', /\bVaR\b|bad day in twenty/, 'A loss that should be passed on only one day in twenty.'], ['Vega', /^vega/i, 'How much an option’s price changes when expected volatility changes by one point.'], ['Volatility', /volatility/i, 'How much a price swings.'], ['Yield', /\byields?\b/i, 'Interest earned a year at today’s price.']];
export function terms(root) {
  $$('th, .tile .k', root).forEach(x => {
    if (x.dataset.t) return; x.dataset.t = 1;
    const t = x.textContent.replace(/[↑↓↕]/g, '').trim(), w = WORDS.find(w => w[1].test(t)); if (!w) return;
    const y = $('button', x) ?? x; y.dataset.term = w[0]; if (y === x) { y.tabIndex = 0; y.setAttribute('aria-label', `${t}. ${w[2]}`); }
  });
}
const explain = e => { const t = e.target.closest?.('[data-term]'); if (!t) return; const w = WORDS.find(w => w[0] === t.dataset.term), r = t.getBoundingClientRect(); showTip({ clientX: r.left, clientY: r.bottom - 8 }, `<b>${w[0]}</b><br>${w[2]}`); };
for (const n of ['pointerover', 'focusin']) document.addEventListener(n, explain);
for (const n of ['pointerout', 'focusout']) document.addEventListener(n, e => { if (e.target.closest?.('[data-term]')) hideTip(); });
addEventListener('scroll', hideTip, true);
export function glossary(root) {
  const text = [root, ...$$('*', root)].flatMap(x => [...x.childNodes].filter(n => n.nodeType === 3).map(n => n.data.trim())).filter(Boolean), all = text.join(' ');
  const hit = WORDS.filter(w => w[1].test(all) || text.some(t => w[1].test(t)));
  return hit.length ? `<details class="behind words"><summary>${icon('chevron')}What the words on this page mean</summary><dl class="facts">${hit.map(w => `<dt>${w[0]}</dt><dd>${w[2]}</dd>`).join('')}</dl></details>` : '';
}
