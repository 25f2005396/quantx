// The strategy simulator: set up a run, follow it, read its result, and look at any order in it.
import { $, $$, api, esc, icon, state, pct, spct, num, inr, col, cap, day, brief, tile, tiles, card, grid, behind, toast, table, stockLink, drawer } from './core.js';
import { line, bars } from './charts.js';

const A = 'var(--s1)', B = 'var(--s2)', C = 'var(--s3)';
const say = (t, cls = '') => `<div class="callout ${cls}">${icon(cls ? 'Avoid' : 'info')}<span>${t}</span></div>`;
const list = xs => `<ul>${xs.map(x => `<li>${esc(x)}</li>`).join('')}</ul>`;
const opts = (xs, on) => xs.map(([v, t]) => `<option value="${esc(v)}"${String(v) === String(on) ? ' selected' : ''}>${esc(t)}</option>`).join('');
const pick = (name, label, xs, on) => `<label class="field">${label}<select name="${name}">${opts(xs, on)}</select></label>`;
const number = (name, label, v, min, max, step = 'any') => `<label class="field">${label}<input type="number" name="${name}" value="${v}" min="${min}" max="${max}" step="${step}" required></label>`;
const points = v => v == null ? '–' : `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v * 100).toFixed(2)} pts`;
const at = t => t ? `${day(t)}, ${t.slice(11, 16)}` : '–';
const VERDICT = { supported: 'Supported by the evidence', unproven: 'Not proven', harmful: 'Did worse than the market' };
const STATE = { done: 'Finished', failed: 'Failed', stopped: 'Stopped by you', interrupted: 'Cut off', running: 'Running' };
const verdict = v => v ? `<b>${VERDICT[v.verdict] ?? esc(cap(v.verdict))}</b> in the independent tests, ${day(v.period[0])} to ${day(v.period[1])}. ${v.verdict === 'supported' ? '' : 'A good-looking simulation does not change that.'}` : 'This strategy has not been through the independent tests.';
let draft = null, timer;

function form(o) {
  const q = { strategy: 'momentum', setting: 'walk', shares: [], sector: '', first: '', last: '', capital: 1e7, rules: 'realistic', book: '', charges: 'dated', fee_times: 1, slippage_times: 1, participation: .05, delay: 1, keep: 0, limits: false, ...draft };
  const who = q.shares.length ? 'shares' : q.sector ? 'sector' : 'all';
  return `<form id="sim">
    <div class="row">${pick('strategy', 'Strategy', o.strategies.map(s => [s.name, cap(s.name)]), q.strategy)}<label class="field">Settings<select name="setting"></select></label>
      ${pick('who', 'Shares', [['all', `All of the ${o.universe}`], ['sector', 'One sector'], ['shares', 'Shares you name']], who)}
      <label class="field" id="fsector">Sector<select name="sector">${opts(o.sectors.map(s => [s, s]), q.sector)}</select></label>
      <label class="field" id="fshares">Symbols, separated by commas<input name="shares" value="${esc(q.shares.join(', '))}" placeholder="RELIANCE, TCS, INFY" autocomplete="off"></label></div>
    <div class="row"><label class="field">From<input type="date" name="first" value="${esc(q.first)}" max="${o.last}"></label><label class="field">To<input type="date" name="last" value="${esc(q.last)}" max="${o.last}"></label>
      ${number('capital', 'Pretend money, ₹ lakh', q.capital / 1e5, .1, 1e5)}${pick('rules', 'Trading rules', [['realistic', 'Realistic'], ['standard', 'Same as the standard backtester']], q.rules)}
      <label class="field" id="fbook">Pairs traded in<select name="book">${opts([['futures', 'Real futures contracts'], ['shares', 'Share prices (what-if)']], q.book || 'futures')}</select></label></div>
    <p class="note" id="about"></p>
    <details class="behind"><summary>${icon('chevron')}Costs, order handling and risk limits</summary>
      <div class="row">${pick('charges', 'Taxes and fees', [['dated', 'As they were on each date'], ['today', 'Today’s, on every date']], q.charges)}${number('fee_times', 'Fees, multiplied by', q.fee_times, 0, 5)}${number('slippage_times', 'Slippage, multiplied by', q.slippage_times, 0, 5)}
        ${number('participation', 'Largest part of a day’s trading, %', +(q.participation * 100).toFixed(2), .1, 25)}${number('delay', 'Sessions before an order trades', q.delay, 1, 5, 1)}${number('keep', 'Sessions an order may wait', q.keep, 0, 20, 1)}
        ${pick('limits', 'Risk limits', [['', 'Off'], ['1', 'As in the practice account']], q.limits ? '1' : '')}</div>
      <p class="note">Slippage is the gap between the quoted price and the price you get. For waiting sessions, 0 means the usual number: 5 for shares and 3 for futures.</p></details>
    <div class="row"><button class="btn primary" id="go">Run the simulation</button><button class="btn" type="button" id="halt" hidden>Stop it</button><span class="note" id="told" role="status"></span></div><p id="bad" class="down" role="alert"></p></form>`;
}

function setup(o, alive) {
  const f = $('#sim'), el = f.elements, now = () => o.strategies.find(s => s.name === el.strategy.value);
  const fit = first => {
    const s = now(), was = first ? draft?.setting ?? 'walk' : el.setting.value;
    el.setting.innerHTML = opts([...(s.walk_from ? [['walk', 'Chosen as it went (recommended)']] : []), ...s.settings.map((t, i) => [i, `Fixed: ${t}`])], was);
    if (el.setting.selectedIndex < 0) el.setting.selectedIndex = 0;
    $('#fsector').hidden = el.who.value !== 'sector'; $('#fshares').hidden = el.who.value !== 'shares';
    $('#fbook').hidden = !s.pairs; if (s.pairs && el.rules.value === 'standard') el.book.value = 'shares';
    const walk = el.setting.value === 'walk';
    $('#about').innerHTML = `${esc(s.hypothesis)} ${verdict(s.verdict)} ${walk ? `Its settings are the ones chosen every six months from earlier data only, so it can start on ${day(s.walk_from)}.` : `${s.walk_from ? 'You are choosing the setting with today’s knowledge, which flatters the past.' : esc(s.why_not)} It can start on ${day(o.fixed_from)}.`} Leave the dates empty for the whole period.`;
  };
  fit(true); f.onchange = () => fit(false);
  f.onsubmit = async e => {
    e.preventDefault(); $('#bad').textContent = '';
    const v = n => el[n].value, s = now(), who = v('who');
    const q = { strategy: v('strategy'), setting: v('setting'), shares: who === 'shares' ? v('shares').split(/[\s,]+/).filter(Boolean) : [], sector: who === 'sector' ? v('sector') : '', first: v('first') || null, last: v('last') || null, capital: +v('capital') * 1e5, rules: v('rules'), book: s.pairs ? v('book') : '', charges: v('charges'),
      fee_times: +v('fee_times'), slippage_times: +v('slippage_times'), participation: +v('participation') / 100, delay: +v('delay'), keep: +v('keep'), limits: !!v('limits') };
    if (who === 'shares' && !q.shares.length) { $('#bad').textContent = 'Name at least one share.'; return; }
    $('#go').disabled = true;
    try {
      const r = await api('simulator', q); draft = { ...q, first: q.first ?? '', last: q.last ?? '' };
      if (r.again) { toast('This exact simulation was done before. Here is its result.'); location.hash = `simulator/${r.run}`; } else watch(alive, r.run);
    } catch (x) { if (alive()) { $('#bad').textContent = x.message; $('#go').disabled = false; } }
  };
  $('#halt').onclick = async () => { $('#halt').disabled = true; try { await api('simulator/stop', {}); } catch (x) { toast(x.message, true); } };
  if (o.job.running) watch(alive, o.job.run);
}

async function watch(alive, run) {
  clearTimeout(timer); if (!alive() || !$('#told')) return;
  $('#go').disabled = true; $('#halt').hidden = false;
  let j; try { j = await api('simulator/job'); } catch (e) { j = { running: true, step: e.message }; }
  if (!alive() || !$('#told')) return;
  if (j.running) { $('#told').textContent = `${j.step}${j.of ? ` (${j.at} of ${j.of})` : ''}. You can leave this page and come back.`; timer = setTimeout(() => watch(alive, run), 700); return; }
  if (!j.error && !j.stopped) { location.hash = `simulator/${run}`; return; }
  document.dispatchEvent(new Event('quantx:refresh')); toast(j.stopped ? 'The simulation was stopped.' : j.error, !j.stopped);
}

function history(o) {
  table('#runs', [['Run', x => `<a href="#simulator/${x.run}">${x.run}</a>`, x => x.run], ['Asked', x => brief(x.time), x => x.time, 'l'], ['Strategy', x => `${esc(cap(x.request.strategy))}<span class="n">${esc(x.list)}</span>`, x => x.request.strategy, 'l'], ['Choices', x => esc(x.choices), null, 'l wrap'],
    ['Return a year', x => pct(x.cagr), x => x.cagr], ['Standard backtester', x => pct(x.standard), x => x.standard], ['All shares equally', x => pct(x.market), x => x.market], ['State', x => esc(STATE[x.state]), x => x.state, 'l']], o.runs, { none: 'Nothing has been simulated yet.', pick: x => { location.hash = `simulator/${x.run}`; } });
}

async function start() {
  const o = await api('simulator');
  return { stamps: `<span class="stamp">Simulated, never sent to a broker</span><span class="stamp">Real prices to ${day(o.last)}</span>`,
    html: grid(card('', 'Set up a simulation', form(o))) + grid(card('', `Every simulation so far${o.tried ? ` (${o.tried} different)` : ''}`, '<div id="runs"></div>', 'Runs that failed or were stopped stay on the list, and nothing can be removed. The more settings you try, the more likely it is that one looks good by luck.'))
      + (o.intact ? '' : say('The record of simulations was altered outside QuantX. Do not rely on it.', 'badbox'))
      + grid(behind(card('', '', `<p>The simulator goes through the past one session at a time. At each close the strategy sees only what was known then. Its orders are checked, sent, and traded at a later session’s prices, with fees, slippage and limits on size.</p><p style="margin-top:10px">The same strategy also goes through the standard backtester behind <a href="#strategies">Strategy research</a>, and the two results are explained side by side.</p><p style="margin-top:10px">Sessions after ${day(o.locked)} are not simulated. They are being kept unseen for the final test of these strategies.</p>`), 'How the simulator works')),
    after(alive) { setup(o, alive); history(o); } };
}

// --- one result

const TEXT = {
  RISK_CHECK: d => d.passed ? `Checked${d.reason ? `: ${d.reason}` : ' and allowed'}` : `Refused: ${d.reason}`, ORDER_CREATED: d => `Order written to ${d.qty > 0 ? 'buy' : 'sell'} ${num(Math.abs(d.qty), 0)}${d.limit ? ` at ${num(d.limit)} or better` : ''}${d.stop ? ` once the price reaches ${num(d.stop)}` : ''}`,
  ORDER_SUBMITTED: () => 'Sent to the simulated exchange', ORDER_ACCEPTED: () => 'Accepted', ORDER_TRIGGERED: d => `The price reached ${num(d.stop)}`, GUARD_SET: d => `Protective ${d.side} set at ${num(d.price)}`,
  FILL: d => `${d.qty > 0 ? 'Bought' : 'Sold'} ${num(Math.abs(d.qty), 0)} at ₹${num(d.price)}. The market price was ₹${num(d.reference)}. Fees ₹${num(d.fee)}`, ORDER_CHANGED: d => `Changed to ${num(Math.abs(d.left), 0)} left: ${d.reason}`,
  ORDER_CANCELLED: d => `Cancelled with ${num(Math.abs(d.left), 0)} left: ${d.reason}`, ORDER_REJECTED: d => `Rejected: ${d.reason}`, ORDER_EXPIRED: d => `Ran out of time with ${num(Math.abs(d.left), 0)} left: ${d.reason}` };
const BY = { strategy: 'The strategy', guard: 'A stop or target', risk: 'The risk rules' };
function show(o) {
  const slip = o.price && o.quoted ? Math.abs(o.price / o.quoted - 1) : null;
  drawer(`<h2>Order ${o.id}: ${o.qty > 0 ? 'buy' : 'sell'} ${esc(o.symbol)}</h2><p class="n">Simulated. No such order was ever sent to an exchange.</p>
    <div style="margin-top:18px">${tiles(tile('Asked for', num(Math.abs(o.qty), 0)), tile('Traded', num(Math.abs(o.filled), 0)), tile('Average price', o.price ? `₹${num(o.price)}` : '–'), tile('Market price', o.quoted ? `₹${num(o.quoted)}` : '–'), tile('Slippage', slip == null ? '–' : pct(slip, 3)), tile('Fees', inr(o.fees)))}</div>
    <dl class="facts" style="margin-top:18px"><dt>Asked by</dt><dd>${BY[o.by] ?? esc(o.by)}${o.reason && o.reason !== 'futures book' ? `, ${esc(o.reason)}` : ''}</dd><dt>Ended as</dt><dd>${esc(cap(o.status))}${o.note ? `: ${esc(o.note)}` : ''}</dd>${o.profit ? `<dt>Profit it closed</dt><dd>${col(o.profit, inr)} before fees</dd>` : ''}</dl>
    <h3>Step by step</h3><ol class="steps">${o.steps.map(([t, k, d]) => `<li><time>${at(t)}</time><span>${esc((TEXT[k] ?? (() => cap(k.toLowerCase())))(d))}</span></li>`).join('')}</ol>`);
}

function pages(host, run, what, cols, choices, extra = {}) {
  host.innerHTML = `<div class="answer"><div class="chips" role="group" aria-label="Show"></div><label class="field">Share<input type="search" placeholder="All shares" autocomplete="off"></label></div><div class="rows"></div><div class="row pager"><button class="btn small" data-by="-1">Earlier</button><span class="note"></span><button class="btn small" data-by="1">Later</button></div>`;
  let page = 0, kind = extra.kind ?? '', share = '', turn = 0;
  const draw = async () => {
    const me = ++turn; let r;
    try { r = await api(`simulator/runs/${run}/${what}?page=${page}&state=${kind}&share=${encodeURIComponent(share)}${extra.worst ? '&worst=true' : ''}`); } catch (e) { if (me === turn) $('.rows', host).innerHTML = `<p class="note">${esc(e.message)}</p>`; return; }
    if (me !== turn || !host.isConnected) return;
    const all = Object.values(r.counts).reduce((a, b) => a + b, 0);
    $('.chips', host).innerHTML = [['', 'All', all], ...choices.map(([k, t]) => [k, t, r.counts[k] ?? 0])].map(([k, t, n]) => `<button class="chip" aria-pressed="${k === kind}" data-k="${k}">${t} ${num(n, 0)}</button>`).join('');
    $$('.chip', host).forEach(b => b.onclick = () => { kind = b.dataset.k; page = 0; draw(); });
    table($('.rows', host), cols, r.rows, { filter: false, none: 'None in this run.', ...extra.opts });
    const last = Math.max(0, Math.ceil(r.total / r.size) - 1);
    $('.pager', host).hidden = !last; $('.pager .note', host).textContent = `${num(page * r.size + 1, 0)} to ${num(Math.min(r.total, (page + 1) * r.size), 0)} of ${num(r.total, 0)}`;
    $$('.pager button', host).forEach(b => { const to = page + +b.dataset.by; b.disabled = to < 0 || to > last; b.onclick = () => { page = to; draw(); }; });
  };
  let wait; $('input', host).oninput = e => { clearTimeout(wait); wait = setTimeout(() => { share = e.target.value.trim(); page = 0; draw(); }, 300); };
  draw();
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
async function result(id) {
  if (!/^\d+$/.test(id)) throw Error('There is no simulation with that number.');
  const x = await api(`simulator/runs/${id}`), q = x.request, r = x.result, name = `${cap(q.strategy)}, ${x.universe}`, again = `<button class="btn" id="again2">Change and run again</button>`;
  const back = () => { $('#again2').onclick = () => { draft = { ...q }; if (state.uni !== q.universe) { state.uni = q.universe; } location.hash = 'simulator'; }; };
  if (!r) return { title: name, lists: false, lead: `Simulation ${x.run} has no result.`, stamps: `<span class="stamp">${esc(STATE[x.state] ?? x.state)}</span>`, html: grid(card('', x.state === 'failed' ? 'Why it failed' : STATE[x.state] ?? 'No result', `<p>${esc(x.error ?? 'QuantX was closed or is still working on it.')}</p><p class="note">${esc(x.choices)}</p><div class="row">${again}</div>`)), after: back };
  const m = r.metrics, s = r.standard, k = r.costs, c = r.sources, n0 = v => num(v, 0), beat = m.cagr - r.market.cagr;
  const better = v => v == null ? '–' : num(v);
  return { title: name, lists: false, lead: `Simulated from ${day(r.period.first)} to ${day(r.period.last)}, ${n0(r.period.sessions)} sessions. ${esc(x.choices)}.`,
    stamps: `<span class="stamp">Simulated, not real trades</span><span class="stamp">Run ${x.run}, ${brief(x.time)}</span>`, side: again,
    html: say(`${verdict(x.verdict)} ${x.tried > 1 ? `${x.tried} different simulations of this strategy have been run on this list, and the best of many looks good by luck alone.` : ''}`)
      + r.notes.map(t => say(esc(t), 'warnbox')).join('')
      + grid(card('', 'Result after all costs', tiles(tile('Return a year', pct(m.cagr), `all shares equally ${pct(r.market.cagr)}`), tile('Total return', pct(m.total), `${inr(q.capital)} became ${inr(m.end)}`), tile('Worst fall', pct(m.max_drawdown), `all shares equally ${pct(r.market.max_drawdown)}`), tile('Sharpe', better(m.sharpe), `all shares equally ${num(r.market.sharpe)}`), tile('Against all shares equally', col(beat), 'a year'))),
        card('', 'What ₹1 became', '<div id="g1"></div>', '“All shares equally” buys every share that the strategy could choose from, on the first day, and evens them out monthly. It also pays costs.'),
        card('', 'Against the standard backtester', '<div id="t1"></div>', 'The same strategy and the same decisions, replayed by both engines.'),
        card('', 'Why the two differ', list(r.why) + '<div id="t2" style="margin-top:14px"></div>'),
        card('c6', 'Where the return came from', `<div id="g2"></div><p class="note" style="margin-top:12px">Simple yearly averages that add up to ${pct(c.total)}. ${c.alpha_t == null ? '' : `After allowing for the market, ${spct(c.alpha)} a year is left, with a t-statistic of ${num(c.alpha_t)}. ${Math.abs(c.alpha_t) < 2 ? 'Luck explains that easily.' : c.alpha_t > 0 ? 'Judged alone that stands out, but not after many tries.' : 'It did worse than its market exposure explains.'}`}</p>`),
        card('c6', 'Did costs matter?', `<p>${k.taken > .00005 ? `Costs took ${pct(k.taken, 1)} a year: ${pct(k.free)} without them, ${pct(k.paid)} with them.` : 'Costs made almost no difference.'} ${k.material ? 'That is a material part of the result.' : 'That is not enough to change the picture.'}${k.flipped ? ' Without costs it would have beaten buying all shares equally. With them it did not.' : ''}</p><div style="margin-top:16px">${tiles(tile('Fees and taxes', inr(m.fees)), tile('Slippage', inr(m.slippage), `${pct(m.slippage_rate, 3)} of each trade`), tile('Yearly turnover', `${num(m.turnover, 1)}×`, 'bought and sold, against the account'))}</div>`),
        card('', 'Trades', tiles(tile('Finished trades', n0(m.trades), `${n0(r.open)} still open at the end`), tile('Made money', pct(m.win_rate, 0)), tile('Profit factor', better(m.profit_factor), 'gains for each ₹1 lost'), tile('Average gain', inr(m.average_win), spct(m.average_win_return)), tile('Average loss', inr(m.average_loss), spct(m.average_loss_return)))),
        card('c6', 'Risk and use of money', tiles(tile('Sortino', better(m.sortino)), tile('Calmar', better(m.calmar), 'return for each point of worst fall'), tile('Expected shortfall', pct(m.es95, 2), 'average of the worst 5% of days'), tile('Average exposure', pct(m.exposure, 0), `at most ${pct(m.most_exposure, 0)}`), tile('Money tied up', pct(m.utilisation, 0), `at most ${pct(m.most_utilisation, 0)}`), tile('Time invested', pct(m.time_invested, 0)))),
        card('c6', 'In different markets', '<div id="t3"></div>', 'Average yearly return, by what was known the evening before. The conditions overlap.'),
        card('c6', 'Falls from the highest point', '<div id="g3"></div>'), card('c6', 'Value held, against the account', '<div id="g4"></div>'),
        card('', 'Return by month and year', '<div id="t4"></div>'),
        card('', 'Finished and open trades', '<div id="trades"></div>', 'Worst first. A trade runs from the first purchase until nothing is left.'),
        card('', 'Every simulated order', '<div id="orders"></div>', 'Select an order to see what happened to it, step by step.'),
        card('c6', 'Orders that did not complete', '<div id="t5"></div>'), card('c6', 'Shares that added and cost the most', '<div id="t6"></div>', 'Profit after fees, as a part of the opening account.'))
      + grid(behind(card('c6', 'By sector', '<div id="g5"></div>') + card('c6', 'What this result was made from', `<dl class="facts">${[['Settings used', x.result.settings_used.join('; ')], ['Prices', x.versions.data], ['Strategy code', x.versions.strategy], ['Engine code', x.versions.code], ['Python, NumPy, pandas', [x.versions.python, x.versions.numpy, x.versions.pandas].join(', ')], ['Events', `${n0(r.events)}, fingerprint ${r.digest.slice(0, 16)}`], ['Stored orders', x.untouched ? 'unchanged since the run' : 'changed or missing since the run'], ['Asked and finished', `${brief(x.time)}, ${brief(x.ended)}`]].map(([a, b]) => `<dt>${a}</dt><dd>${esc(b)}</dd>`).join('')}</dl><p class="note">The same choices, prices and code give the same result again, event for event.</p><details><summary>Every choice, as recorded</summary><pre>${esc(JSON.stringify(q, null, 1))}</pre></details>`), 'Sectors, versions and the full record')),
    after() {
      back(); document.title = `${name}, run ${x.run} · QuantX AI`;
      const d = r.curve, xs = { x: d.dates, xfmt: day };
      line($('#g1'), { ...xs, series: [{ name: 'Event-driven', values: d.event, color: A }, { name: 'Standard backtester', values: d.standard, color: B, dash: true }, { name: 'All shares equally', values: d.market, color: C }], fmt: v => num(v) });
      line($('#g3'), { ...xs, series: [{ name: 'Fall', values: d.drawdown, color: A }], fmt: v => pct(v, 0), zero: true, area: true, height: 200 });
      line($('#g4'), { ...xs, series: [{ name: 'Held', values: d.exposure, color: A }], fmt: v => pct(v, 0), zero: true, height: 200 });
      bars($('#g2'), [['Interest', c.cash, 'What cash paid on the whole account'], ['The market', c.market, `Moving with all shares equally: ${num(c.beta)} for each 1`], ['Choice of shares', c.choice, 'What is left before costs'], ['Costs', c.costs, 'Fees, taxes and slippage']].map(([label, value, note]) => ({ label, value, note })), v => spct(v));
      bars($('#g5'), r.sectors.map(z => ({ label: z.name, value: z.part })), v => spct(v));
      const two = [['Return a year', v => pct(v, 2), 'cagr'], ['Total return', v => pct(v), 'total'], ['Worst fall', v => pct(v), 'max_drawdown'], ['Sharpe', v => num(v), 'sharpe'], ['Purchases and sales', n0, 'fills'], ['Price got, against price quoted', v => pct(v, 3) + ' worse', 'slippage_rate'], ['Slippage', inr, 'slippage'], ['Fees and taxes', inr, 'fees'], ['Average exposure', v => pct(v, 0), 'exposure'], ['Yearly turnover', v => `${num(v, 1)}×`, 'turnover']];
      table('#t1', [['Measure', z => z[0]], ['Event-driven', z => z[1](m[z[2]] ?? r.orders[z[2]])], ['Standard backtester', z => z[1](s[z[2]])]], [...two, ...[['Orders rejected', 'rejected'], ['Orders out of time', 'expired'], ['Orders cut for lack of cash', 'short_of_cash']].map(([t, z]) => [t, v => v == null ? 'Not recorded' : n0(v), z])], { filter: false, tall: false });
      if (r.steps.length > 1) table('#t2', [['One thing at a time', z => `${esc(z.name)}<span class="n">${esc(z.why)}</span>`, null, 'wrap'], ['Return a year', z => pct(z.cagr, 2)], ['Change', z => z === r.steps[0] ? '–' : points(z.change)], ['Worst fall', z => pct(z.max_drawdown)], ['Purchases and sales', z => n0(z.fills)], ['Yearly cost', z => pct(z.cost_a_year, 2)], ['Out of time', z => n0(z.expired)]], r.steps, { filter: false, tall: false });
      table('#t3', [['Market', z => cap(z.condition)], ['This run', z => z.strategy == null ? 'Too short' : col(z.strategy)], ['All shares equally', z => z.market == null ? 'Too short' : col(z.market)], ['Sessions', z => n0(z.sessions)]], r.conditions, { filter: false });
      table('#t4', [['Year', z => z.year], ...MONTHS.map((t, i) => [t, z => z.months[i] == null ? '' : col(z.months[i])]), ['Year’s total', z => col(z.total)], ['All shares equally', z => col(z.market)]], r.years, { filter: false, tall: false });
      table('#t5', [['Orders', z => n0(z.orders)], ['Ended as', z => esc(cap(z.status)), null, 'l'], ['Why', z => esc(cap(z.reason)), null, 'l wrap'], ['Asked by', z => BY[z.by] ?? esc(z.by), null, 'l']], r.endings, { filter: false, none: 'Every order was completed.' });
      const g = r.shares, ends = g.length > 10 ? [...g.slice(0, 5), ...g.slice(-5)] : g;
      table('#t6', [['Share', z => r.other.includes(z) ? esc(cap(z.name)) : stockLink(z.name)], ['Profit', z => col(z.profit, inr)], ['Part', z => col(z.part)]], [...ends, ...r.other.filter(z => Math.abs(z.profit) >= 1)], { filter: false, none: 'Nothing was traded.' });
      pages($('#trades'), x.run, 'trades', [['Share', t => esc(t.symbol)], ['Side', t => cap(t.side), null, 'l'], ['From', t => day(t.opened), null, 'l'], ['To', t => t.closed ? day(t.closed) : 'Still open', null, 'l'], ['Most bought', t => n0(t.bought)], ['Profit', t => col(t.profit, inr)], ['Return', t => t.return == null ? '–' : col(t.return)], ['Fees', t => inr(t.fees)], ['Closed by', t => esc(cap(t.ended ?? '')), null, 'l']], [['lost', 'Lost money'], ['won', 'Made money'], ['open', 'Still open']], { worst: true });
      pages($('#orders'), x.run, 'orders', [['Order', o => o.id], ['Decided', o => day(o.decided), null, 'l'], ['Share', o => esc(o.symbol), null, 'l'], ['Side', o => o.qty > 0 ? 'Buy' : 'Sell', null, 'l'], ['Asked for', o => n0(Math.abs(o.qty))], ['Traded', o => n0(Math.abs(o.filled))], ['Price', o => o.price ? num(o.price) : '–'], ['Quoted', o => o.quoted ? num(o.quoted) : '–'], ['Fees', o => inr(o.fees)], ['Ended as', o => `${esc(cap(o.status))}${o.note ? `<span class="n">${esc(o.note)}</span>` : ''}`, null, 'l wrap']],
        [['filled', 'Completed'], ['rejected', 'Rejected'], ['cancelled', 'Cancelled'], ['expired', 'Out of time']], { opts: { pick: show } });
    } };
}
export const simulator = id => id ? result(id) : start();
