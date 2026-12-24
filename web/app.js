import { line, bars, esc } from './charts.js';
const $ = (s, r = document) => r.querySelector(s), main = $('#main');
const pct = (v, d = 1) => v == null ? '–' : (v * 100).toFixed(d) + '%';
const spct = (v, d = 1) => v == null ? '–' : (v > 0 ? '+' : '') + pct(v, d);
const num = (v, d = 2) => v == null ? '–' : v.toLocaleString('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d });
const inr = v => v == null ? '–' : (v < 0 ? '−' : '') + '₹' + (Math.abs(v) >= 1e7 ? num(Math.abs(v) / 1e7) + ' Cr' : Math.abs(v) >= 1e5 ? num(Math.abs(v) / 1e5) + ' L' : num(Math.abs(v), 0));
const col = (v, f = spct) => `<span class="${v > 0 ? 'up' : v < 0 ? 'down' : ''}">${f(v)}</span>`;
const words = s => s.replaceAll('_', ' '), cap = s => words(s).replace(/^./, c => c.toUpperCase());
const tile = (l, v, n = '') => `<div class="tile"><span>${l}</span><b>${v}</b>${n ? `<span>${n}</span>` : ''}</div>`;
const card = (cls, title, body, note = '') => `<section class="card ${cls}">${title ? `<h2>${title}</h2>` : ''}${note ? `<p class="note">${note}</p>` : ''}${body}</section>`;
const behind = (html, label = 'Show the evidence') => `<details class="behind"><summary>${label}</summary><div class="grid">${html}</div></details>`;
const plain = s => /equal-weight/i.test(s) ? 'All stocks equally' : cap(s);
const day = s => s ? new Date(s.slice(0, 10) + 'T00:00Z').toLocaleDateString('en-GB', { timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric' }) : '–';
const S = ['var(--s1)', 'var(--s2)', 'var(--s3)', 'var(--s4)'];

let uni = localStorage.getItem('universe') === 'nifty50' ? 'nifty50' : 'nifty200';
async function api(path, body) {
  path += (path.includes('?') ? '&' : '?') + 'universe=' + uni;
  const r = await fetch('/api/' + path, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-QuantX': '1' }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw Error(typeof j.detail === 'string' ? j.detail : j.detail?.map(d => `${d.loc.at(-1)}: ${d.msg}`).join('; ') || r.statusText);
  return j;
}

// cols: [title, row => html, row => sort value, left-align]
function table(host, cols, rows, { pick, cls = 'scroll', empty = 'Nothing to show.' } = {}) {
  if (!rows.length) { host.innerHTML = `<p class="note">${empty}</p>`; return; }
  let by = -1, dir = -1, chosen = null;
  const draw = () => {
    const v = by < 0 ? rows : [...rows].sort((a, b) => { const [p, q] = [cols[by][2](a), cols[by][2](b)]; return p == null ? 1 : q == null ? -1 : (p > q ? 1 : p < q ? -1 : 0) * dir; });
    host.innerHTML = `<div class="${cls}"><table><thead><tr>${cols.map((c, i) => `<th class="${c[3] ? 'l' : ''}" ${by === i ? `aria-sort="${dir > 0 ? 'ascending' : 'descending'}"` : ''}>${c[2] ? `<button data-i="${i}">${c[0]}${by === i ? (dir > 0 ? ' ↑' : ' ↓') : ''}</button>` : c[0]}</th>`).join('')}</tr></thead><tbody>` +
      v.map((r, k) => `<tr ${pick ? `class="pick" tabindex="0" data-k="${k}" aria-selected="${r === chosen}"` : ''}>${cols.map(c => `<td class="${c[3] || ''}">${c[1](r)}</td>`).join('')}</tr>`).join('') + '</tbody></table></div>';
    host.querySelectorAll('th button').forEach(b => b.onclick = () => { const i = +b.dataset.i; dir = by === i ? -dir : -1; by = i; draw(); });
    if (pick) host.querySelectorAll('tr.pick').forEach(t => { const go = () => { chosen = v[+t.dataset.k]; host.querySelectorAll('tr.pick').forEach(x => x.setAttribute('aria-selected', x === t)); pick(chosen); }; t.onclick = go; t.onkeydown = e => { if (e.key === 'Enter') go(); }; });
  };
  draw();
}

const GOOD = { BUY: 'good', 'BUY CALL': 'good', 'BUY PUT': 'good', 'SELL CALL': 'good', 'SELL PUT': 'good', 'BULL CALL SPREAD': 'good', 'BEAR PUT SPREAD': 'good', 'IRON CONDOR': 'good', 'IRON BUTTERFLY': 'good', AVOID: 'bad', SELL: 'bad' };
const when = s => s ? s.slice(0, 16).replace('T', ' ') : '–';
const brief = s => new Date(s).toLocaleString('en-GB', { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
// What the verdict words mean, most useful first. Option actions count as Buy: they need the same evidence.
const MEANING = { Buy: 'Passed every test after costs', Sell: 'You own it and it breaks a limit', Hold: 'You own it; no reason to leave', Watch: 'Worth reading about, but not proven', Avoid: 'A measured warning sign', 'No trade': 'No good reason to act' };
const kind = a => GOOD[a.action] === 'good' ? 'Buy' : a.action === 'NO-TRADE' ? 'No trade' : cap(a.action.toLowerCase());
const tally = list => Object.keys(MEANING).map(k => [k, list.filter(a => kind(a) === k).length]);
const answer = list => { const n = Object.fromEntries(tally(list)); return [n.Buy ? `${n.Buy} to buy` : 'Nothing to buy', n.Sell && `${n.Sell} to sell`, n.Hold && `${n.Hold} to hold`, n.Watch && `${n.Watch} to watch`, n.Avoid && `${n.Avoid} to avoid`].filter(Boolean).join(', ') + '.'; };
const ranked = list => { const o = Object.keys(MEANING); return [...list].sort((a, b) => o.indexOf(kind(a)) - o.indexOf(kind(b))); };
const verdict = a => `<details class="opinion"><summary><span class="tag ${GOOD[a.action] ?? ''}">${a.action === 'NO-TRADE' ? 'No trade' : cap(a.action.toLowerCase())}</span> <b>${esc(a.instrument)}</b> <span class="note">${esc(a.horizon)}</span><br>${esc(a.summary)}</summary>
  ${a.support.length ? `<p class="note">For</p><ul>${a.support.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}${a.against.length ? `<p class="note">Against</p><ul>${a.against.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}
  ${Object.keys(a.scenarios).length ? `<div class="tiles">${Object.entries(a.scenarios).map(([k, v]) => tile(esc(k), col(v))).join('')}</div>` : ''}
  <ul class="note">${[['Uncertainty', a.uncertainty], ['Costs', a.costs], ['Entry and exit', a.entry_exit], ['Set aside if', a.invalid_if]].filter(x => x[1]).map(([k, v]) => `<li>${k}: ${esc(v)}</li>`).join('')}${a.stamps.map(s => `<li>Source: ${esc(s.source)}, as of ${when(s.as_of)} (${esc(s.status)}; ${esc(s.delay)})${s.error ? `. ${esc(s.error)}` : ''}</li>`).join('')}</ul></details>`;
const PARTS = { swing: 'Short-term trades', intraday: 'Day trading', companies: 'Long-term shares', ipo: 'IPOs', funds: 'Mutual funds', bonds: 'Bonds', options: 'Futures and options', portfolio: 'Your holdings', forecasts: 'Forecasts', events: 'Company news', checks: 'Data checks' };
const ABOUT = {
  swing: 'Buying a share and selling it within about a month.', intraday: 'Buying and selling on the same day.', companies: 'Shares to hold for years, judged on the company’s accounts.',
  ipo: 'New companies selling shares for the first time.', funds: 'Funds that invest for you, compared with a simple index fund.', bonds: 'Lending to the government for fixed interest.',
  options: 'Contracts on an index. They can lose money quickly.', portfolio: 'A check on the shares you already own.', forecasts: 'The chance that the market rises, and how often past forecasts were right.',
  events: 'What companies announced, and what usually happened next.', checks: 'Whether the prices used here can be trusted.' };
const TYPES = ['swing', 'intraday', 'companies', 'ipo', 'funds', 'bonds', 'options', 'portfolio'];
let part = 'swing', timer;
const sc1 = v => v == null ? 'too few' : num(v, 1);

const views = {
  async today() {
    let r = null, why = '';
    try { r = await api('report'); } catch (e) { why = e.message; }
    const update = `<div class="row"><button class="b primary" id="go">Update data</button><span class="note" id="why" role="status"></span></div>`;
    if (!r) { main.innerHTML = `<h1>No report yet</h1><p class="sub">${esc(why)}</p>${update}`; updater(); return; }
    const s = r.sections, all = Object.values(s).flatMap(x => x?.assessments ?? []), n = tally(all), buy = n[0][1], o = r.outlook;
    main.innerHTML = `<h1>${buy ? `${buy} idea${buy > 1 ? 's' : ''} passed the tests today` : 'Nothing to buy today'}</h1>
      <p class="sub">QuantX checked ${all.length} ideas. ${buy ? 'Read the evidence before you decide anything.' : 'None has strong enough evidence behind it.'} Checked ${brief(r.generated_at)}, with share prices to ${day(r.latest_prices)}.</p>${update}
      <details class="card guide" ${localStorage.getItem('guide') ? '' : 'open'}><summary>New here? How to use QuantX</summary><ol>
        <li>Read the headline above. It says whether any idea passed the tests.</li><li>Pick a type of investment below. Each page gives the answer first; select an idea to see why.</li>
        <li>See <a href="#paper">Practice account</a> to follow the rules with pretend money. QuantX cannot place real orders.</li><li>If a word is new to you, open “What the words mean” at the bottom of the page.</li></ol></details>
      <div class="grid">${card('', 'Today’s verdicts', `<div class="tiles">${n.filter(([k, v]) => v || !['Sell', 'Hold'].includes(k)).map(([k, v]) => tile(k, v, MEANING[k])).join('')}</div>`)}</div>
      <h2 class="part">What are you interested in?</h2>
      <div class="links">${TYPES.map(k => `<a class="card" href="#assets/${k}"><b>${PARTS[k]}</b><span>${ABOUT[k]}</span><span class="now">${!s[k] ? 'Not available today' : s[k].missing && !s[k].assessments.length ? 'Not set up yet' : answer(s[k].assessments)}</span></a>`).join('')}</div>
      <div class="grid">${card('c6', 'Indian market', '<div id="q"></div><p><a href="#market">See the whole market</a></p>', `The market is ${o.regime === 'unknown' ? 'hard to classify' : { bull: 'rising', bear: 'falling', sideways: 'moving sideways', volatile: 'unusually jumpy' }[o.regime]} as of ${day(o.date)}.`)}
      ${card('c6', 'Good to know', r.alerts.length ? `<ul>${r.alerts.map(a => `<li>${esc(a)}</li>`).join('')}</ul>` : '<p class="note">Nothing needs your attention.</p>')}
      ${card('c6', 'Practice accounts', '<div id="t"></div><p><a href="#paper">Open the practice account</a></p>', 'Pretend money. No real order can be placed.')}
      ${card('c6', 'Latest news', '<div id="n"></div>', 'Headlines never change a verdict.')}</div>`;
    $('.guide').ontoggle = e => { if (!e.target.open) localStorage.setItem('guide', 'read'); };
    quotes($('#q'), s.quotes?.['Indian market'] ?? []);
    table($('#n'), [['Time', x => brief(x.stamp.as_of)], ['Headline', x => x.link ? `<a href="${esc(x.link)}" target="_blank" rel="noopener noreferrer">${esc(x.title)}</a>` : esc(x.title), null, 'l wrap']], s.news?.items ?? [], { cls: 'tall short' });
    table($('#t'), [['Stock list', x => esc(x.account)], ['Trades', x => num(x.fills, 0)], ['Value', x => inr(x.equity)], ['Invested', x => inr(x.invested)]], r.transactions);
    updater();
  },

  async assets() {
    const r = await api('report'), s = r.sections[part];
    main.innerHTML = `<h1>${PARTS[part]}</h1><p class="sub">${ABOUT[part]} Checked ${brief(r.generated_at)}.</p><div class="grid" id="g"></div>`;
    const g = $('#g');
    if (!s) { g.innerHTML = card('', '', `<p>Not available: ${esc(r.errors[part] ?? '')}</p>`); return; }
    const all = part === 'checks' || (s.missing && !s.assessments.length) ? (s.missing ? card('', '', `<p>${esc(s.missing)}</p>`) : '') : card('', answer(s.assessments), (s.missing ? `<p class="note">${esc(s.missing)}</p>` : '') + `<div class="long">${ranked(s.assessments).map(verdict).join('')}</div>`, 'Select one to see the reasons, costs and sources.');
    // First what a reader needs, then the workings, closed until asked for.
    const put = (first = '', proof = '') => { g.innerHTML = all + first + (proof ? behind(proof) : ''); };
    if (part === 'forecasts') {
      const L = s.ledger, live = L.scorecard.filter(x => x.scored);
      put('', card('', 'Tested on days the models had not seen', '<div id="x"></div>', 'A model is trusted only if its error is lower than quoting the usual rate, by more than luck explains (score 3.2). Untrusted models have no influence.')
        + card('c7', 'NIFTY 200 ranking model', `<div class="tiles">${tile('Right', pct(s.shares.hit_rate), `of ${num(s.shares.forecasts, 0)} forecasts`)}${tile('Top tenth against average', spct(s.shares.top_tenth, 2), 'per 20 sessions, after costs')}${tile('Score', num(s.shares.score, 1), 'needs 3.2')}</div><div id="y"></div>`, 'Highest and lowest ranked now. Not a recommendation: the model has shown no skill.')
        + card('c5', 'What the ranking uses', '<div id="z"></div>', 'Effect of each input in the latest fit.')
        + card('c7', 'Recorded forecasts', `<p class="note">${esc(L.note)} ${L.chain.ok ? `${num(L.chain.entries, 0)} stored; the record is intact.` : `<b class="down">The record was altered at entry ${L.chain.broken_at}.</b>`}</p><div id="w"></div>`, 'Written before the open and never edited. Each is scored when its period ends.')
        + card('c5', 'Live results', '<div id="v"></div>', 'A few days say nothing about skill.')
        + card('', 'When it said 60%, how often did it happen?', '<div id="u"></div>', 'NIFTY 50, days the models had not seen.'));
      table($('#x'), [['Sessions ahead', x => x.h], ['Model', x => esc(x.model), null, 'l'], ['Right', x => pct(x.hit_rate)], ['Usual answer right', x => pct(x.base_hit_rate)], ['Error', x => num(x.brier, 4)], ['Usual-rate error', x => num(x.base_brier, 4)], ['Score', x => x.score == null ? 'same as usual rate' : num(x.score, 1)], ['Trusted', x => x.trusted ? 'Yes' : 'No', null, 'l']], s.index.flatMap(i => i.grades.map(x => ({ h: i.horizon, ...x }))));
      table($('#y'), [['Stock', x => esc(x.symbol), x => x.symbol], ['Model says', x => pct(x.model), x => x.model], ['Used', x => pct(x.probability), x => x.probability]], [...s.shares.highest, ...s.shares.lowest], { cls: 'tall' });
      table($('#z'), [['Input', x => esc(cap(x.name))], ['Effect', x => num(x.effect, 3), x => Math.abs(x.effect)]], s.shares.drivers);
      table($('#w'), [['Made', x => when(x.made_at)], ['Model', x => esc(x.model), null, 'l'], ['Sessions', x => x.horizon], ['Chance of a rise', x => pct(x.probability)], ['Result', x => x.happened == null ? 'Waiting' : `${x.happened ? 'Rose' : 'Fell'} ${spct(x.value, 2)}`, null, 'l']], L.recent, { cls: 'tall' });
      table($('#v'), [['Model', x => esc(x.model)], ['Sessions', x => x.horizon], ['Scored', x => x.scored], ['Waiting', x => x.waiting], ['Days', x => x.days], ['Right', x => x.scored ? pct(x.hit_rate) : '–'], ['Better than usual rate', x => x.scored ? spct(x.skill) : '–']], live.length ? live : L.scorecard);
      table($('#u'), [['Model', x => esc(x.model)], ['Sessions', x => x.h], ['Said', x => pct(x.said)], ['Happened', x => pct(x.happened)], ['Days', x => num(x.n, 0)]], s.index.flatMap(i => i.grades.filter(x => x.model !== 'Combined').flatMap(x => x.calibration.map(c => ({ h: i.horizon, model: x.model, ...c })))), { cls: 'tall' });
    } else if (part === 'events') {
      const F = s.flows, pol = [['RBI rate decision', s.rbi], ['US Federal Reserve decision', s.fed]].filter(x => x[1]).map(([name, x]) => ({ name, ...x }));
      put(card('', 'Latest filings', '<div id="x"></div>', 'NIFTY 200 companies, last five sessions, largest moves first. The move is against the average share on the first session after the filing, and may have another cause.')
        + card('', 'Coming up', '<div id="w"></div>', F ? `Institutions on ${esc(F.date)}, net: ${Object.entries(F.net).map(([k, v]) => `${esc(k)} ₹${num(v, 0)} Cr`).join(', ')}.` : ''),
        card('', 'What followed similar news since 2017', '<div id="y"></div>', `${num(s.filings, 0)} filings read. Returns are against the average share. "Before costs" is from the open after the first reaction.`)
        + card('', 'Rate decisions and the NIFTY 50', '<div id="z"></div>', `The session that could first react.${s.us_inflation ? ` US consumer prices rose ${pct(s.us_inflation.yearly)} in the year to ${esc(s.us_inflation.month)}.` : ''} ${esc(s.notes.join(' '))}`));
      table($('#x'), [['Stock', x => esc(x.symbol), x => x.symbol], ['What', x => esc(x.kind), x => x.kind, 'l'], ['Filed', x => when(x.time), x => x.time], ['Move', x => col(x.reaction), x => x.reaction], ['Already reacted?', x => esc(x.reacted), null, 'l'], ['Similar news, next 20 sessions', x => x.record?.after20 == null ? '–' : `${spct(x.record.after20, 2)} (${num(x.record.events, 0)})`, x => x.record?.after20], ['Next 60', x => spct(x.record?.after60, 2), x => x.record?.after60], ['This company’s last ones, 20 sessions', x => x.examples.map(e => `${e.date}: ${spct(e.after20)}`).join('<br>') || 'None', null, 'l'], ['Filing', x => x.link ? `<a href="${esc(x.link)}" target="_blank" rel="noopener noreferrer">${esc(x.text.slice(0, 90))}</a>` : esc(x.text.slice(0, 90)), null, 'l wrap']], s.recent, { cls: 'tall' });
      table($('#y'), [['News', x => esc(x.kind), x => x.kind], ['First reaction', x => esc(x.side), x => x.side, 'l'], ['Events', x => num(x.events, 0), x => x.events], ['Usual move that day', x => pct(x.typical_move), x => x.typical_move], ['5 sessions, before costs', x => col(x.after5, v => spct(v, 2)), x => x.after5], ['20 sessions', x => col(x.after20, v => spct(v, 2)), x => x.after20], ['60 sessions', x => col(x.after60, v => spct(v, 2)), x => x.after60], ['20 sessions, after costs', x => col(x.net20, v => spct(v, 2)), x => x.net20], ['Score', x => sc1(x.score20), x => x.score20]], s.tested, { cls: 'tall' });
      table($('#z'), [['Decision', x => esc(x.name)], ['Times', x => x.events], ['Average size of move', x => pct(x.average_size, 2)], ['Ordinary day', x => pct(x.ordinary_size, 2)], ['Rose', x => pct(x.rose, 0)], ['Ordinary day', x => pct(x.ordinary_rose, 0)]], pol);
      table($('#w'), [['Date', x => x.date], ['Stock', x => esc(x.symbol), null, 'l'], ['Board meeting', x => esc(x.purpose), null, 'l wrap']], s.calendar ?? [], { cls: 'tall', empty: 'No meetings announced.' });
    } else if (part === 'checks') {
      put(card('c5', 'Two exchanges compared', `<div class="tiles">${tile('Closes compared', s.compared, `on ${s.date}`)}${tile('Middle gap, NSE and BSE', pct(s.median_gap, 2))}${tile('Differ by over 1%', s.disagree.length)}${tile('Sessions added to stored data', s.added_sessions)}</div><div id="x"></div>${s.notes.length ? `<ul>${s.notes.map(n => `<li>${esc(n)}</li>`).join('')}</ul>` : ''}`, 'Small gaps are normal: the exchanges close on different trades.')
        + card('c7', 'Price source now', '<div id="y"></div>', `${esc(s.provider)}, beside NSE's official close.`) + card('', 'Unusual bars, past year', '<div id="z"></div>', 'Moves above 20% and volume above 20 times normal are often real. Missing or impossible bars are faults.'), card('', 'Index closes corrected', '<div id="v"></div>', 'Closes the price vendor left out or got wrong. Every part of QuantX uses NSE’s value.') + card('', 'Data providers', '<div id="w"></div>', 'Checked on 24 December 2026.') + card('', 'What each market has behind it', '<div id="cv"></div>'));
      table($('#cv'), [['Market', x => esc(x.asset)], ['Prices', x => esc(x.prices), null, 'l wrap'], ['History', x => esc(x.history), null, 'l wrap'], ['Research', x => esc(x.research), null, 'l wrap'], ['Paper trading', x => esc(x.paper), null, 'l'], ['Real orders', x => esc(x.live_orders), null, 'l']], r.coverage);
      table($('#x'), [['Stock', x => esc(x.symbol)], ['NSE', x => num(x.nse)], ['BSE', x => num(x.bse)], ['Gap', x => spct(x.gap, 2)]], s.disagree, { empty: 'None differ by more than 1%.' });
      table($('#v'), [['Date', x => x.date, x => x.date], ['Index', x => esc(x.index), x => x.index, 'l'], ['Vendor', x => x.stored == null ? 'Missing' : num(x.stored)], ['NSE', x => x.official == null ? 'Could not check' : num(x.official)], ['Error', x => x.official == null || x.stored == null ? '–' : spct(x.stored / x.official - 1, 2)]], s.index_fixes, { cls: 'tall', empty: 'None.' });
      table($('#y'), [['Stock', x => esc(x.symbol)], ['Last', x => num(x.last)], ['Bid', x => num(x.bid)], ['Ask', x => num(x.ask)], ['Gap', x => x.gap == null ? 'No close' : spct(x.gap, 2)], ['Traded', x => `${brief(x.traded_at)}<br><span class="note">${esc(x.status)}</span>`, null, 'l'], ['Usable', x => x.suspect ? 'No' : 'Yes', null, 'l']], s.quotes);
      const F = { missing: 'missing', impossible: 'impossible', duplicates: 'repeated', out_of_order: 'out of order', not_a_session: 'on a closed day', large_moves: 'large moves', volume_spikes: 'volume spikes', no_volume: 'without volume' };
      table($('#z'), [['Stock', x => esc(x.symbol), x => x.symbol], ['Found', x => Object.entries(F).filter(([k]) => x[k]).map(([k, v]) => `${x[k]} ${v}`).join(', '), null, 'l wrap']], s.faults, { cls: 'tall', empty: 'Nothing unusual.' });
      table($('#w'), [['Provider', x => esc(x.name)], ['Cost', x => esc(x.cost), null, 'l wrap'], ['Needs', x => esc(x.needs), null, 'l wrap'], ['Limits', x => esc(x.limits), null, 'l wrap'], ['History', x => esc(x.history), null, 'l wrap'], ['Streaming', x => esc(x.stream), null, 'l'], ['Covers', x => esc(x.covers), null, 'l wrap'], ['How checked', x => esc(x.checked), null, 'l wrap'], ['Status', x => esc(x.status), null, 'l wrap']], s.providers);
    } else if (part === 'companies') {
      put(card('', 'Companies', '<div id="x"></div>', 'Latest annual accounts. Quality and price are ranks within the sector, and have not been shown to predict returns.'), s.skipped.length ? card('', 'Left out', '<div id="y"></div>') : '');
      table($('#x'), [['Stock', x => esc(x.symbol), x => x.symbol], ['Sector', x => esc(x.sector), x => x.sector, 'l'], ['Quality', x => pct(x.quality, 0), x => x.quality], ['Price rank', x => pct(x.value, 0), x => x.value], ['ROE', x => pct(x.roe, 0), x => x.roe], ['Profit growth', x => pct(x.profit_growth, 0), x => x.profit_growth], ['Debt/equity', x => num(x.debt_equity, 1), x => x.debt_equity], ['P/E', x => num(x.pe, 0), x => x.pe], ['Concerns', x => x.flags.length, x => x.flags.length]], s.companies, { cls: 'tall' });
      if (s.skipped.length) table($('#y'), [['Stock', x => esc(x.symbol)], ['Why', x => esc(x.why), null, 'l']], s.skipped);
    } else if (part === 'ipo') {
      const t = s.study;
      put(card('', 'Open and upcoming issues', '<div id="x"></div>') , card('', `${t.issues} mainboard issues, ${t.first} to ${t.last}`, `<div class="tiles">${tile('Closed day one above offer', pct(t.listing_close.positive, 0), `median ${spct(t.listing_close.median)}`)}${tile('Beat NIFTY 50 over the next year', pct(t.year_excess.positive, 0), `median ${spct(t.year_excess.median)}`)}${tile('Average against NIFTY 50', spct(t.year_excess.mean), 'lifted by a few large winners')}${tile('Worst tenth, first year', spct(t.year.worst_tenth), 'or worse')}</div><div id="y"></div>`, 'Listing gains assume you were allotted shares. In popular issues most applicants are not.'));
      table($('#x'), [['Company', x => esc(x.company)], ['Board', x => x.board, null, 'l'], ['Offer', x => esc(x.price), null, 'l'], ['Bids, times', x => x.times == null ? 'Not open' : num(x.times), x => x.times], ['Closes', x => esc(x.closes), null, 'l']], s.issues, { empty: 'No issues are open or announced.' });
      table($('#y'), [['Listed in', x => x.year], ['Issues', x => x.issues], ['Median day-one gain', x => col(x.median_listing)], ['Closed above offer', x => pct(x.positive, 0)], ['Median against NIFTY, next year', x => col(x.median_year_excess)]], t.by_year);
    } else if (part === 'intraday') {
      const t = s.study;
      put('', card('', 'Rules tested', '<div id="x"></div>', `Hourly bars for ${t.stocks} NIFTY 50 stocks over ${t.sessions} sessions, ${t.first} to ${t.last}. Averages give each day equal weight.`));
      table($('#x'), [['Rule', x => esc(x.name)], ['Trades', x => num(x.trades, 0)], ['Before costs', x => col(x.gross, v => spct(v, 3))], ['Cost', x => pct(x.cost, 3)], ['After costs', x => col(x.net, v => spct(v, 3))], ['Score', x => num(x.score, 1)], ['Won', x => pct(x.win_rate, 0)]], t.rules);
    } else if (part === 'options') {
      put(card('', 'What options price in', '<div id="x"></div>', `Nearest expiry, NSE file of ${s.stamp.as_of.slice(0, 10)}. Not a trading signal.`),
        card('', 'Structures tested since 2017', '<div id="y"></div>', 'One trade per monthly expiry: enter at the close after an expiry, hold to the next. Results are shares of index value per month. Prices are NSE closes, and the spread is assumed.')
        + card('', 'This month’s contracts', '<div id="z"></div>', 'What each would cost, make and lose per unit in index points, after costs. A structure with unlimited loss is never recommended.'));
      table($('#y'), [['Index', x => x.symbol, x => x.symbol], ['Structure', x => cap(x.structure.toLowerCase()), x => x.structure, 'l'], ['Used', x => esc(x.when), x => x.when, 'l wrap'], ['Months', x => x.trades, x => x.trades], ['Before costs', x => col(x.gross, v => spct(v, 2)), x => x.gross], ['After costs', x => col(x.net, v => spct(v, 2)), x => x.net], ['Score', x => sc1(x.score), x => x.score], ['Won', x => pct(x.won, 0), x => x.won], ['Worst month', x => col(x.worst), x => x.worst], ['Passes', x => x.passes ? 'Yes' : 'No', null, 'l']], s.tested, { cls: 'tall' });
      const lim = v => v == null ? 'Unlimited' : num(v, 0);
      table($('#z'), [['Index', x => x.symbol, x => x.symbol], ['Structure', x => cap(x.structure.toLowerCase()), x => x.structure, 'l'], ['Expiry', x => x.expiry, null, 'l'], ['Legs', x => x.legs.map(g => `${g.qty > 0 ? 'Buy' : 'Sell'} ${num(g.strike, 0)} ${g.kind === 'CE' ? 'call' : 'put'} at ${num(g.price)}`).join('<br>'), null, 'l'], ['Most it can make', x => lim(x.max_profit), x => x.max_profit], ['Most it can lose', x => lim(x.max_loss), x => x.max_loss], ['Make per 1 risked', x => x.max_profit != null && x.max_loss ? num(x.max_profit / -x.max_loss) : '–'], ['Breaks even at', x => x.breakeven.map(v => num(v, 0)).join(', ')], ['Costs', x => num(x.cost, 1), x => x.cost], ['Delta', x => num(x.greeks?.delta)], ['Gamma', x => num(x.greeks?.gamma, 5)], ['Theta, a day', x => num(x.greeks?.theta, 1)], ['Vega', x => num(x.greeks?.vega, 1)], ['Verdict', x => x.passes ? 'Passes' : 'No trade', null, 'l']], s.contracts, { cls: 'tall' });
      table($('#x'), [['Underlying', x => esc(x.symbol), x => x.symbol], ['Expiry', x => x.expiry, x => x.expiry, 'l'], ['Implied volatility', x => pct(x.atm_iv), x => x.atm_iv], ['Realised, 20 sessions', x => pct(x.realised), x => x.realised], ['Put/call open interest', x => num(x.put_call_oi), x => x.put_call_oi], ['Most calls at', x => num(x.most_calls, 0)], ['Most puts at', x => num(x.most_puts, 0)]], s.rows, { cls: 'tall' });
    } else if (part === 'funds') {
      put(card('', 'Funds', `<label>Category<select id="c">${s.categories.map((c, i) => `<option value="${i}">${esc(c.name)}</option>`).join('')}</select></label><div id="x"></div>`, `Direct growth plans. The Nifty 50 index fund returned ${pct(s.index_fund.y5)} a year over five years.`));
      const draw = i => table($('#x'), [['Fund', x => esc(x.name), x => x.name.toLowerCase()], ['1 year', x => col(x.y1), x => x.y1], ['3 years, a year', x => col(x.y3), x => x.y3], ['5 years, a year', x => col(x.y5), x => x.y5], ['Monthly SIP, 5 years', x => col(x.sip5), x => x.sip5], ['Worst fall', x => pct(x.worst_fall), x => x.worst_fall], ['3-year periods ahead of index', x => x.beat_index == null ? 'Too new' : pct(x.beat_index, 0), x => x.beat_index]], s.categories[i].funds, { cls: 'tall' });
      $('#c').onchange = e => draw(+e.target.value); draw(0);
    } else if (part === 'bonds') {
      put(card('', 'Last traded', '<div id="x"></div>', `Yields are ranges because the file omits the maturity month and whether interest is in the price. Thinly traded prices are not used for verdicts. 3-month rate: ${pct(s.cash_rate, 2)}.`));
      table($('#x'), [['Bond', x => esc(x.name), x => x.name], ['Price', x => num(x.price), x => x.price], ['Yield from', x => pct(x.low, 2), x => x.low], ['to', x => pct(x.high, 2), x => x.high], ['Years', x => num(x.years, 1), x => x.years], ['Rate sensitivity', x => num(x.duration, 1) + '%', x => x.duration], ['Traded', x => inr(x.traded), x => x.traded], ['Usable', x => x.reliable ? 'Yes' : 'No', x => +x.reliable, 'l']], s.rows, { cls: 'tall' });
    } else if (part === 'portfolio' && s.sectors) {
      put(card('', 'Summary', `<div class="tiles">${tile('Value', inr(s.value))}${tile('Gain on cost', col(s.value / s.cost - 1))}${s.risk ? tile('One bad day in twenty', '−' + pct(s.risk.var95), 'or worse') : ''}</div><div id="x"></div>${s.unpriced.length ? `<p class="note">No price here, so left out: ${esc(s.unpriced.join(', '))}.</p>` : ''}`));
      table($('#x'), [['Sector', x => esc(x.sector)], ['Weight', x => pct(x.weight, 0)]], s.sectors);
    } else put();
  },

  async market() {
    const [m, rep] = await Promise.all([api('market'), api('report').catch(() => null)]), g = m.regime, Q = Object.entries(rep?.sections.quotes ?? {}).filter(([k]) => k !== 'Indian market');
    main.innerHTML = `<h1>${{ bull: 'The market is rising', bear: 'The market is falling', sideways: 'The market is moving sideways', volatile: 'The market is unusually jumpy', unknown: 'Too little history to describe the market' }[g.label]}</h1><p class="sub">At the close of ${day(m.date)}. The NIFTY 50 is ${pct(Math.abs(g.trend))} ${g.trend < 0 ? 'below' : 'above'} its average of the last 200 days, and ${pct(g.breadth, 0)} of ${m.universe} stocks are above theirs. Prices have swung more than on ${pct(g.vol_pct, 0)} of days in the last two years.</p>
      <div class="grid">${card('', '', `<div class="tiles">${m.indices.map(i => tile(esc(i.name), num(i.last), `${col(i.day, v => spct(v, 2))} day, ${col(i.year)} year${i.date === m.date ? "" : `. Last bar ${i.date}`}`)).join('')}${tile('Advancing / declining', `${m.breadth.advancing} / ${m.breadth.declining}`, `${m.breadth.highs_52w} at 52-week highs, ${m.breadth.lows_52w} at lows`)}</div>`)}
      ${card('c8', `${m.universe} and its 200-day average`, '<div id="a"></div>')}${card('c4', 'Sector returns, past month', '<div id="b"></div>', 'Equal-weight average of each sector’s stocks.')}
      ${card('c8', 'Stocks', '<div id="c"></div>')}${card('c4', 'Unusual today', '<div id="d"></div>', 'Moves beyond 3 standard deviations, or volume above 2.5 times normal.')}
      ${Q.map(([k], i) => card('c6', esc(k), `<div id="g${i}"></div>`, k === 'Commodities' ? 'Futures change contract every month or so, which distorts month and year changes.' : '')).join('')}</div>`;
    Q.forEach(([, rows], i) => quotes($('#g' + i), rows));
    line($('#a'), { x: m.chart.dates, series: [{ name: m.universe, values: m.chart.index, color: S[0] }, { name: '200-day average', values: m.chart.sma200, color: S[1] }], fmt: v => num(v, 0), height: 300 });
    bars($('#b'), m.sectors.sort((a, b) => b.month - a.month).map(s => ({ label: s.sector.length > 22 ? s.sector.slice(0, 21) + '…' : s.sector, value: s.month, note: `${s.sector}: day ${spct(s.day)}, week ${spct(s.week)}, year ${spct(s.year)}` })), spct);
    table($('#c'), [['Stock', r => esc(r.symbol), r => r.symbol], ['Sector', r => esc(r.sector), r => r.sector, 'l'], ['Close', r => num(r.close), r => r.close], ['Day', r => col(r.ret, v => spct(v, 2)), r => r.ret], ['Size of move', r => num(Math.abs(r.z), 1) + '× usual', r => Math.abs(r.z)], ['Volume', r => num(r.volume_ratio, 1) + '× usual', r => r.volume_ratio], ['Month', r => col(r.month), r => r.month], ['Year', r => col(r.year), r => r.year]], m.stocks, { cls: 'tall' });
    table($('#d'), [['Stock', r => esc(r.symbol)], ['Day', r => col(r.ret, v => spct(v, 2))], ['Size of move', r => num(Math.abs(r.z), 1) + '× usual'], ['Volume', r => num(r.volume_ratio, 1) + '× usual']], m.anomalies, { empty: 'No unusual moves on this bar.' });
  },

  async opportunities() {
    const s = await api('scanner'), proven = s.setups.some(x => x.t >= s.min_t), stocks = new Set(s.opportunities.map(o => o.symbol)).size;
    main.innerHTML = `<h1>${stocks} stock${stocks === 1 ? ' shows' : 's show'} a trade pattern</h1><p class="sub">${proven ? 'At least one pattern has beaten luck in past tests.' : 'None of these patterns has beaten luck in past tests, so QuantX does not trade them.'} Close of ${day(s.date)}.</p>
      <div class="grid">${card('c7', 'Stocks showing a pattern', '<div id="o"></div>', 'Select one to see the case for and against. The score, out of 100, ranks what to research first. It is not a chance of profit.')}<section class="card c5" id="com" aria-live="polite"><h2>For and against</h2><p class="note">Select a stock to see each reviewer’s view, the objections and the decision.</p></section>
      ${card('', 'Be careful with these', '<div id="v"></div>')}
      ${behind(card('', 'What each pattern has been worth', '<div id="e"></div>', `Average result of the trade the practice account would make: buy at the next open, sell at the stop or after 20 sessions, against cash. A pattern must also beat the average stock. The t-statistic is the weaker of the two tests, and trading needs ${s.min_t} because four patterns are re-tested every day.`))}</div>`;
    table($('#e'), [['Pattern', r => cap(r.name)], ['Rule', r => esc(cap(r.rule)), null, 'l'], ['Signals', r => num(r.events, 0)], ['Over cash', r => col(r.edge, v => spct(v, 2))], ['After costs', r => col(r.net_edge, v => spct(v, 2))], ['Over average stock, after costs', r => col(r.vs_universe, v => spct(v, 2))], ['t-statistic', r => num(r.t)], ['Days in profit', r => pct(r.hit_rate, 0)]], s.setups);
    table($('#o'), [['Stock', r => esc(r.symbol), r => r.symbol], ['Pattern', r => cap(r.setup), r => r.setup, 'l'], ['Score', r => num(r.score, 0), r => r.score], ['Planned exit if it falls', r => pct(Math.abs(r.downside)), r => Math.abs(r.downside)], ['Trading cost', r => pct(r.cost, 2), r => r.cost]], s.opportunities, {
      cls: 'tall', empty: 'No setup is active on this bar.', pick: async o => { const c = $('#com'); try { c.innerHTML = committee(await api(`committee/${o.setup}/${encodeURIComponent(o.symbol)}`)) + `<p class="note">Score ${num(o.score, 0)}: evidence ${num(o.parts.evidence, 0)} of 50, strength ${num(o.parts.strength, 0)} of 30, ease of trading ${num(o.parts.liquidity, 0)} of 20.</p>`; } catch (e) { c.innerHTML = `<p>${esc(e.message)}</p>`; } c.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); } });
    table($('#v'), [['Stock', r => esc(r.symbol)], ['Why', r => esc(r.reasons.join('; ')), null, 'l wrap']], s.avoid);
  },

  async strategies() {
    const r = await api('research'), ok = r.strategies.filter(s => s.accepted).length;
    const word = x => x.accepted ? '<span class="tag good">✓ Passed</span>' : `<span class="tag bad">✕ ${x.verdict === 'negative' ? 'Did worse than its benchmark' : 'Not proven'}</span>`;
    main.innerHTML = `<h1>${ok ? `${ok} of ${r.strategies.length} strategies passed the tests` : `None of the ${r.strategies.length} strategies has proved itself`}</h1>
      <p class="sub">Each was tested on ${esc(r.universe)} stocks from ${day(r.period.oos_from)} to ${day(r.period.last)}, after costs, on days it had not seen. Past returns do not predict future ones.</p>
      ${r.stale ? '<p><span class="tag bad">Out of date</span> Prices have changed since this ran. Press Update data on the Home page.</p>' : ''}
      <div class="grid">${card('', '', '<div id="t"></div>', 'Not proven means the result could be luck. Select a strategy to see its history.')}</div><div id="s"></div>
      <div class="grid">${behind(card('', 'All measurements', '<div id="all"></div>', `Parameters are chosen on the previous three years, then traded for the next six months. To pass, a strategy needs an active-return t-statistic of at least ${r.gates.t_stat}, a deflated Sharpe probability of at least ${r.gates.dsr}, an overfitting probability of at most ${r.gates.pbo}, and a positive active return at twice the assumed costs. “Worse” means the whole 95% interval is below zero. Alpha is the return left after removing market exposure.`) + card('', 'Read these results with care', `<ul>${r.caveats.map(c => `<li>${esc(c)}</li>`).join('')}</ul>`), 'Show all measurements and limits')}</div>`;
    const bm = Object.entries(r.benchmarks).map(([name, o]) => ({ name, oos: o, bench: true })), tag = x => x.bench ? '<span class="note">Benchmark</span>' : word(x);
    table($('#t'), [['Strategy', x => plain(x.name)], ['Result', tag, null, 'l'], ['Return a year', x => pct(x.oos.cagr)], ['Worst fall', x => pct(x.oos.max_drawdown)], ['Against benchmark', x => x.bench ? '–' : col(x.validation.active_return)]],
      [...r.strategies, ...bm.filter(x => !x.name.includes('hindsight'))], { pick: x => x.bench || (detail(x), $('#s').scrollIntoView({ behavior: 'smooth' })) });
    table($('#all'), [['Strategy', x => cap(x.name)], ['Verdict', tag, null, 'l'], ['CAGR', x => pct(x.oos.cagr)], ['Sharpe', x => num(x.oos.sharpe)], ['Max drawdown', x => pct(x.oos.max_drawdown)], ['Yearly turnover', x => x.bench ? '–' : num(x.oos.annual_turnover, 1) + 'x'], ['Yearly cost', x => x.bench ? '–' : pct(x.oos.annual_cost_drag)], ['Active return', x => x.bench ? '–' : col(x.validation.active_return)], ['Active t', x => x.bench ? '–' : num(x.validation.t_stat)], ['Beta', x => x.bench ? '–' : num(x.validation.beta)], ['Alpha', x => x.bench ? '–' : col(x.validation.alpha)], ['Deflated Sharpe', x => x.bench ? '–' : num(x.validation.dsr)], ['Overfit prob.', x => x.bench ? '–' : num(x.validation.pbo)]], [...r.strategies, ...bm]);
    const params = p => Object.entries(p).map(([k, v]) => `${words(k)} ${v}`).join(', ');
    const detail = s => {
      const v = s.validation, o = s.oos;
      $('#s').innerHTML = `<div class="grid">${card('c8', `${cap(s.name)} against ${plain(s.benchmark).toLowerCase()}`, '<div id="c1"></div>', 'What ₹1 would have become, after costs.')}
        ${card('c4', s.accepted ? 'Why it passed' : 'Why it did not pass', `<p>${s.accepted ? 'It beat its benchmark by more than luck explains.' : s.verdict === 'negative' ? 'It did worse than its benchmark, by more than luck explains.' : 'Its result is too close to its benchmark to tell skill from luck.'}</p><h2>The idea</h2><p>${esc(s.hypothesis)}</p>`)}
        ${behind(card('c4', 'Tests', `<ul>${(s.failures.length ? s.failures : ['It cleared every gate.']).map(f => `<li>${esc(f[0].toUpperCase() + f.slice(1))}</li>`).join('')}</ul><h2>Rule</h2><p>${esc(s.math)}</p><p class="note">${esc(s.assumptions)} Costs: ${esc(s.costs)}.</p>`) + card('c8', 'Falls from the highest point', '<div id="c2"></div>') + card('c4', 'Uncertainty', `<div class="tiles">${tile('Sharpe, 95% interval', `${num(v.sharpe_ci[0])} to ${num(v.sharpe_ci[1])}`)}${tile('Active return, 95% interval', `${spct(v.active_ci[0])} to ${spct(v.active_ci[1])}`)}${tile('Alpha t-statistic', num(v.alpha_t), 'after removing market exposure')}${tile('Sharpe expected from luck', num(v.luck_threshold_annual), `best of ${v.trials} skill-less trials`)}${tile('95% VaR, one day', pct(o.var95, 2), `breached ${s.var_test.breaches} times, ${num(s.var_test.expected, 0)} expected`)}${tile('Expected shortfall', pct(o.es95, 2))}</div>`)
        + card('c4', 'Sharpe at multiples of assumed costs', '<div id="c3"></div>') + card('c4', 'Return by year', '<div id="c4"></div>')
        + card('', 'Parameters chosen in each window', '<div id="c5"></div>')
        + card('', 'Every configuration tried', '<div id="c6"></div>', 'Full-sample figures, shown so the search is visible. The best row here is not evidence.'))}</div>`;
      line($('#c1'), { x: s.curve.dates, series: [{ name: cap(s.name), values: s.curve.strategy, color: S[0] }, { name: plain(s.benchmark), values: s.curve.benchmark, color: S[1] }], fmt: x => num(x) });
      line($('#c2'), { x: s.curve.dates, series: [{ name: 'Drawdown', values: s.curve.drawdown, color: S[0] }], fmt: x => pct(x, 0), zero: true, area: true, height: 180 });
      bars($('#c3'), Object.entries(s.cost_sensitivity).map(([k, x]) => ({ label: k + 'x', value: x })), x => num(x));
      table($('#c4'), [['Year', y => y.year], ['Strategy', y => col(y.strategy)], ['Benchmark', y => col(y.benchmark)]], s.years);
      table($('#c5'), [['From', f => f.from], ['Parameters', f => esc(params(f.params)), null, 'l'], ['Active', f => col(f.active_return)]], s.folds, { cls: 'tall' });
      table($('#c6'), [['Parameters', g => esc(params(g.params))], ['Sharpe', g => num(g.sharpe), g => g.sharpe], ['Active return', g => col(g.active_return), g => g.active_return]], s.grid);
    };
    detail(r.strategies[0]);
  },

  async paper() {
    const p = await api('paper'), k = p.risk, atEnd = p.date === p.latest_bar || !!p.calendar_problem;
    main.innerHTML = `<h1>${inr(p.equity)} practice account</h1><p class="sub">Pretend money, real past prices. Nothing here can place a real order. The account has reached ${day(p.date)}${atEnd ? '' : `; prices run to ${day(p.latest_bar)}`}.</p>
      ${p.calendar_problem ? `<p><span class="tag bad">✕ Wrong calendar</span> ${esc(p.calendar_problem)}</p>` : ''}
      ${p.killed ? '<p><span class="tag bad">✕ Emergency stop is on</span> Everything is being sold and nothing new is bought. Start again to resume.</p>' : p.halt ? `<p><span class="tag bad">Entries paused</span> ${esc(p.halt)}</p>` : ''}
      <div class="row"><button class="b primary" data-n="1" ${atEnd ? 'disabled' : ''}>Run next day</button><button class="b" data-n="20" ${atEnd ? 'disabled' : ''}>Run 20 days</button><button class="b" id="reset">Start again</button><button class="b danger" id="kill" ${p.killed ? 'disabled' : ''}>Emergency stop</button><span class="note" id="msg" role="status">${p.calendar_problem ? '' : atEnd ? 'Up to date. Press Update data on the Home page for newer prices.' : ''}</span></div>
      <div class="grid">${card('', '', `<div class="tiles">${tile('Profit so far', col(p.return), p.fills.length ? 'includes interest on idle cash' : 'interest on idle cash only; no trades made')}${tile('Cash', inr(p.cash))}${tile('Finished trades', p.trades_closed, p.win_rate == null ? '' : `${pct(p.win_rate, 0)} profitable`)}${tile('Profit from finished trades', inr(p.realised_pnl))}${tile('Fees paid', inr(p.fees))}${tile('Worst fall', pct(p.stats?.max_drawdown))}</div>`)}
      ${card('c8', 'Compared with simple choices', '<div id="q"></div>', 'What ₹1 became. “All stocks equally” buys every stock on the list and rebalances monthly, after costs. Cash earns the 3-month rate.' + (p.fills.length ? '' : ' With no trades yet, the account and cash lines are the same.'))}
      ${card('c4', 'Waiting for the next morning', '<div id="ord"></div>')}
      ${card('', 'Holdings', '<div id="pos"></div>')}
      ${k ? card('c4', 'Share of portfolio risk', '<div id="rc"></div>', `Annual volatility ${pct(k.vol)}. One-day 95% VaR ${pct(k.hist_var, 2)}, expected shortfall ${pct(k.hist_es, 2)}.`) + card('c4', 'Stress replays', '<div id="st"></div>', 'Today’s weights through past episodes.') + card('c4', 'Sector exposure', '<div id="se"></div>', `Limit ${pct(p.limits.max_sector, 0)} per sector.`) : ''}
      ${card('', 'Past trades', '<div id="f"></div>')}
      ${behind(card('', '', `<p>Each day the account carries out last night’s orders at the opening price, sells anything that has fallen to its stop, checks its loss limits, and then reviews the market for tomorrow. Its return for the risk taken (Sharpe) is ${num(p.stats?.sharpe)}.</p><p>“Start again” wipes the account and goes back 250 trading days. The <a href="#audit">decision log</a> is kept.</p>`), 'How the account works')}</div>`;
    if (p.curve.dates.length > 1) line($('#q'), { x: p.curve.dates, series: [{ name: 'Practice account', values: p.curve.equity, color: S[0] }, { name: 'All stocks equally', values: p.curve.benchmark, color: S[1] }, { name: 'Cash', values: p.curve.cash, color: S[2] }], fmt: v => num(v, 3) });
    else $('#q').innerHTML = '<p class="note">Run a day to start the chart.</p>';
    table($('#ord'), [['Stock', o => esc(o.symbol)], ['Side', o => o.qty > 0 ? 'Buy' : 'Sell'], ['Shares', o => num(Math.abs(o.qty), 0)], ['Reason', o => cap(o.reason), null, 'l']], p.orders, { empty: 'Nothing to buy or sell. No idea passed the tests.' });
    table($('#pos'), [['Stock', x => esc(x.symbol)], ['Sector', x => esc(x.sector), null, 'l'], ['Opened', x => x.opened], ['Setup', x => cap(x.reason), null, 'l'], ['Shares', x => num(x.qty, 0)], ['Entry', x => num(x.entry)], ['Mark', x => num(x.mark)], ['Stop', x => num(x.stop)], ['Weight', x => pct(x.weight)], ['Profit', x => col(x.pnl, inr)]], p.positions, { empty: 'All cash.' });
    table($('#f'), [['Date', x => x.date], ['Stock', x => esc(x.symbol), null, 'l'], ['Side', x => x.side === 'BUY' ? 'Buy' : 'Sell', null, 'l'], ['Shares', x => num(x.qty, 0)], ['Price', x => num(x.price)], ['Fees', x => inr(x.fees)], ['Reason', x => cap(x.reason), null, 'l'], ['Profit', x => x.pnl == null ? '–' : col(x.pnl, inr)]], p.fills, { cls: 'tall', empty: 'No trades yet.' });
    if (k) {
      bars($('#rc'), Object.entries(k.contributions).sort((a, b) => b[1] - a[1]).map(([label, value]) => ({ label, value })), v => pct(v, 0));
      bars($('#st'), k.stress.map(s => ({ label: s.episode, value: s.return, note: `${s.from} to ${s.to}. ${pct(s.coverage, 0)} of the book was listed then.` })), spct);
      bars($('#se'), Object.entries(k.sectors).map(([label, value]) => ({ label, value })), v => pct(v, 0));
    }
    const act = (b, f) => b.onclick = async () => { main.querySelectorAll('button.b').forEach(x => x.disabled = true); $('#msg').textContent = 'Working…'; try { await f(); await show(); } catch (e) { $('#msg').textContent = e.message; main.querySelectorAll('button.b').forEach(x => x.disabled = false); } };
    main.querySelectorAll('[data-n]').forEach(b => act(b, () => api('paper/step', { n: +b.dataset.n })));
    const twice = (b, text, f) => { const run = () => act(b, f); b.onclick = () => { b.textContent = text; run(); setTimeout(() => { if (b.isConnected && !b.disabled) show(); }, 5000); }; };
    twice($('#reset'), 'Wipe the account and start again?', () => api('paper/reset', { sessions: 250 }));
    twice($('#kill'), 'Sell everything and stop?', () => api('paper/kill', {}));
  },

  async options() {
    const d = await api('options/defaults'), atm = Math.round(d.spot / 100) * 100;
    main.innerHTML = `<h1>Option calculator</h1><p class="sub">Works out what an option should be worth, and what a position could make or lose. These are calculated values, not market prices. It starts from the last NIFTY close and India VIX.</p>
      <form class="row" id="f">${[['spot', 'Index level now', d.spot.toFixed(2)], ['strike', 'Strike price', atm], ['days', 'Days to expiry', 30], ['vol', 'Volatility %', (d.vol * 100).toFixed(1)], ['rate', 'Interest rate %', 6], ['div', 'Dividend yield %', 1.2]].map(([n, l, v]) => `<label>${l}<input name="${n}" value="${v}" type="number" step="any" required></label>`).join('')}
        <label>Type<select name="call"><option value="1">Call</option><option value="">Put</option></select></label>
        <label>Position<select name="st"><option value="straddle">Long straddle</option><option value="condor">Iron condor</option><option value="bull">Bull call spread</option><option value="covered">Short strangle</option><option value="single">Single option</option></select></label>
        <button class="b primary">Calculate</button><span id="err" class="note" role="alert"></span></form><div id="out"></div>`;
    const f = $('#f');
    const run = async e => {
      e?.preventDefault();
      const g = n => +f[n].value, K = g('strike'), w = Math.max(50, Math.round(K * .02 / 50) * 50), call = !!f.call.value;
      const L = (kind, strike, qty) => ({ kind, strike, qty });
      const legs = { straddle: [L('call', K, 1), L('put', K, 1)], condor: [L('put', K - 2 * w, 1), L('put', K - w, -1), L('call', K + w, -1), L('call', K + 2 * w, 1)], bull: [L('call', K, 1), L('call', K + w, -1)], covered: [L('put', K - w, -1), L('call', K + w, -1)], single: [L(call ? 'call' : 'put', K, 1)] }[f.st.value];
      let r; try { r = await api('options', { spot: g('spot'), strike: K, days: g('days'), vol: g('vol') / 100, rate: g('rate') / 100, div: g('div') / 100, call, legs }); $('#err').textContent = ''; } catch (x) { $('#err').textContent = x.message; return; }
      const s = r.strategy, lim = v => v == null ? 'Unlimited' : num(Math.abs(v));
      $('#out').innerHTML = `<div class="grid">${card('c8', esc(f.st.selectedOptions[0].text) + ': profit by underlying price', '<div id="pay"></div>', 'One unit of each leg. The dashed line is spot.')}
        ${card('c4', 'Position', `<div class="tiles">${tile(s.premium >= 0 ? 'Premium paid' : 'Premium received', num(Math.abs(s.premium)))}${tile('Largest profit', lim(s.max_profit))}${tile('Largest loss', lim(s.max_loss))}${tile('Breakeven', s.breakevens.map(b => num(b, 0)).join(', ') || '–')}${tile('Delta', num(s.greeks.delta, 3))}${tile('Theta per day', num(s.greeks.theta))}</div><p class="note" style="margin-top:12px">Risk-neutral probability of profit ${pct(s.risk_neutral_prob_profit, 0)}. That comes from the pricing model, not a forecast.</p>`)}
        ${behind(card('c4', `${call ? 'Call' : 'Put'} at ${num(K, 0)}`, '<div id="m"></div>', 'Independent methods should agree.')
        + card('c8', 'Greeks', `<div class="tiles">${tile('Delta', num(r.greeks.delta, 3))}${tile('Gamma', num(r.greeks.gamma, 6))}${tile('Theta', num(r.greeks.theta), 'per day')}${tile('Vega', num(r.greeks.vega), 'per volatility point')}${tile('Rho', num(r.greeks.rho), 'per rate point')}</div>`)
        + card('', 'Volatility smile under the Heston model', '<div id="sm"></div>', 'Implied volatility by strike distance in standard deviations. Illustrative parameters (reversion 3, volatility of volatility 0.5, correlation −0.6), not calibrated to market prices.'), 'Show the calculations')}</div>`;
      table($('#m'), [['Method', x => x[0]], ['Price', x => num(x[1])]], [['Black-Scholes', r.black_scholes], ['Binomial tree, European', r.tree], ['Binomial tree, American', r.american], [`Monte Carlo (±${num(r.mc_error)})`, r.monte_carlo]]);
      line($('#pay'), { x: s.grid, series: [{ name: 'At expiry', values: s.expiry_pnl, color: S[0] }, { name: 'Today', values: s.today_pnl, color: S[1] }], fmt: v => num(v, 0), xfmt: v => num(v, 0), zero: true, mark: g('spot') });
      line($('#sm'), { x: r.smile[0].x, series: r.smile.map((q, i) => ({ name: q.days + ' days', values: q.iv, color: S[i] })), fmt: v => pct(v), xfmt: v => v.toFixed(1) + 'σ' });
    };
    f.onsubmit = run; await run();
  },

  async exchange() {
    let seed = 1;
    main.innerHTML = `<h1>Exchange simulator</h1><p class="sub">Shows how an exchange matches buyers with sellers, using invented orders. Nothing on this page is NSE data. Arrivals follow the zero-intelligence model of Cont, Stoikov and Talreja.</p>
      <div class="row"><button class="b primary" id="new">Run another session</button></div><div id="bk"></div><div class="grid">${card('c8', 'Cost of buying, by order size', '<div id="ex"><p class="note">Running 360 simulated executions…</p></div>', 'Average price paid above the arrival mid, in ticks, over 30 simulated markets. Splitting an order lets the book refill between slices.')}<section class="card c4" id="bench"></section></div>`;
    const draw = async () => {
      const b = await api(`book?seed=${seed}`), top = Math.max(...b.bids.concat(b.asks).map(x => x.qty)), s = b.stats;
      const row = (x, c) => `<tr><td class="l">${x.orders}</td><td>${num(x.price, 0)}</td><td><span class="bar" style="width:${x.qty / top * 100}%;background:var(--${c})"></span><span class="n">${x.qty}</span></td></tr>`;
      $('#bk').innerHTML = `<div class="grid">${card('c4', 'Order book', `<table class="ladder"><thead><tr><th>Orders</th><th>Price, ticks</th><th>Quantity</th></tr></thead><tbody>${[...b.asks].reverse().map(x => row(x, 'neg')).join('')}<tr><td colspan="3" class="l note">Spread ${b.asks[0].price - b.bids[0].price} · bids below, asks above</td></tr>${b.bids.map(x => row(x, 's1')).join('')}</tbody></table>`)}
        ${card('c8', 'Mid price, ticks', `<div id="mid"></div><div class="tiles" style="margin-top:16px">${tile('Trades', num(s.trades, 0))}${tile('Volume', num(s.volume, 0))}${tile('VWAP', num(s.vwap))}${tile('Average spread', num(s.mean_spread), 'ticks')}${tile('Book imbalance', spct(s.imbalance, 0), 'top five levels')}${tile('Net aggressive flow', num(s.signed_flow, 0))}</div>`)}</div>`;
      line($('#mid'), { x: b.mid.map(m => m[0]), series: [{ name: 'Mid', values: b.mid.map(m => m[1]), color: S[0] }], fmt: v => num(v, 1), xfmt: v => num(v, 0) + 's' });
    };
    $('#new').onclick = () => { seed++; draw(); };
    const st = await api('status'), q = st.bench;
    $('#bench').innerHTML = `<h2>Engine benchmark</h2><p class="note">${q ? `Matching core only, on this machine: one thread, orders already in memory, no network, risk checks or persistence. ${pct(q.idle_share, 0)} of the operations change nothing, mostly cancels of orders already gone.` : 'Run <code>python -m quantx build</code>.'}</p>` + (q ? `<div class="tiles">${tile('Throughput', num(q.throughput_mops, 1) + 'M/s', `median of ${q.runs} runs, ${num(q.throughput_min, 1)} to ${num(q.throughput_max, 1)}`)}${tile('Through a queue', num(q.spsc_pipeline_mops, 1) + 'M/s', 'two threads')}${tile('Median latency', q.latency_ns.p50 + ' ns', `about ${q.latency_ns.timer} ns of it is the timer`)}${tile('99th percentile', q.latency_ns.p99 + ' ns')}</div>` : '');
    await draw();
    const ex = await api('book/execution'), sizes = [...new Set(ex.map(e => e.size))], sl = [...new Set(ex.map(e => e.slices))];
    if (!$('#ex')) return;
    line($('#ex'), { x: sizes, series: sl.map((n, i) => ({ name: n === 1 ? 'All at once' : `${n} slices`, color: S[i], values: sizes.map(z => ex.find(e => e.size === z && e.slices === n).cost) })), fmt: v => num(v, 1), xfmt: v => num(v, 0), zero: true });
    const partial = ex.filter(e => e.filled < .999), se = Math.max(...ex.map(e => e.se));
    $('#ex').insertAdjacentHTML('beforeend', `<p class="note">Standard errors reach ${num(se)} ticks, so small gaps between lines are noise.${partial.map(e => ` At size ${e.size} sent ${e.slices === 1 ? 'at once' : `in ${e.slices} slices`}, only ${pct(e.filled, 0)} filled, which understates its cost.`).join('')}</p>`);
  },

  async phone() {
    const p = await api('phone');
    if (!p.owner) { main.innerHTML = '<h1>Phone access</h1><p class="sub">You are signed in from another device. Settings can only be changed on the computer running QuantX.</p>'; return; }
    main.innerHTML = `<h1>Phone access is ${p.on ? 'on' : 'off'}</h1><p class="sub">Use QuantX on your phone while this computer is on and both are on the same Wi-Fi.</p>
      <div class="grid">${p.on ? card('', 'On your phone', `<p>Open the browser and type this address, then sign in with your password.</p><p class="address">${esc(p.address)}</p>${p.moved ? '<p><span class="tag bad">Wi-Fi has changed</span> Turn phone access off and on to get the new address.</p>' : ''}<button class="b" id="off">Turn off</button>`, 'If it does not open, the Wi-Fi may stop devices from reaching each other. Many shared and public networks do.') : ''}
      ${card('', p.password_set ? 'Change the password' : 'Choose a password', `<form class="row" id="f"><label>New password<input type="password" name="a" minlength="10" maxlength="200" autocomplete="new-password" required></label><label>Type it again<input type="password" name="b" autocomplete="new-password" required></label><button class="b ${p.password_set ? '' : 'primary'}">${p.password_set ? 'Change' : 'Save and turn on'}</button></form>`, 'At least 10 characters. Use one you use nowhere else: the Wi-Fi link is not encrypted. Changing it signs out every phone.')}
      ${p.password_set && !p.on ? card('', 'Turn on', '<button class="b primary" id="on">Turn on phone access</button>', 'It turns off by itself whenever QuantX is closed. Turn it on only on Wi-Fi you trust.') : ''}</div><p id="say" role="alert"></p>`;
    const send = async body => { try { await api('phone', body); await views.phone(); } catch (e) { $('#say').textContent = e.message; } };
    if ($('#on')) $('#on').onclick = () => send({ on: true });
    if ($('#off')) $('#off').onclick = () => send({ on: false });
    $('#f').onsubmit = e => { e.preventDefault(); const f = e.target; if (f.a.value !== f.b.value) { $('#say').textContent = 'The two passwords are different.'; return; } send({ on: p.on || !p.password_set, password: f.a.value }); };
  },

  async audit() {
    const [a, s] = await Promise.all([api('audit?limit=150'), api('status')]);
    main.innerHTML = `<h1>${a.chain.intact ? 'Every decision is on record' : 'The record was altered at entry ' + a.chain.broken_at}</h1><p class="sub">${num(a.chain.entries, 0)} ${a.chain.entries === 1 ? 'entry' : 'entries'}. ${a.chain.intact ? 'The record is intact: ' : ''}each entry is locked to the one before it, so a later change would show. ${a.chain.head ? `Head <code>${a.chain.head.slice(0, 16)}</code>.` : ''}</p>
      <form class="row" id="f"><label>Type<select name="kind"><option value="">All</option>${['DECISION', 'FILL', 'REJECT', 'KILL', 'RESET'].map(k => `<option value="${k}">${cap(k.toLowerCase())}</option>`).join('')}</select></label><label>Stock<input name="symbol" placeholder="RELIANCE"></label><button class="b">Filter</button></form>
      <div class="grid">${card('c7', 'Log', '<div id="l"></div>')}<section class="card c5" id="one"><h2>Entry</h2><p class="note">Select an entry to read the full record.</p></section>
      ${behind(card('c5', 'Data', `<div class="tiles">${tile('Latest bar', s.latest_bar)}${tile('Index members', s.members, `${s.symbols} including past members`)}${tile('Sessions', num(s.sessions, 0))}</div><p class="note" style="margin-top:12px">${esc(s.source)}. Fetched ${esc(s.fetched_at)}. ${num(s.corrections, 0)} vendor bars or adjustments were corrected against NSE’s official closes. Fingerprint <code>${s.fingerprint}</code>.${s.failed.length ? ` Failed: ${esc(s.failed.join(', '))}.` : ''}</p>`) + card('c7', 'Unusual prices', '<div id="q"></div>', 'Moves over 20% and gaps, listed for review.'), 'About the price data')}</div>`;
    const draw = rows => table($('#l'), [['#', r => r.seq], ['Date', r => r.date, null, 'l'], ['Type', r => cap(r.kind.toLowerCase()), null, 'l'], ['Stock', r => esc(r.payload.symbol ?? '–'), null, 'l'], ['Detail', r => esc(r.payload.action ? `${cap(r.payload.action.toLowerCase())}, ${words(r.payload.setup)}` : r.payload.side ? `${cap(r.payload.side.toLowerCase())} ${num(r.payload.qty, 0)} at ${num(r.payload.price)}` : r.payload.reason ?? ''), null, 'l']], rows, {
      cls: 'tall', empty: 'No matching entries.', pick: r => { $('#one').innerHTML = (r.kind === 'DECISION' ? committee(r.payload) : `<h2>${cap(r.kind.toLowerCase())}</h2><pre>${esc(JSON.stringify(r.payload, null, 1))}</pre>`) + `<p class="note">Hash <code>${r.hash.slice(0, 24)}</code></p>`; } });
    draw(a.entries);
    $('#f').onsubmit = async e => { e.preventDefault(); const q = new URLSearchParams({ limit: 300, kind: e.target.kind.value, symbol: e.target.symbol.value.trim().toUpperCase() }); draw((await api('audit?' + q)).entries); };
    table($('#q'), [['Stock', r => esc(r.symbol)], ['Issue', r => cap(r.issue), null, 'l'], ['Detail', r => esc(r.detail), null, 'l']], s.quality, { cls: 'tall' });
  },
};

function committee(d) {
  const meter = v => `<span class="meter"><i style="${v >= 0 ? 'left:50%' : `right:50%`};width:${Math.abs(v) * 50}%;background:var(--${v >= 0 ? 's1' : 'neg'})"></i></span> ${v > 0 ? '+' : ''}${v.toFixed(2)}`;
  return `<h2>${esc(d.symbol)}, ${words(d.setup)} <span class="tag ${d.action === 'BUY' ? 'good' : 'bad'}">${d.action === 'BUY' ? `✓ Buy ${pct(d.weight)} of equity` : '✕ No trade'}</span></h2>
    <ul>${d.reasons.map(r => `<li>${esc(r)}</li>`).join('')}</ul><p class="note">Reference ${num(d.reference_price)}, stop ${num(d.stop)}, held up to ${d.horizon_sessions} sessions.${d.conflict ? ` Disagreement: ${esc(d.conflict)}` : ''}</p>` +
    d.opinions.map(o => `<div class="opinion"><span class="stance">${o.weight ? meter(o.stance) : o.veto ? '<span class="tag bad">✕ Veto</span>' : '<span class="tag good">✓ Clear</span>'}</span><b>${esc(o.agent)}</b><p>${esc(o.summary)}</p>${o.objections.length ? `<ul class="note">${o.objections.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}</div>`).join('');
}


function quotes(host, rows) {
  table(host, [['Name', q => esc(q.name)], ['Last', q => num(q.last)], ['Day', q => col(q.day)], ['Month', q => col(q.month)], ['Year', q => col(q.year)], ['As of', q => q.stamp ? `${brief(q.stamp.as_of)}<br><span class="note">${esc(q.stamp.status)}</span>` : 'unavailable', null, 'l']], rows);
}

// The Update data button: starts the job, then follows it until it ends.
async function updater() {
  const b = $('#go'), say = s => { const w = $('#why'); if (w) w.textContent = s; };
  const follow = async was => {
    clearTimeout(timer);
    if (!b.isConnected) return;
    let u; try { u = await api('update'); } catch { say('Lost contact with QuantX. Trying again…'); timer = setTimeout(() => follow(was), 5000); return; }
    b.disabled = u.running;
    if (u.running) { say(`${u.step} (step ${u.at} of ${u.steps}). You can keep using QuantX.`); timer = setTimeout(() => follow(true), 3000); }
    else if (was) { if (u.error) say(`The update stopped: ${u.error}`); else { state(); show(); } }
    else say(u.error ? `The last update stopped: ${u.error}` : 'Gets the latest prices, then checks everything again. Takes a few minutes.');
  };
  b.onclick = async () => { b.disabled = true; say('Starting…'); try { await api('update', {}); follow(true); } catch (e) { say(e.message); b.disabled = false; } };
  await follow(false);
}

// Shown at the foot of any page that uses the word.
const WORDS = [
  ['Active return', /active[- ]return/i, 'How much better or worse a strategy did than its benchmark.'], ['Alpha', /\balpha\b/i, 'Return left after removing what the market as a whole explains.'],
  ['Benchmark', /benchmark/i, 'The simple choice a strategy has to beat, such as buying every stock equally.'], ['Beta', /\bbeta\b/i, 'How strongly something moves with the market. 1 means about the same.'],
  ['Breakeven', /break[s ]*even/i, 'The price at which a position neither gains nor loses.'], ['CAGR', /\bCAGR\b/, 'Average yearly growth, counting growth on growth.'], ['Call and put', /\b(call|put)s?\b/i, 'A call gains when the price rises above its strike; a put gains when it falls below.'],
  ['Debt/equity', /debt\/equity/i, 'What a company owes, compared with what its owners have put in and kept in it.'], ['Deflated Sharpe', /deflated sharpe/i, 'The chance that a result is real after allowing for how many ideas were tried.'],
  ['Delta, gamma, theta, vega, rho', /\b(gamma|theta|vega)\b/i, 'How an option’s price changes with the index, that change itself, time, volatility and interest rates.'], ['Expected shortfall', /expected shortfall/i, 'The average loss on the worst days.'],
  ['Expiry', /\bexpiry\b/i, 'The day an option or future ends.'], ['Implied volatility', /implied volatility/i, 'How much movement option prices assume.'], ['India VIX', /\bVIX\b/, 'How much movement NIFTY options expect over the next month. Higher means more nervous.'],
  ['NIFTY 50 and NIFTY 200', /NIFTY (50|200)/i, 'Lists of 50 and 200 of the largest companies on the National Stock Exchange.'], ['Open interest', /open interest/i, 'Contracts that are still open.'], ['Overfitting', /overfit/i, 'Fitting a rule so closely to the past that it fails later.'],
  ['P/E', /\bP\/E\b/, 'Share price divided by yearly profit per share. Higher means more expensive.'], ['ROE', /\bROE\b|return on equity/i, 'Yearly profit as a share of what owners have in the company.'], ['Score', /\bscore\b/i, 'For a tested rule, how far the result is from luck: 3.2 or more is needed to act. For a stock pattern, a rank out of 100 for what to research first.'],
  ['Session', /\bsessions?\b/i, 'A day when the exchange is open.'], ['Sharpe', /\bsharpe\b/i, 'Return earned for the risk taken. Above 1 is good; below 0 is worse than cash.'], ['SIP', /\bSIP\b/, 'Investing a fixed amount every month.'], ['Stop', /\bstop\b/i, 'A price at which a losing share is sold.'],
  ['t-statistic', /t-stat/i, 'How far a result is from luck. Nearer to 0 means luck could explain it.'], ['Value at risk (VaR)', /\bVaR\b/, 'A loss that should be passed on only one day in twenty.'], ['Volatility', /volatility/i, 'How much a price swings.'], ['Yield', /\byields?\b/i, 'Interest earned a year at today’s price.']];
function glossary() {
  $('.words')?.remove();
  const text = [main, ...main.querySelectorAll('*')].flatMap(x => [...x.childNodes].filter(n => n.nodeType === 3).map(n => n.data)).join(' '), hit = WORDS.filter(w => w[1].test(text));
  if (hit.length) main.insertAdjacentHTML('beforeend', `<details class="words"><summary>What the words mean</summary><dl>${hit.map(w => `<dt>${w[0]}</dt><dd>${w[2]}</dd>`).join('')}</dl></details>`);
}

const NAV = [
  ['', { today: 'Home', market: 'Market', paper: 'Practice account' }],
  ['Invest and trade', Object.fromEntries(TYPES.map(k => ['assets/' + k, PARTS[k]]))],
  ['Research', { 'assets/forecasts': 'Forecasts', 'assets/events': 'Company news', opportunities: 'Trade patterns', strategies: 'Strategy tests' }],
  ['Tools and records', { options: 'Option calculator', exchange: 'Exchange simulator', audit: 'Decision log', 'assets/checks': 'Data checks', phone: 'Phone access' }]];
const PAGES = Object.assign({}, ...NAV.map(g => g[1])), LISTS = ['market', 'opportunities', 'strategies', 'paper', 'audit'];
$('#nav').innerHTML = NAV.map(([g, l]) => (g ? `<h2>${g}</h2>` : '') + Object.entries(l).map(([k, v]) => `<a href="#${k}">${v}</a>`).join('')).join('');
const menu = open => { document.body.classList.toggle('open', open); $('#shade').hidden = !open; $('#menu').setAttribute('aria-expanded', open); };
$('#menu').onclick = () => { menu(true); $('#nav a').focus(); };
$('#shade').onclick = () => menu(false);
$('#side').onclick = e => { if (e.target.closest('a')) menu(false); };
addEventListener('keydown', e => { if (e.key === 'Escape' && document.body.classList.contains('open')) { menu(false); $('#menu').focus(); } });
const here = () => { const k = location.hash.slice(1); return PAGES[k] ? k : k === 'assets' ? 'assets/swing' : 'today'; };
async function show() {
  const k = here(), [view, sub] = k.split('/');
  if (sub) part = sub;
  document.querySelectorAll('nav a').forEach(a => a.hash === '#' + k ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
  $('#pick').hidden = !LISTS.includes(k);
  document.title = `${PAGES[k]} · QuantX`;
  try { await views[view](); } catch (e) { if (here() === k) main.innerHTML = `<section class="card error"><h1>This page could not load</h1><p>${esc(e.message)}</p></section>`; }
  if (here() === k) glossary();
}
const state = () => api('status').then(s => { $('#status').textContent = `Practice only. Real trading is off. Share prices to ${day(s.latest_bar)}.`; }).catch(() => {});
$('#uni').value = uni;
$('#uni').onchange = e => { uni = e.target.value; localStorage.setItem('universe', uni); main.innerHTML = '<p class="sub">Loading…</p>'; show(); };
addEventListener('hashchange', () => { main.innerHTML = '<p class="sub">Loading…</p>'; scrollTo(0, 0); show(); });
show();
state();
