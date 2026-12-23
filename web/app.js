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

const REGIME = { bull: 'Bull', bear: 'Bear', sideways: 'Sideways', volatile: 'Volatile', unknown: 'Unknown' };
const views = {
  async market() {
    const m = await api('market'), g = m.regime;
    main.innerHTML = `<h1>${REGIME[g.label]} market</h1><p class="sub">At the close of ${m.date}. The NIFTY 50 is ${spct(g.trend)} from its 200-day average, ${pct(g.breadth, 0)} of ${m.universe} stocks are above theirs, and 20-day volatility is ${pct(g.vol)}, higher than ${pct(g.vol_pct, 0)} of the last two years.</p>
      <div class="grid">${card('', '', `<div class="tiles">${m.indices.map(i => tile(esc(i.name), num(i.last), `${col(i.day, v => spct(v, 2))} day, ${col(i.year)} year${i.date === m.date ? "" : `. Last bar ${i.date}`}`)).join('')}${tile('Advancing / declining', `${m.breadth.advancing} / ${m.breadth.declining}`, `${m.breadth.highs_52w} at 52-week highs, ${m.breadth.lows_52w} at lows`)}</div>`)}
      ${card('c8', `${m.universe} and its 200-day average`, '<div id="a"></div>')}${card('c4', 'Sector returns, past month', '<div id="b"></div>', 'Equal-weight average of each sector’s stocks.')}
      ${card('c8', 'Stocks', '<div id="c"></div>')}${card('c4', 'Unusual today', '<div id="d"></div>', 'Moves beyond 3 standard deviations, or volume above 2.5 times normal.')}</div>`;
    line($('#a'), { x: m.chart.dates, series: [{ name: m.universe, values: m.chart.index, color: S[0] }, { name: '200-day average', values: m.chart.sma200, color: S[1] }], fmt: v => num(v, 0), height: 300 });
    bars($('#b'), m.sectors.sort((a, b) => b.month - a.month).map(s => ({ label: s.sector.length > 22 ? s.sector.slice(0, 21) + '…' : s.sector, value: s.month, note: `${s.sector}: day ${spct(s.day)}, week ${spct(s.week)}, year ${spct(s.year)}` })), spct);
    table($('#c'), [['Stock', r => esc(r.symbol), r => r.symbol], ['Sector', r => esc(r.sector), r => r.sector, 'l'], ['Close', r => num(r.close), r => r.close], ['Day', r => col(r.ret, v => spct(v, 2)), r => r.ret], ['Move, σ', r => num(r.z, 1), r => r.z], ['Volume ratio', r => num(r.volume_ratio, 1), r => r.volume_ratio], ['Month', r => col(r.month), r => r.month], ['Year', r => col(r.year), r => r.year]], m.stocks, { cls: 'tall' });
    table($('#d'), [['Stock', r => esc(r.symbol)], ['Day', r => col(r.ret, v => spct(v, 2))], ['Move, σ', r => num(r.z, 1)], ['Volume', r => num(r.volume_ratio, 1) + 'x']], m.anomalies, { empty: 'No unusual moves on this bar.' });
  },

  async opportunities() {
    const s = await api('scanner'), good = s.opportunities.filter(o => o.score > 25).length;
    main.innerHTML = `<h1>${s.opportunities.length} active setups, ${good} with a positive measured edge</h1><p class="sub">Close of ${s.date}. The score ranks what deserves research. It is not a probability of profit.${s.setups.some(x => x.t >= s.min_t) ? '' : ' No setup’s edge is large enough to rule out luck.'}</p>
      <div class="grid">${card('', 'What each setup has been worth', '<div id="e"></div>', `Average result of the trade the paper desk would make: buy at the next open, sell at the stop or after 20 sessions, against cash. A setup must also beat the average stock. The t-statistic is the weaker of the two tests, and trading needs ${s.min_t} because four setups are re-tested every day.`)}
      ${card('c7', 'Active setups', '<div id="o"></div>', 'Select one to convene the committee.')}<section class="card c5" id="com" aria-live="polite"><h2>Committee</h2><p class="note">Select a setup to see each agent’s case, the objections and the decision.</p></section>
      ${card('', 'Approach with care', '<div id="v"></div>')}</div>`;
    table($('#e'), [['Setup', r => cap(r.name)], ['Rule', r => esc(cap(r.rule)), null, 'l'], ['Signals', r => num(r.events, 0)], ['Over cash', r => col(r.edge, v => spct(v, 2))], ['After costs', r => col(r.net_edge, v => spct(v, 2))], ['Over average stock, after costs', r => col(r.vs_universe, v => spct(v, 2))], ['t-statistic', r => num(r.t)], ['Days in profit', r => pct(r.hit_rate, 0)]], s.setups);
    table($('#o'), [['Stock', r => esc(r.symbol), r => r.symbol], ['Setup', r => cap(r.setup), r => r.setup, 'l'], ['Score', r => num(r.score, 0), r => r.score], ['Evidence / 50', r => num(r.parts.evidence, 0), r => r.parts.evidence], ['Strength / 30', r => num(r.parts.strength, 0), r => r.parts.strength], ['Liquidity / 20', r => num(r.parts.liquidity, 0), r => r.parts.liquidity], ['To stop', r => pct(r.downside), r => r.downside], ['Cost', r => pct(r.cost, 2), r => r.cost]], s.opportunities, {
      cls: 'tall', empty: 'No setup is active on this bar.', pick: async o => { const c = $('#com'); try { c.innerHTML = committee(await api(`committee/${o.setup}/${encodeURIComponent(o.symbol)}`)); } catch (e) { c.innerHTML = `<p>${esc(e.message)}</p>`; } } });
    table($('#v'), [['Stock', r => esc(r.symbol)], ['Why', r => esc(r.reasons.join('; ')), null, 'l wrap']], s.avoid);
  },

  async strategies() {
    const r = await api('research'), ok = r.strategies.filter(s => s.accepted).length;
    main.innerHTML = `<h1>${ok ? `${ok} of ${r.strategies.length} strategies pass validation` : `None of the ${r.strategies.length} strategies pass validation`}</h1>
      <p class="sub">${esc(r.universe)}, out of sample from ${r.period.oos_from} to ${r.period.last}, after costs. Parameters are chosen on the previous three years, then traded for the next six months. To pass, a strategy needs an active-return t-statistic of at least ${r.gates.t_stat}, a deflated Sharpe probability of at least ${r.gates.dsr}, an overfitting probability of at most ${r.gates.pbo}, and a positive active return at twice the assumed costs.</p>
      ${r.stale ? '<p><span class="tag bad">Out of date</span> Market data has changed since this ran. Run <code>python -m quantx research</code>.</p>' : ''}
      <div class="grid">${card('', '', '<div id="t"></div>', 'Unproven means the data cannot tell the strategy from its benchmark. Loses to benchmark means the whole 95% interval is below zero. Alpha is the return left after removing market exposure. Select a strategy for its evidence.')}</div><div id="s"></div><div class="grid">${card('', 'Read these results with care', `<ul>${r.caveats.map(c => `<li>${esc(c)}</li>`).join('')}</ul>`)}</div>`;
    const bm = Object.entries(r.benchmarks).map(([name, o]) => ({ name, oos: o, bench: true }));
    table($('#t'), [['Strategy', x => cap(x.name)], ['Verdict', x => x.bench ? '<span class="note">Benchmark</span>' : x.accepted ? '<span class="tag good">✓ Passed</span>' : `<span class="tag bad">✕ ${x.verdict === 'negative' ? 'Loses to benchmark' : 'Unproven'}</span>`, null, 'l'], ['CAGR', x => pct(x.oos.cagr)], ['Sharpe', x => num(x.oos.sharpe)], ['Max drawdown', x => pct(x.oos.max_drawdown)], ['Yearly turnover', x => x.bench ? '–' : num(x.oos.annual_turnover, 1) + 'x'], ['Yearly cost', x => x.bench ? '–' : pct(x.oos.annual_cost_drag)], ['Active return', x => x.bench ? '–' : col(x.validation.active_return)], ['Active t', x => x.bench ? '–' : num(x.validation.t_stat)], ['Beta', x => x.bench ? '–' : num(x.validation.beta)], ['Alpha', x => x.bench ? '–' : col(x.validation.alpha)], ['Deflated Sharpe', x => x.bench ? '–' : num(x.validation.dsr)], ['Overfit prob.', x => x.bench ? '–' : num(x.validation.pbo)]],
      [...r.strategies, ...bm], { pick: x => x.bench || detail(x) });
    const params = p => Object.entries(p).map(([k, v]) => `${words(k)} ${v}`).join(', ');
    const detail = s => {
      const v = s.validation, o = s.oos;
      $('#s').innerHTML = `<div class="grid">${card('c8', `${cap(s.name)} against ${esc(s.benchmark)}`, '<div id="c1"></div>', 'Growth of 1, out of sample, after costs.')}
        ${card('c4', 'Why it was ' + (s.accepted ? 'accepted' : 'rejected'), `<ul>${(s.failures.length ? s.failures : ['It cleared every gate.']).map(f => `<li>${esc(f[0].toUpperCase() + f.slice(1))}</li>`).join('')}</ul><h2 style="margin-top:16px">Hypothesis</h2><p>${esc(s.hypothesis)}</p><h2>Rule</h2><p>${esc(s.math)}</p><p class="note">${esc(s.assumptions)} Costs: ${esc(s.costs)}.</p>`)}
        ${card('c8', 'Drawdown', '<div id="c2"></div>')}
        ${card('c4', 'Uncertainty', `<div class="tiles">${tile('Sharpe, 95% interval', `${num(v.sharpe_ci[0])} to ${num(v.sharpe_ci[1])}`)}${tile('Active return, 95% interval', `${spct(v.active_ci[0])} to ${spct(v.active_ci[1])}`)}${tile('Alpha t-statistic', num(v.alpha_t), 'after removing market exposure')}${tile('Sharpe expected from luck', num(v.luck_threshold_annual), `best of ${v.trials} skill-less trials`)}${tile('95% VaR, one day', pct(o.var95, 2), `breached ${s.var_test.breaches} times, ${num(s.var_test.expected, 0)} expected`)}${tile('Expected shortfall', pct(o.es95, 2))}</div>`)}
        ${card('c4', 'Sharpe at multiples of assumed costs', '<div id="c3"></div>')}${card('c4', 'Return by year', '<div id="c4"></div>')}
        ${card('c4', 'Parameters chosen in each window', '<div id="c5"></div>')}
        ${card('', 'Every configuration tried', '<div id="c6"></div>', 'Full-sample figures, shown so the search is visible. The best row here is not evidence.')}</div>`;
      line($('#c1'), { x: s.curve.dates, series: [{ name: cap(s.name), values: s.curve.strategy, color: S[0] }, { name: cap(s.benchmark), values: s.curve.benchmark, color: S[1] }], fmt: x => num(x) });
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
    main.innerHTML = `<h1>${inr(p.equity)} paper account</h1><p class="sub">Simulated fills on real daily bars. The desk clock is at ${p.date}; the latest bar is ${p.latest_bar}. Each step executes last night’s orders at the open, checks stops, applies loss limits, then convenes the committee for tomorrow.</p>
      ${p.calendar_problem ? `<p><span class="tag bad">✕ Wrong calendar</span> ${esc(p.calendar_problem)}</p>` : ''}
      ${p.killed ? '<p><span class="tag bad">✕ Kill switch on</span> The book is being sold and no entries are allowed. Restart the account to trade again.</p>' : p.halt ? `<p><span class="tag bad">Entries paused</span> ${esc(p.halt)}</p>` : ''}
      <div class="row"><button class="b primary" data-n="1" ${atEnd ? 'disabled' : ''}>Advance 1 session</button><button class="b" data-n="20" ${atEnd ? 'disabled' : ''}>Advance 20</button><button class="b" id="reset">Restart 250 sessions back</button><button class="b danger" id="kill" ${p.killed ? 'disabled' : ''}>Kill switch</button><span class="note" id="msg" role="status">${p.calendar_problem ? '' : atEnd ? 'At the latest bar. Fetch new data to continue.' : ''}</span></div>
      <div class="grid">${card('', '', `<div class="tiles">${tile('Return', col(p.return), p.fills.length ? 'includes interest on idle cash' : 'interest on idle cash only; no trades made')}${tile('Cash', inr(p.cash))}${tile('Closed trades', p.trades_closed, p.win_rate == null ? '' : `${pct(p.win_rate, 0)} profitable`)}${tile('Realised profit', inr(p.realised_pnl))}${tile('Fees paid', inr(p.fees))}${tile('Sharpe', num(p.stats?.sharpe), 'over the replay')}${tile('Max drawdown', pct(p.stats?.max_drawdown))}</div>`)}
      ${card('c8', 'Account against the universe and cash', '<div id="q"></div>', 'Growth of 1. The universe holds every member equally, rebalanced monthly, after costs. Cash earns the 3-month rate.')}
      ${card('c4', 'Orders for the next open', '<div id="ord"></div>')}
      ${card('', 'Holdings', '<div id="pos"></div>')}
      ${k ? card('c4', 'Share of portfolio risk', '<div id="rc"></div>', `Annual volatility ${pct(k.vol)}. One-day 95% VaR ${pct(k.hist_var, 2)}, expected shortfall ${pct(k.hist_es, 2)}.`) + card('c4', 'Stress replays', '<div id="st"></div>', 'Today’s weights through past episodes.') + card('c4', 'Sector exposure', '<div id="se"></div>', `Limit ${pct(p.limits.max_sector, 0)} per sector.`) : ''}
      ${card('', 'Recent fills', '<div id="f"></div>')}</div>`;
    if (p.curve.dates.length > 1) line($('#q'), { x: p.curve.dates, series: [{ name: 'Paper account', values: p.curve.equity, color: S[0] }, { name: 'Equal-weight universe', values: p.curve.benchmark, color: S[1] }, { name: 'Cash', values: p.curve.cash, color: S[2] }], fmt: v => num(v, 3) });
    else $('#q').innerHTML = '<p class="note">Advance the desk to start the curve.</p>';
    table($('#ord'), [['Stock', o => esc(o.symbol)], ['Side', o => o.qty > 0 ? 'Buy' : 'Sell'], ['Shares', o => num(Math.abs(o.qty), 0)], ['Reason', o => cap(o.reason), null, 'l']], p.orders, { empty: 'No orders queued. The committee found nothing worth trading.' });
    table($('#pos'), [['Stock', x => esc(x.symbol)], ['Sector', x => esc(x.sector), null, 'l'], ['Opened', x => x.opened], ['Setup', x => cap(x.reason), null, 'l'], ['Shares', x => num(x.qty, 0)], ['Entry', x => num(x.entry)], ['Mark', x => num(x.mark)], ['Stop', x => num(x.stop)], ['Weight', x => pct(x.weight)], ['Profit', x => col(x.pnl, inr)]], p.positions, { empty: 'All cash.' });
    table($('#f'), [['Date', x => x.date], ['Stock', x => esc(x.symbol), null, 'l'], ['Side', x => x.side === 'BUY' ? 'Buy' : 'Sell', null, 'l'], ['Shares', x => num(x.qty, 0)], ['Price', x => num(x.price)], ['Fees', x => inr(x.fees)], ['Reason', x => cap(x.reason), null, 'l'], ['Profit', x => x.pnl == null ? '–' : col(x.pnl, inr)]], p.fills, { cls: 'tall', empty: 'No fills yet.' });
    if (k) {
      bars($('#rc'), Object.entries(k.contributions).sort((a, b) => b[1] - a[1]).map(([label, value]) => ({ label, value })), v => pct(v, 0));
      bars($('#st'), k.stress.map(s => ({ label: s.episode, value: s.return, note: `${s.from} to ${s.to}. ${pct(s.coverage, 0)} of the book was listed then.` })), spct);
      bars($('#se'), Object.entries(k.sectors).map(([label, value]) => ({ label, value })), v => pct(v, 0));
    }
    const act = (b, f) => b.onclick = async () => { main.querySelectorAll('button.b').forEach(x => x.disabled = true); $('#msg').textContent = 'Working…'; try { await f(); await show(); } catch (e) { $('#msg').textContent = e.message; main.querySelectorAll('button.b').forEach(x => x.disabled = false); } };
    main.querySelectorAll('[data-n]').forEach(b => act(b, () => api('paper/step', { n: +b.dataset.n })));
    const twice = (b, text, f) => { const run = () => act(b, f); b.onclick = () => { b.textContent = text; run(); setTimeout(() => { if (b.isConnected && !b.disabled) show(); }, 5000); }; };
    twice($('#reset'), 'Erase account and restart?', () => api('paper/reset', { sessions: 250 }));
    twice($('#kill'), 'Sell everything and stop?', () => api('paper/kill', {}));
  },

  async options() {
    const d = await api('options/defaults'), atm = Math.round(d.spot / 100) * 100;
    main.innerHTML = `<h1>Options pricing</h1><p class="sub">Theoretical values from the inputs below, not market quotes. Spot starts at the last NIFTY close and volatility at India VIX.</p>
      <form class="row" id="f">${[['spot', 'Spot', d.spot.toFixed(2)], ['strike', 'Strike', atm], ['days', 'Days to expiry', 30], ['vol', 'Volatility %', (d.vol * 100).toFixed(1)], ['rate', 'Interest rate %', 6], ['div', 'Dividend yield %', 1.2]].map(([n, l, v]) => `<label>${l}<input name="${n}" value="${v}" type="number" step="any" required></label>`).join('')}
        <label>Type<select name="call"><option value="1">Call</option><option value="">Put</option></select></label>
        <label>Position<select name="st"><option value="straddle">Long straddle</option><option value="condor">Iron condor</option><option value="bull">Bull call spread</option><option value="covered">Short strangle</option><option value="single">Single option</option></select></label>
        <button class="b primary">Price</button><span id="err" class="note" role="alert"></span></form><div id="out"></div>`;
    const f = $('#f');
    const run = async e => {
      e?.preventDefault();
      const g = n => +f[n].value, K = g('strike'), w = Math.max(50, Math.round(K * .02 / 50) * 50), call = !!f.call.value;
      const L = (kind, strike, qty) => ({ kind, strike, qty });
      const legs = { straddle: [L('call', K, 1), L('put', K, 1)], condor: [L('put', K - 2 * w, 1), L('put', K - w, -1), L('call', K + w, -1), L('call', K + 2 * w, 1)], bull: [L('call', K, 1), L('call', K + w, -1)], covered: [L('put', K - w, -1), L('call', K + w, -1)], single: [L(call ? 'call' : 'put', K, 1)] }[f.st.value];
      let r; try { r = await api('options', { spot: g('spot'), strike: K, days: g('days'), vol: g('vol') / 100, rate: g('rate') / 100, div: g('div') / 100, call, legs }); $('#err').textContent = ''; } catch (x) { $('#err').textContent = x.message; return; }
      const s = r.strategy, lim = v => v == null ? 'Unlimited' : num(Math.abs(v));
      $('#out').innerHTML = `<div class="grid">${card('c4', `${call ? 'Call' : 'Put'} at ${num(K, 0)}`, '<div id="m"></div>', 'Independent methods should agree.')}
        ${card('c8', 'Greeks', `<div class="tiles">${tile('Delta', num(r.greeks.delta, 3))}${tile('Gamma', num(r.greeks.gamma, 6))}${tile('Theta', num(r.greeks.theta), 'per day')}${tile('Vega', num(r.greeks.vega), 'per volatility point')}${tile('Rho', num(r.greeks.rho), 'per rate point')}</div>`)}
        ${card('c8', esc(f.st.selectedOptions[0].text) + ': profit by underlying price', '<div id="pay"></div>', 'One unit of each leg. The dashed line is spot.')}
        ${card('c4', 'Position', `<div class="tiles">${tile(s.premium >= 0 ? 'Premium paid' : 'Premium received', num(Math.abs(s.premium)))}${tile('Largest profit', lim(s.max_profit))}${tile('Largest loss', lim(s.max_loss))}${tile('Breakeven', s.breakevens.map(b => num(b, 0)).join(', ') || '–')}${tile('Delta', num(s.greeks.delta, 3))}${tile('Theta per day', num(s.greeks.theta))}</div><p class="note" style="margin-top:12px">Risk-neutral probability of profit ${pct(s.risk_neutral_prob_profit, 0)}. That comes from the pricing model, not a forecast.</p>`)}
        ${card('', 'Volatility smile under the Heston model', '<div id="sm"></div>', 'Implied volatility by strike distance in standard deviations. Illustrative parameters (reversion 3, volatility of volatility 0.5, correlation −0.6), not calibrated to market prices.')}</div>`;
      table($('#m'), [['Method', x => x[0]], ['Price', x => num(x[1])]], [['Black-Scholes', r.black_scholes], ['Binomial tree, European', r.tree], ['Binomial tree, American', r.american], [`Monte Carlo (±${num(r.mc_error)})`, r.monte_carlo]]);
      line($('#pay'), { x: s.grid, series: [{ name: 'At expiry', values: s.expiry_pnl, color: S[0] }, { name: 'Today', values: s.today_pnl, color: S[1] }], fmt: v => num(v, 0), xfmt: v => num(v, 0), zero: true, mark: g('spot') });
      line($('#sm'), { x: r.smile[0].x, series: r.smile.map((q, i) => ({ name: q.days + ' days', values: q.iv, color: S[i] })), fmt: v => pct(v), xfmt: v => v.toFixed(1) + 'σ' });
    };
    f.onsubmit = run; await run();
  },

  async exchange() {
    let seed = 1;
    main.innerHTML = `<h1>Matching engine</h1><p class="sub">Simulated orders running through the C++ order book. Nothing on this page is NSE data. Arrivals follow the zero-intelligence model of Cont, Stoikov and Talreja.</p>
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

  async audit() {
    const [a, s] = await Promise.all([api('audit?limit=150'), api('status')]);
    main.innerHTML = `<h1>${a.chain.intact ? 'Audit chain intact' : 'Audit chain broken at entry ' + a.chain.broken_at}</h1><p class="sub">${num(a.chain.entries, 0)} ${a.chain.entries === 1 ? 'entry' : 'entries'}. Each is hashed together with the one before it, so an edit, deletion or reorder within the log is detectable. ${a.chain.head ? `Head <code>${a.chain.head.slice(0, 16)}</code>.` : ''}</p>
      <form class="row" id="f"><label>Type<select name="kind"><option value="">All</option>${['DECISION', 'FILL', 'REJECT', 'KILL', 'RESET'].map(k => `<option value="${k}">${cap(k.toLowerCase())}</option>`).join('')}</select></label><label>Stock<input name="symbol" placeholder="RELIANCE"></label><button class="b">Filter</button></form>
      <div class="grid">${card('c7', 'Log', '<div id="l"></div>')}<section class="card c5" id="one"><h2>Entry</h2><p class="note">Select an entry to read the full record.</p></section>
      ${card('c5', 'Data', `<div class="tiles">${tile('Latest bar', s.latest_bar)}${tile('Index members', s.members, `${s.symbols} including past members`)}${tile('Sessions', num(s.sessions, 0))}</div><p class="note" style="margin-top:12px">${esc(s.source)}. Fetched ${esc(s.fetched_at)}. ${num(s.corrections, 0)} vendor bars or adjustments were corrected against NSE’s official closes. Fingerprint <code>${s.fingerprint}</code>.${s.failed.length ? ` Failed: ${esc(s.failed.join(', '))}.` : ''}</p>`)}${card('c7', 'Data checks', '<div id="q"></div>', 'Moves over 20% and gaps, listed for review.')}</div>`;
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

const NAV = { market: 'Market', opportunities: 'Opportunities', strategies: 'Strategy lab', paper: 'Paper desk', options: 'Options', exchange: 'Exchange', audit: 'Audit and data' };
$('#nav').innerHTML = Object.entries(NAV).map(([k, v]) => `<a href="#${k}">${v}</a>`).join('');
async function show() {
  const k = views[location.hash.slice(1)] ? location.hash.slice(1) : 'market';
  document.querySelectorAll('nav a').forEach(a => a.hash === '#' + k ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
  document.title = `${NAV[k]} · QuantX`;
  try { await views[k](); } catch (e) { if (location.hash.slice(1) === k || k === 'market') main.innerHTML = `<section class="card error"><h1>This page could not load</h1><p>${esc(e.message)}</p></section>`; }
}
$('#uni').value = uni;
$('#uni').onchange = e => { uni = e.target.value; localStorage.setItem('universe', uni); main.innerHTML = '<p class="sub">Loading…</p>'; show(); };
addEventListener('hashchange', () => { main.innerHTML = '<p class="sub">Loading…</p>'; scrollTo(0, 0); show(); });
show();
api('status').then(s => { $('#status').textContent = `Paper only, live trading disabled. Data to ${s.latest_bar}.`; }).catch(() => {});
