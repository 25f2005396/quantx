// Every page of the application. PAGES holds the words; views fetch data and return the content.
import { $, $$, api, names, esc, icon, state, pct, spct, num, inr, col, words, cap, day, brief, ago, daysOld, today, nseDate, tile, tiles, card, grid, behind, empty, link, stamp, toast, sure, store, table, quotes, stockLink, kind, tally, answer, board, rcard, drawer } from './core.js';
import { line, bars } from './charts.js';
import { simulator as simulated } from './simulator.js';

const S = ['var(--s1)', 'var(--s2)', 'var(--s3)', 'var(--s4)'];
const p2 = v => spct(v, 2), p3 = v => spct(v, 3);
// A rising VIX is neither good nor bad news, so it carries no colour.
const move = name => /VIX/i.test(name) ? (v, f = spct) => f(v) : col;
const score = v => v == null ? 'Too few' : num(v, 1);
const plain = n => ({ 'equal-weight universe': 'All stocks equally', 'NIFTY 200 price index': 'NIFTY 200', 'NIFTY 50 price index': 'NIFTY 50' }[n] ?? cap(n));
const ext = (url, text) => /^https?:/.test(url ?? '') ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(text)}<span class="sr"> (opens a new tab)</span></a>` : esc(text);
const warn = (t, act = '', cls = 'warnbox') => `<div class="callout ${cls}">${icon('Avoid')}<span>${t}</span>${act}</div>`;
const pair = (...x) => `<div class="pair">${x.map(([t, d]) => `<div><h3>${t}</h3><p>${d}</p></div>`).join('')}</div>`;
const select = (id, label, opts) => `<label class="field">${label}<select id="${id}">${opts.map(([v, t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join('')}</select></label>`;
const MOOD = { bull: 'rising', bear: 'falling', sideways: 'moving sideways', volatile: 'unusually jumpy', unknown: 'hard to classify' };
const made = r => `<span class="stamp">Research made ${brief(r.generated_at)}</span>`;

const report = async () => { try { return await api('report'); } catch (e) { throw Error(/No daily report/.test(e.message) ? 'There is no research yet. Open the dashboard and press Update data.' : e.message); } };
async function part(name) {
  const r = await report(), s = r.sections[name];
  if (!s) throw Error(`This research is not available today. ${r.errors[name] ?? ''}`);
  return [r, s];
}

export const PAGES = {
  dashboard: { name: 'Dashboard', title: 'Dashboard', lead: 'The market, today’s research and your practice account at a glance.', also: 'home today', next: [['daily', 'Read all research'], ['market', 'See the whole market'], ['practice', 'Open the practice account']] },
  market: { name: 'Market overview', title: 'Market overview', lead: 'Where Indian and world markets stand, and what moved.', lists: true, also: 'nifty sensex vix sectors gold dollar global index', how: 'Start with the headline and the chart. Then look at which sectors lead, and select any share for its full page.', next: [['news', 'See what companies announced'], ['patterns', 'See which shares show a pattern'], ['forecasts', 'Read the forecasts']] },
  daily: { name: 'Daily intelligence', title: 'Daily intelligence', lead: 'Every idea QuantX checked, with its verdict, evidence and main risk.', also: 'research verdict buy watch avoid recommendations', how: 'Narrow the list by type or verdict. “Inspect analysis” opens the full reasoning, costs and sources.', next: [['practice', 'Practise with pretend money'], ['predictions', 'Check how forecasts turned out']] },
  swing: { name: 'Short-term trading', title: 'Short-term trading', lead: 'Trades held for days or weeks, and whether their rules have worked.', also: 'swing momentum breakout', how: 'Each verdict covers a trading rule, not one share. A rule must have made money after costs before QuantX acts on it.', next: [['patterns', 'See the shares showing each pattern'], ['strategies', 'Compare longer strategies'], ['practice', 'Practise the rules']] },
  intraday: { name: 'Intraday trading', title: 'Intraday trading', lead: 'Trades opened and closed on the same day, tested on past prices.', also: 'day trading', how: 'Look at the result after costs. A rule can be right often and still lose, because costs are paid on every trade.', next: [['swing', 'Look at short-term trading'], ['calculator', 'Work out an option position']] },
  companies: { name: 'Long-term investing', title: 'Long-term investing', lead: 'Companies to research for a holding of several years, compared with their own sector.', also: 'stocks shares fundamentals roe pe value', how: 'Watch means the accounts look better than those of sector peers. It is a place to start reading, not a signal to buy.', next: [['funds', 'Compare mutual funds instead'], ['news', 'Read company news'], ['holdings', 'Check your own shares']] },
  derivatives: { name: 'Futures and options', title: 'Futures and options', lead: 'What option prices assume, and how common positions have done in the past.', also: 'f&o fno derivatives option chain greeks iv open interest', how: 'Read the two short explanations first if options are new to you. The verdict comes next, and the tables are for detail.', next: [['calculator', 'Try the options calculator'], ['intraday', 'Look at intraday trading']] },
  ipo: { name: 'IPOs', title: 'IPOs', lead: 'New share issues that are open or coming up, and how earlier ones turned out.', also: 'listing gmp subscription', how: 'Each issue has two verdicts: one for selling on the first day, one for holding a year. They can disagree.', next: [['companies', 'Research listed companies'], ['news', 'Read company news']] },
  funds: { name: 'Mutual funds', title: 'Mutual funds', lead: 'Funds compared with simply owning the NIFTY 50.', also: 'sip nav etf amc', how: 'Pick a category, then sort by any column. The most useful figure is how often a fund beat the index over three years.', next: [['bonds', 'Look at government bonds'], ['companies', 'Research single companies']] },
  bonds: { name: 'Bonds', title: 'Bonds', lead: 'What government bonds and treasury bills pay at their last traded price.', also: 'gsec sdl tbill treasury yield fixed income', how: 'Compare the yield with the time you must wait. Rows marked as not usable traded too little for the price to be trusted.', next: [['funds', 'Compare mutual funds'], ['risk', 'See today’s risks']] },
  holdings: { name: 'My holdings', title: 'My holdings', lead: 'Your own shares, checked for weight and concentration.', also: 'portfolio groww zerodha broker csv', next: [['analysis', 'Analyse the portfolio'], ['risk', 'Open the risk monitor']] },
  analysis: { name: 'Portfolio analysis', title: 'Portfolio analysis', lead: 'How your money is spread, and how that mix has behaved.', also: 'allocation sharpe diversification', next: [['risk', 'Open the risk monitor'], ['holdings', 'Review your holdings']] },
  risk: { name: 'Risk monitor', title: 'Risk monitor', lead: 'What could hurt, and how close the practice account is to its limits.', lists: true, also: 'var stress drawdown kill switch limits', how: 'Bars show how much of each limit is used. When a limit is reached, new buying stops, whatever a forecast says.', next: [['practice', 'Open the practice account'], ['audit', 'Read the decision log']] },
  practice: { name: 'Practice account', title: 'Practice account', lead: 'QuantX’s rules followed with pretend money and real past prices.', lists: true, also: 'paper trading simulator portfolio', how: 'Press “Run next day” to move forward one trading day. Nothing here can place a real order.', next: [['risk', 'Check the risk limits'], ['audit', 'See why each decision was made'], ['patterns', 'See what it is considering']] },
  forecasts: { name: 'Forecasts', title: 'Forecasts', lead: 'What statistical models expect, and whether they have earned any trust.', also: 'ai prediction model machine learning probability', how: 'A model counts only if it has beaten the usual rate, which is how often the market rose in the past. Until then it has no influence.', next: [['predictions', 'See how past forecasts did'], ['market', 'See the market now']] },
  news: { name: 'Company news', title: 'Company news', lead: 'What companies announced, how prices reacted, and what followed similar news.', also: 'announcements filings results dividend events rbi fed calendar', how: 'The move is measured against the average share. It came after the news, but may have had another cause.', next: [['companies', 'Research a company'], ['market', 'See the whole market']] },
  patterns: { name: 'Market patterns', title: 'Market patterns', lead: 'Shares showing a trade pattern today, ranked for research.', lists: true, also: 'scanner opportunities setups momentum breakout reversal', how: 'Select a share to read the case for and against it. The score, out of 100, orders what to research first. It is not a chance of profit.', next: [['swing', 'See whether the patterns work'], ['practice', 'Practise the rules']] },
  strategies: { name: 'Strategy research', title: 'Strategy research', lead: 'Five investing strategies tested on years they had not seen.', lists: true, also: 'backtest sharpe alpha', how: 'Compare each strategy with its benchmark, not with zero. “Not proven” means the result could be luck. Select a row for its history.', next: [['simulator', 'Replay a strategy order by order'], ['patterns', 'See today’s patterns'], ['practice', 'Open the practice account']] },
  simulator: { name: 'Strategy simulator', title: 'Strategy simulator', lead: 'Replay a strategy through real past prices, order by order, with pretend money.', lists: true, also: 'backtest event driven simulation replay orders slippage', how: 'Choose a strategy and press Run. Read what it earned against simply buying everything, then why the two engines differ. A good past result is not a forecast.', next: [['strategies', 'See how the strategies were tested'], ['practice', 'Open the practice account']] },
  predictions: { name: 'Prediction history', title: 'Prediction history', lead: 'Every forecast QuantX recorded, and what happened afterwards.', also: 'accuracy track record ledger calibration', how: 'Forecasts are written before the market opens and never edited. Each one is scored when its period ends.', next: [['forecasts', 'See the current forecasts'], ['sources', 'Check the data behind them']] },
  calculator: { name: 'Options calculator', title: 'Options calculator', lead: 'Work out what an option should be worth, and what a position could make or lose.', also: 'black scholes greeks payoff straddle condor', how: 'It starts from the last NIFTY close. Change any figure and press Calculate. Results are calculated values, not market prices.', next: [['derivatives', 'See how these positions did in the past']] },
  exchange: { name: 'Exchange simulator', title: 'Exchange simulator', lead: 'See how an exchange matches buyers with sellers, using invented orders.', also: 'order book matching engine', how: 'Nothing on this page is NSE data. Run another session to see a different market.', next: [['sources', 'See where real data comes from']] },
  sources: { name: 'Data sources', title: 'Data sources', lead: 'Where the numbers come from, how fresh they are and which problems were found.', also: 'freshness checks provider coverage delay', how: 'Prices from two exchanges are compared, and faults are listed here instead of being hidden.', next: [['audit', 'Read the decision log'], ['dashboard', 'Back to the dashboard']] },
  audit: { name: 'Audit logs', title: 'Audit logs', lead: 'Every decision the practice account made, with its reasons.', lists: true, also: 'decision log record hash', how: 'Filter by type or share, then select an entry to read the full record.', next: [['practice', 'Open the practice account'], ['risk', 'Check the risk limits']] },
  phone: { name: 'Phone access', title: 'Phone access', lead: 'Use QuantX on your phone, on the same Wi-Fi as this computer.', also: 'mobile wifi password' },
  settings: { name: 'Settings and data', title: 'Settings and data', lead: 'Choose how QuantX looks, update its data, and see what is connected and stored.', also: 'theme dark light mode preferences update connections broker breeze privacy delete', next: [['sources', 'Check the data sources'], ['phone', 'Set up phone access']] },
  stock: { title: 'Share', lead: '', under: 'companies', next: [['companies', 'Compare companies'], ['patterns', 'See all patterns'], ['news', 'Read company news']] },
};

// An issue whose bidding has ended since the research was made is marked, so an old verdict is not taken as open.
const ipoFlag = issues => a => { const i = issues.find(x => x.company === a.instrument), d = i && nseDate(i.closes); return d && d < today() ? { flag: 'Bidding has closed' } : {}; };
const headline = x => `${ext(x.link, x.title)}<span class="n">${esc(x.kind)} · ${brief(x.stamp.as_of)}</span>`;
const scored = L => L.scorecard.filter(x => x.scored);
const GAPNOTE = 'The pattern tests could not be summarised on the latest data, because some shares have no price for the last day. This is shown as missing, not as zero.';

function committee(d) {
  const meter = v => `<span class="bal"><i style="${v >= 0 ? 'left:50%' : 'right:50%'};width:${Math.abs(v) * 50}%;background:var(--${v >= 0 ? 's1' : 'neg'})"></i></span> ${v > 0 ? '+' : ''}${v.toFixed(2).replace('-', '−')}`;
  return `<span class="tag ${d.action === 'BUY' ? 'buy' : ''}">${icon(d.action === 'BUY' ? 'Buy' : 'No trade')}${d.action === 'BUY' ? `Buy ${pct(d.weight)} of the account` : 'No trade'}</span><h2>${esc(d.symbol)}</h2><p class="n">${cap(d.setup)} pattern</p>
    <h3>Why</h3><ul>${d.reasons.map(r => `<li>${esc(r)}</li>`).join('')}</ul><p class="note">Reference price ${num(d.reference_price)}, planned exit ${num(d.stop)}, held up to ${d.horizon_sessions} sessions.${d.conflict ? ` Disagreement: ${esc(d.conflict)}` : ''}</p>
    <h3>What each reviewer said</h3>${d.opinions.map(o => `<div class="opinion"><span class="stance">${o.weight ? meter(o.stance) : o.veto ? '<span class="tag bad">Veto</span>' : '<span class="tag good">Clear</span>'}</span><b>${esc(o.agent)}</b><p>${esc(o.summary)}</p>${o.objections.length ? `<ul class="note">${o.objections.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}</div>`).join('')}`;
}
const patternDetail = async o => {
  try { drawer(committee(await api(`committee/${o.setup}/${encodeURIComponent(o.symbol)}`)) + `<h3>Research score ${num(o.score, 0)} of 100</h3>${tiles(tile('Evidence', `${num(o.parts.evidence, 0)} of 50`), tile('Strength', `${num(o.parts.strength, 0)} of 30`), tile('Ease of trading', `${num(o.parts.liquidity, 0)} of 20`))}<p class="note">It ranks what to research first. It is not a chance of profit.</p><p>${link('stock/' + encodeURIComponent(o.symbol), `Open the ${esc(o.symbol)} page`)}</p>`); }
  catch (e) { drawer(`<h2>${esc(o.symbol)}</h2><p>${esc(e.message)}</p>`); }
};
const eventTime = r => [
  ...(r.sections.events?.calendar ?? []).map(x => ({ date: x.date, what: esc(x.purpose), who: stockLink(x.symbol), kind: 'Board meeting' })),
  ...(r.sections.ipo?.issues ?? []).flatMap(i => [[i.opens, 'IPO opens'], [i.closes, 'IPO closes']].map(([d, k]) => ({ date: nseDate(d), what: k, who: `<a href="#ipo">${esc(i.company)}</a>`, kind: 'IPO' })))
].filter(x => x.date && x.date >= today()).sort((a, b) => a.date < b.date ? -1 : 1);
const events = (host, rows) => table(host, [['Date', x => day(x.date), x => x.date], ['Event', x => x.what, null, 'l wrap'], ['Company', x => x.who, null, 'l wrap']], rows, { none: 'Nothing is announced after today. Update data to check again.', filter: false });

export const views = {
  async dashboard() {
    let r;
    try { r = await api('report'); } catch (e) {
      return { html: grid(`<section class="card">${empty('No research yet', esc(e.message.includes('No daily') ? 'QuantX needs to download prices and check its ideas once. This takes a few minutes.' : e.message), '<button class="btn primary" data-update>Update data</button><span class="note" data-updating role="status"></span>', 'refresh')}</section>`), after: () => document.dispatchEvent(new Event('quantx:follow')) };
    }
    const [p, co] = await Promise.all([api('paper').catch(e => ({ error: e.message })), names()]);
    const s = r.sections, all = Object.values(s).flatMap(x => x?.assessments ?? []), n = Object.fromEntries(tally(all)), o = r.outlook, F = s.forecasts, old = daysOld(r.generated_at) > 0;
    const flag = ipoFlag(s.ipo?.issues ?? []), open = a => !flag(a).flag, first = (k, want) => (s[k]?.assessments ?? []).find(a => kind(a) === want && open(a));
    const picks = [...all.filter(a => ['Buy', 'Sell'].includes(kind(a))), ...['ipo', 'companies', 'bonds', 'funds'].map(k => first(k, 'Watch')).filter(Boolean)].slice(0, 3);
    const none = ['swing', 'intraday', 'options'].map(k => first(k, 'No trade')).filter(Boolean).slice(0, 2);
    const risks = [...r.alerts.map(esc), o.volatility_percentile > .8 && `Prices are swinging more than on ${pct(o.volatility_percentile, 0)} of recent days.`, ['bear', 'volatile'].includes(o.regime) && `The market is ${MOOD[o.regime]}.`, p.halt && `The practice account paused buying: ${esc(p.halt)}`, p.killed && 'The practice account’s emergency stop is on.',
      F && !F.shares.trusted && !F.index.some(i => i.grades.some(g => g.trusted)) && 'No forecasting model has proved itself, so forecasts have no influence.', all.some(a => /nan%/i.test(a.costs)) && GAPNOTE, ...Object.keys(r.errors).map(k => `${cap(k)} research failed to update.`)].filter(Boolean);
    const upcoming = eventTime(r).slice(0, 6), live = F ? scored(F.ledger) : [], waiting = F ? F.ledger.scorecard.reduce((t, x) => t + x.waiting, 0) : 0;
    const moved = (s.events?.recent ?? []).slice(0, 5);
    return {
      lead: `${o.regime === 'unknown' ? 'There is too little history to describe the market' : `The Indian market is ${MOOD[o.regime]}`}, and ${n.Buy ? `${n.Buy} idea${n.Buy > 1 ? 's have' : ' has'} passed every test` : 'no idea has strong enough evidence to buy'}.`,
      stamps: `${made(r)}<span class="stamp">Share prices to ${day(r.latest_prices)}</span>`,
      side: `<button class="btn ${old ? 'primary' : ''}" data-update>${icon('refresh')}Update data</button>`,
      html: `<p class="note" data-updating role="status" style="margin-top:10px"></p>
      ${old ? warn(`This research was made ${ago(r.generated_at)}. Update data before relying on it.`) : ''}
      <div class="grid">${card('c7', n.Buy ? `${n.Buy} to consider buying` : old ? 'Nothing to buy in this research' : 'Nothing to buy today', `<div class="verdicts">${['Buy', 'Watch', 'Avoid', 'No trade'].map(k => `<div><span class="tag ${k.replace(' ', '').toLowerCase()}">${icon(k)}${k}</span><b>${n[k]}</b></div>`).join('')}</div><p class="callout" style="margin:20px 0 14px">${icon('info')}<span>“Watch” is worth reading about, not a signal to buy. “No trade” means nothing justified acting.</span></p>${link('daily', 'Read all research')}`, `${all.length} ideas checked across shares, options, IPOs, funds and bonds. ${n.Buy ? 'Read the evidence before you decide anything.' : 'Waiting is a valid decision when the evidence is weak.'}`)}
      ${card('c5', 'Market snapshot', '<div id="q"></div>', `${pct(o.breadth, 0)} of shares are above their 200-day average.`, link('market', 'Details'))}</div>
      <div class="hrow"><h2>Worth your attention</h2>${link('daily', 'All research')}</div>
      <div class="rcards">${picks.map(a => `<div>${rcard(a, { name: co[a.instrument] })}</div>`).join('')}</div>${none.length ? `<div class="rrows"><h3 class="quiet">Checked, with no reason to act</h3>${none.map(a => rcard(a)).join('')}</div>` : ''}
      <div class="grid">${card('c7', 'Company news and price reaction', moved.length ? '<div id="ev"></div>' : '<p class="note">No large reactions in the last five sessions.</p>', 'Largest moves after a filing, against the average share. The news may not be the cause.', link('news', 'All news'))}
      ${card('c5', 'Headlines', `<ul class="list">${(s.news?.items ?? []).slice(0, 5).map(x => `<li>${headline(x)}</li>`).join('') || '<li>No headlines were collected.</li>'}</ul>`, 'Headlines never change a verdict.')}
      ${card('c7', 'Practice account', p.error ? `<p class="note">${esc(p.error)}</p>` : tiles(tile('Value', inr(p.equity)), tile('Profit so far', col(p.return), p.fills.length ? 'after costs' : 'interest on cash; no trades'), tile('Shares held', p.positions.length)) + '<div id="eq" style="margin-top:16px"></div>', 'Pretend money. No real order can be placed.', link('practice', 'Open'))}
      ${card('c5', 'Your holdings', s.portfolio?.sectors ? tiles(tile('Value', inr(s.portfolio.value)), tile('Gain on cost', col(s.portfolio.value / s.portfolio.cost - 1))) + `<p style="margin-top:14px">${answer(s.portfolio.assessments)}.</p>` : `<p>You have not added any shares yet. QuantX can check them for concentration and risk, without a broker login.</p><p style="margin-top:12px">${link('holdings', 'Add my holdings')}</p>`, '', s.portfolio?.sectors ? link('holdings', 'Open') : '')}
      ${card('c7', 'Coming up', '<div id="up"></div>', '', link('news', 'All events'))}
      ${card('c5', 'Be careful about', risks.length ? `<ul class="list">${risks.map(x => `<li>${x}</li>`).join('')}</ul>` : '<p>No warnings today. Markets can still fall without one.</p>', '', link('risk', 'Risk monitor'))}
      ${F ? card('', 'How forecasts are doing', live.length ? '<div id="sc"></div>' : tiles(tile('Waiting for a result', waiting, 'recorded before the open'), tile('Scored so far', 0, 'too early to judge'), tile('Right in past tests', pct(F.shares.hit_rate), `of ${num(F.shares.forecasts, 0)} share forecasts; a coin toss gives 50%`)), '', link('predictions', 'Prediction history')) : ''}</div>`,
      after() {
        table('#q', [['Index', x => `${esc(x.name)}<span class="n">${x.stamp ? `${brief(x.stamp.as_of)}, ${esc(x.stamp.status)}` : 'Unavailable'}</span>`], ['Last', x => num(x.last)], ['Day', x => move(x.name)(x.day)], ['Year', x => move(x.name)(x.year)]], s.quotes?.['Indian market'] ?? [], { none: 'Quotes could not be collected.' }); events('#up', upcoming);
        if (moved.length) table('#ev', [['Share', x => stockLink(x.symbol)], ['Announcement', x => esc(x.kind), null, 'l wrap'], ['Filed', x => brief(x.time), null, 'l'], ['Move', x => col(x.reaction)]], moved);
        if ($('#eq') && p.curve.dates.length > 1) line($('#eq'), { x: p.curve.dates, series: [{ name: 'Practice account', values: p.curve.equity, color: S[0] }, { name: 'All stocks equally', values: p.curve.benchmark, color: S[1] }], fmt: (v, d) => num(v, d), xfmt: day, height: 190 });
        if ($('#sc')) scorecard('#sc', live);
        document.dispatchEvent(new Event('quantx:follow'));
      } };
  },

  async market() {
    const [m, r] = await Promise.all([api('market'), api('report').catch(() => null)]), g = m.regime, Q = Object.entries(r?.sections.quotes ?? {});
    return {
      title: { bull: 'The market is rising', bear: 'The market is falling', sideways: 'The market is moving sideways', volatile: 'The market is unusually jumpy', unknown: 'Too little history to describe the market' }[g.label],
      lead: `The NIFTY 50 is ${pct(Math.abs(g.trend))} ${g.trend < 0 ? 'below' : 'above'} its 200-day average, and ${pct(g.breadth, 0)} of ${m.universe} shares are above theirs.`,
      stamps: `<span class="stamp">Shares and indices: close of ${day(m.date)}</span>${r ? `<span class="stamp">World prices: delayed, collected ${brief(r.generated_at)}</span>` : ''}`,
      html: `<div class="grid">${card('', '', tiles(...m.indices.map(i => tile(esc(i.name), num(i.last), `${move(i.name)(i.day, p2)} day, ${move(i.name)(i.year)} year${i.date === m.date ? '' : `, to ${day(i.date)}`}`)), tile('Rising and falling', `${m.breadth.advancing} / ${m.breadth.declining}`, `${m.breadth.highs_52w} at year highs, ${m.breadth.lows_52w} at lows`)))}
        ${card('c7', `${m.universe} over two years`, '<div id="a"></div>', `Prices have swung more than on ${pct(g.vol_pct, 0)} of days in the last two years.`)}${card('c5', 'Sectors, past month', '<div id="b"></div>', 'Average of each sector’s shares, equally weighted.')}
        ${card('c7', 'All shares', '<div id="c"></div>', 'Select a share’s name for its page.')}${card('c5', 'Unusual moves', '<div id="d"></div>', 'Moves beyond 3 times usual, or volume above 2.5 times normal.')}
        ${Q.map(([k], i) => card('c6', esc(k), `<div id="g${i}"></div>`, k === 'Commodities' ? 'Futures switch contracts every month or so, which distorts month and year changes.' : '')).join('')}</div>`,
      after() {
        Q.forEach(([, rows], i) => quotes('#g' + i, rows));
        line($('#a'), { x: m.chart.dates, series: [{ name: m.universe, values: m.chart.index, color: S[0] }, { name: '200-day average', values: m.chart.sma200, color: S[1] }], fmt: v => num(v, 0), xfmt: day, height: 380 });
        bars($('#b'), [...m.sectors].sort((a, b) => b.month - a.month).map(s => ({ label: s.sector.length > 22 ? s.sector.slice(0, 21) + '…' : s.sector, value: s.month, note: `${s.sector}: day ${spct(s.day)}, week ${spct(s.week)}, year ${spct(s.year)}` })), spct);
        table('#c', [['Share', x => stockLink(x.symbol), x => x.symbol], ['Sector', x => esc(x.sector), x => x.sector, 'l'], ['Close', x => num(x.close), x => x.close], ['Day', x => col(x.ret, p2), x => x.ret], ['Month', x => col(x.month), x => x.month], ['Year', x => col(x.year), x => x.year], ['Size of move', x => x.z == null ? '–' : num(Math.abs(x.z), 1) + '× usual', x => x.z == null ? null : Math.abs(x.z)], ['Volume', x => x.volume_ratio == null ? '–' : num(x.volume_ratio, 1) + '× usual', x => x.volume_ratio]], m.stocks);
        table('#d', [['Share', x => stockLink(x.symbol)], ['Day', x => col(x.ret, p2)], ['Size of move', x => num(Math.abs(x.z), 1) + '× usual'], ['Volume', x => num(x.volume_ratio, 1) + '× usual']], m.anomalies, { none: 'No unusual moves on this day.' });
      } };
  },

  async daily() {
    const [r, n] = await Promise.all([report(), names()]), all = Object.values(r.sections).flatMap(x => x?.assessments ?? []), flag = ipoFlag(r.sections.ipo?.issues ?? []), opts = a => ({ name: n[a.instrument], ...flag(a) });
    return {
      stamps: `${made(r)}<span class="stamp">Share prices to ${day(r.latest_prices)}</span>`,
      html: `<div class="row">${select('t', 'Type', [['', 'All types'], ...[...new Set(all.map(a => a.asset))].map(x => [x, x])])}${select('o', 'Order', [['v', 'Verdict'], ['n', 'Name'], ['d', 'Newest data']])}<label class="field">Find<input type="search" id="f" placeholder="Name or word"></label></div><div id="b"></div>`,
      after() {
        const draw = () => {
          const t = $('#t').value, f = $('#f').value.trim().toLowerCase(), o = $('#o').value;
          let l = all.filter(a => (!t || a.asset === t) && (!f || `${a.instrument} ${n[a.instrument] ?? ''} ${a.summary} ${a.asset}`.toLowerCase().includes(f)));
          if (o === 'n') l = [...l].sort((a, b) => a.instrument.localeCompare(b.instrument));
          if (o === 'd') l = [...l].sort((a, b) => (b.stamps[0]?.as_of ?? '') > (a.stamps[0]?.as_of ?? '') ? 1 : -1);
          $('#b').innerHTML = l.length ? board(l, { opts }) : empty('Nothing matches', 'Try another word, or choose all types.');
        };
        $('#t').onchange = $('#o').onchange = $('#f').oninput = draw; draw();
      } };
  },

  async swing() {
    const [r, s] = await part('swing'), sc = await api('scanner').catch(() => null);
    return { stamps: made(r) + stamp(s.assessments[0]?.stamps[0]), html: (s.assessments.some(a => /nan%/i.test(a.costs)) ? warn(GAPNOTE) : '') + board(s.assessments) + grid(card('', `${new Set(s.active.map(x => x.symbol)).size} shares show a pattern now`, '<div id="x"></div>', 'Showing a pattern is not a reason to buy unless the pattern itself has worked.', link('patterns', 'Open patterns'))),
      after() { table('#x', [['Share', x => stockLink(x.symbol), x => x.symbol], ['Pattern', x => cap(x.setup), x => x.setup, 'l'], ['Research score', x => num(x.score, 0), x => x.score]], s.active, { pick: sc ? x => { const o = sc.opportunities.find(o => o.symbol === x.symbol && o.setup === x.setup); o ? patternDetail(o) : location.hash = 'stock/' + encodeURIComponent(x.symbol); } : undefined }); } };
  },

  async intraday() {
    const [r, s] = await part('intraday'), t = s.study;
    return { stamps: made(r) + stamp(s.stamp), html: board(s.assessments) + grid(card('', 'Average result per trade', '<div id="b"></div>', 'After costs. Bars to the left lost money.'), behind(card('', 'All measurements', '<div id="x"></div>', `Hourly prices for ${t.stocks} NIFTY 50 shares over ${t.sessions} sessions, ${day(t.first)} to ${day(t.last)}. Each day counts equally.`))),
      after() {
        bars($('#b'), t.rules.map(x => ({ label: x.name, value: x.net, note: `${num(x.trades, 0)} trades, ${pct(x.win_rate, 0)} made money` })), p3);
        table('#x', [['Rule', x => `${esc(x.name)}<span class="n">${esc(x.rule)}</span>`, null, 'wrap'], ['Trades', x => num(x.trades, 0)], ['Before costs', x => col(x.gross, p3)], ['Cost', x => pct(x.cost, 3)], ['After costs', x => col(x.net, p3)], ['Score', x => num(x.score, 1)], ['Made money', x => pct(x.win_rate, 0)]], t.rules);
      } };
  },

  async companies() {
    const [[r, s], n] = await Promise.all([part('companies'), names()]);
    return { stamps: made(r) + stamp(s.assessments[0]?.stamps[0]), html: board(s.assessments, { opts: a => ({ name: n[a.instrument] }) }) + grid(card('', 'All companies', `<div class="row" style="margin-top:0">${select('sec', 'Sector', [['', 'All sectors'], ...[...new Set(s.companies.map(c => c.sector))].sort().map(x => [x, x])])}</div><div id="x"></div>`, 'From the latest yearly accounts. Quality and price are ranks within the sector, and have not been shown to predict returns.'), s.skipped.length ? behind(card('', 'Left out', '<div id="y"></div>'), 'Companies left out, and why') : ''),
      after() {
        const draw = () => table('#x', [['Share', x => stockLink(x.symbol) + (n[x.symbol] ? `<span class="n">${esc(n[x.symbol])}</span>` : ''), x => x.symbol], ['Sector', x => esc(x.sector), x => x.sector, 'l'], ['Quality rank', x => pct(x.quality, 0), x => x.quality], ['Price rank', x => pct(x.value, 0), x => x.value], ['ROE', x => pct(x.roe, 0), x => x.roe], ['Profit growth', x => pct(x.profit_growth, 0), x => x.profit_growth], ['Debt/equity', x => num(x.debt_equity, 1), x => x.debt_equity], ['P/E', x => num(x.pe, 0), x => x.pe], ['Concerns', x => x.flags.length, x => x.flags.length]], s.companies.filter(c => !$('#sec').value || c.sector === $('#sec').value));
        $('#sec').onchange = draw; draw();
        if (s.skipped.length) table('#y', [['Share', x => esc(x.symbol)], ['Why', x => esc(x.why), null, 'l wrap']], s.skipped);
      } };
  },

  async derivatives() {
    const [r, s] = await part('options'), lim = v => v == null ? 'Unlimited' : num(v, 0);
    return { stamps: made(r) + stamp(s.stamp), html: pair(['What options are', 'An option is a contract on a future price. A buyer pays a fixed amount and can lose all of it. A seller receives that amount and can lose far more.'], ['What futures are', 'A future is an agreement to trade later at a price set today. A small deposit controls a large position, so gains and losses are magnified.']) + board(s.assessments)
        + grid(card('', 'What option prices assume', '<div id="x"></div>', 'Nearest expiry. If implied volatility is above realised, options are priced for more movement than has just happened. This is not a signal.'), behind(card('', 'Positions tested since 2017', '<div id="y"></div>', 'One trade per monthly expiry, held to the next. Results are shares of the index value per month. Prices are NSE closes, and the spread is assumed.') + card('', 'This month’s contracts', '<div id="z"></div>', 'What each would cost, make and lose per unit, in index points after costs. A position with unlimited loss is never recommended.'), 'See tested positions, contracts and Greeks')),
      after() {
        table('#x', [['Underlying', x => esc(x.symbol), x => x.symbol], ['Expiry', x => day(x.expiry), x => x.expiry, 'l'], ['Implied volatility', x => pct(x.atm_iv), x => x.atm_iv], ['Realised volatility', x => pct(x.realised), x => x.realised], ['Put/call open interest', x => num(x.put_call_oi), x => x.put_call_oi], ['Most calls at', x => num(x.most_calls, 0)], ['Most puts at', x => num(x.most_puts, 0)]], s.rows);
        table('#y', [['Index', x => x.symbol, x => x.symbol], ['Position', x => cap(x.structure.toLowerCase()), x => x.structure, 'l'], ['Used', x => esc(x.when), x => x.when, 'l wrap'], ['Months', x => x.trades, x => x.trades], ['Before costs', x => col(x.gross, p2), x => x.gross], ['After costs', x => col(x.net, p2), x => x.net], ['Score', x => score(x.score), x => x.score], ['Made money', x => pct(x.won, 0), x => x.won], ['Worst month', x => col(x.worst), x => x.worst], ['Passes', x => x.passes ? 'Yes' : 'No', null, 'l']], s.tested);
        table('#z', [['Index', x => x.symbol, x => x.symbol], ['Position', x => cap(x.structure.toLowerCase()), x => x.structure, 'l'], ['Expiry', x => day(x.expiry), null, 'l'], ['Contracts', x => x.legs.map(g => `${g.qty > 0 ? 'Buy' : 'Sell'} ${num(g.strike, 0)} ${g.kind === 'CE' ? 'call' : 'put'} at ${num(g.price)}`).join('<br>'), null, 'l'], ['Most it can make', x => lim(x.max_profit), x => x.max_profit], ['Most it can lose', x => lim(x.max_loss), x => x.max_loss], ['Make per 1 risked', x => x.max_profit != null && x.max_loss ? num(x.max_profit / -x.max_loss) : '–'], ['Breaks even at', x => x.breakeven.map(v => num(v, 0)).join(', ')], ['Costs', x => num(x.cost, 1), x => x.cost], ['Delta', x => num(x.greeks?.delta)], ['Gamma', x => num(x.greeks?.gamma, 5)], ['Theta, a day', x => num(x.greeks?.theta, 1)], ['Vega', x => num(x.greeks?.vega, 1)], ['Verdict', x => x.passes ? 'Passes' : 'No trade', null, 'l']], s.contracts);
      } };
  },

  async ipo() {
    const [r, s] = await part('ipo'), t = s.study, flag = ipoFlag(s.issues), over = x => { const d = nseDate(x.closes); return d && d < today(); };
    return { stamps: made(r) + stamp(s.issues[0]?.stamp), html: pair(['Selling on the first day', 'A listing gain needs you to be allotted shares. In popular issues most applicants get none, and in weak ones you get all you asked for.'], ['Holding for years', 'This depends on the business and the price paid, not on demand for the issue. Most past issues trailed the NIFTY 50 over their first year.'.replace('Most past issues trailed', t.year_excess.median < 0 ? 'More than half of past issues trailed' : 'More than half of past issues beat')])
        + grid(card('', 'Current issues', '<div id="x"></div>', 'Dates and bids are as NSE last published them. Check with your broker before applying.')) + board(s.assessments, { opts: flag })
        + grid(card('', `How ${t.issues} earlier issues did`, tiles(tile('Closed day one above offer', pct(t.listing_close.positive, 0), `middle result ${spct(t.listing_close.median)}`), tile('Beat NIFTY 50 in the first year', pct(t.year_excess.positive, 0), `middle result ${spct(t.year_excess.median)}`), tile('Average against NIFTY 50', spct(t.year_excess.mean), 'lifted by a few large winners'), tile('Worst tenth, first year', spct(t.year.worst_tenth), 'or worse')), `Main-board issues, ${day(t.first)} to ${day(t.last)}.`), behind(card('', 'By listing year', '<div id="y"></div>'))),
      after() {
        table('#x', [['Company', x => esc(x.company), x => x.company, 'wrap'], ['Status', x => over(x) ? '<span class="warn">Bidding closed</span>' : esc(x.state), null, 'l'], ['Board', x => esc(x.board), null, 'l'], ['Offer price', x => esc(x.price), null, 'l'], ['Opens', x => day(nseDate(x.opens)), x => nseDate(x.opens), 'l'], ['Closes', x => day(nseDate(x.closes)), x => nseDate(x.closes), 'l'], ['Bids received', x => x.times == null ? 'Not open' : num(x.times) + '×', x => x.times]], s.issues, { none: 'No issues are open or announced.' });
        table('#y', [['Listed in', x => x.year], ['Issues', x => x.issues], ['Middle day-one gain', x => col(x.median_listing)], ['Closed above offer', x => pct(x.positive, 0)], ['Middle result against NIFTY, next year', x => col(x.median_year_excess)]], t.by_year);
      } };
  },

  async funds() {
    const [r, s] = await part('funds'), I = s.index_fund;
    return { stamps: made(r) + stamp(s.stamp), html: pair(['How funds are compared', `Each fund is set against one that simply copies the NIFTY 50, which returned ${pct(I.y5)} a year over five years. All returns are after the fund’s own fees.`], ['What to look at', 'Prefer funds that beat the index in most three-year periods, with a worst fall you could sit through. One good year says very little.']) + board(s.assessments)
        + grid(card('', 'Compare funds', `<div class="row" style="margin-top:0">${select('c', 'Category', s.categories.map((c, i) => [i, c.name]))}</div><div id="x"></div>`, 'Direct growth plans. Funds that closed or merged are missing, which makes the past look better than it was.')),
      after() {
        const draw = () => { const c = s.categories[+$('#c').value]; table('#x', [['Fund', x => esc(x.name), x => x.name.toLowerCase(), 'wrap'], ['1 year', x => col(x.y1), x => x.y1], ['3 years, a year', x => col(x.y3), x => x.y3], ['5 years, a year', x => col(x.y5), x => x.y5], ['Monthly SIP, 5 years', x => col(x.sip5), x => x.sip5], ['Worst fall', x => pct(x.worst_fall), x => x.worst_fall], ['3-year periods ahead of index', x => x.beat_index == null ? 'Too new' : pct(x.beat_index, 0), x => x.beat_index]], c.funds); };
        $('#c').onchange = draw; draw();
      } };
  },

  async bonds() {
    const [r, s] = await part('bonds');
    return { stamps: made(r) + stamp(s.stamp), html: pair(['Yield', 'What you earn a year if you buy at today’s price and hold to the end. When a bond’s price falls, its yield rises.'], ['Maturity', 'The date the money is paid back. Longer bonds usually move more in price when interest rates change.'], ['Credit risk', 'The chance a borrower does not pay. It is very low for the government bonds here. Corporate bonds are not covered yet, because no free source gives their ratings.']) + board(s.assessments)
        + grid(card('', 'All traded bonds', '<div id="x"></div>', `Yields are ranges, because the source leaves out the month of maturity and whether interest is in the price. For comparison, the 3-month rate is ${pct(s.cash_rate, 2)}.`)),
      after() { table('#x', [['Bond', x => esc(x.name), x => x.name], ['Kind', x => esc(x.kind), x => x.kind, 'l'], ['Price', x => num(x.price), x => x.price], ['Yield from', x => pct(x.low, 2), x => x.low], ['Yield to', x => pct(x.high, 2), x => x.high], ['Years', x => num(x.years, 1), x => x.years], ['Rate sensitivity', x => num(x.duration, 1) + '%', x => x.duration], ['Traded', x => inr(x.traded), x => x.traded], ['Usable', x => x.reliable ? 'Yes' : 'No', x => +x.reliable, 'l']], s.rows); } };
  },

  async holdings() {
    const [r, s] = await part('portfolio');
    if (!s.sectors) return { stamps: made(r), html: grid(`<section class="card">${empty('No holdings added yet', 'Add a small file with your shares and QuantX will check each one’s weight, your sector mix and the risk of a bad day. The file stays on this computer.', '', 'holdings')}</section>`, card('c7', 'How to add your shares', `<ol class="list" style="list-style:decimal;padding-left:22px"><li>Open Notepad and write one line for each share, as in the example.</li><li>Save it as <code>holdings.csv</code> in the <code>data</code> folder inside the QuantX folder.</li><li>Press Update data on the dashboard.</li></ol>`), card('c5', 'Example file', '<pre>symbol,quantity,average_cost\nRELIANCE,10,1350.50\nTCS,5,3200</pre>', 'An example only. Use the NSE symbol, the number of shares and the average price you paid. Only NIFTY 200 shares are covered.')) + `<p style="margin-top:24px"><span class="soon">Upcoming</span> Reading holdings from a broker account.</p>` };
    return { stamps: made(r), html: grid(card('', '', tiles(tile('Value', inr(s.value)), tile('Paid', inr(s.cost)), tile('Gain on cost', col(s.value / s.cost - 1)), s.risk ? tile('One bad day in twenty', '−' + pct(Math.abs(s.risk.var95)), 'or worse') : ''))) + (s.unpriced.length ? warn(`No price is available for ${esc(s.unpriced.join(', '))}, so they are left out of these figures.`) : '') + board(s.assessments) };
  },

  async analysis() {
    const [r, p] = await Promise.all([report(), api('paper')]), h = r.sections.portfolio, own = !!h?.sectors, st = p.stats, k = p.risk;
    return { stamps: made(r), html: (own ? grid(card('c7', 'Your sector mix', '<div id="a"></div>', 'Share of the value of your holdings.'), card('c5', 'How this mix has behaved', h.risk ? tiles(tile('One bad day in twenty', '−' + pct(Math.abs(h.risk.var95)), 'or worse'), tile('Average of the worst days', '−' + pct(Math.abs(h.risk.es95))), tile('Worst fall', pct(h.risk.worst_fall))) : '<p class="note">These shares have too little shared history to measure.</p>', h.risk ? `Today’s weights over the last ${h.risk.days} trading days.` : ''))
        : grid(`<section class="card">${empty('Your own portfolio is not set up', 'Add your holdings to see your sector mix and risk here. Until then, the figures below are for the practice account only.', link('holdings', 'Add my holdings'), 'analysis')}</section>`))
        + `<div class="hrow"><h2>Practice account</h2><span class="note">Pretend money, to ${day(p.date)}</span></div><div class="grid">${st ? card('', 'Performance', tiles(tile('Return a year', pct(st.cagr)), tile('Volatility', pct(st.vol)), tile('Worst fall', pct(st.max_drawdown)), p.fills.length ? tile('Sharpe', num(st.sharpe)) : tile('Trades made', 0, 'so risk measures say little')), p.fills.length ? '' : 'The account has stayed in cash, because no idea passed the tests. Its return is interest.') : card('', 'Performance', '<p class="note">Run at least one day in the practice account first.</p>')}
        ${card('c7', 'Growth of ₹1', '<div id="q"></div>')}${card('c5', 'Where the money is', '<div id="al"></div>')}</div>`,
      after() {
        if (own) bars($('#a'), h.sectors.map(x => ({ label: x.sector, value: x.weight })), v => pct(v, 0));
        growth($('#q'), p);
        bars($('#al'), [{ label: 'Cash', value: p.cash / p.equity }, ...Object.entries(k?.sectors ?? {}).map(([label, value]) => ({ label, value }))], v => pct(v, 0));
      } };
  },

  async risk() {
    const [r, p, m] = await Promise.all([api('report').catch(() => null), api('paper'), api('market')]), L = p.limits, g = m.regime, h = r?.sections.portfolio, k = p.risk, eq = p.curve.equity, quote = Object.values(r?.sections.quotes ?? {}).flat().find(x => /VIX/.test(x.name));
    const use = (t, v, max, f = pct) => `<div class="meter"><div><span>${t}</span><span class="n">${f(v)} of ${f(max)}</span></div><span class="t"><i class="${v / max >= .8 ? 'hot' : ''}" style="width:${Math.min(100, Math.max(0, v / max) * 100)}%"></i></span></div>`;
    const big = Math.max(0, ...p.positions.map(x => x.weight)), sec = Math.max(0, ...Object.values(k?.sectors ?? {})), loss = eq.length > 1 ? Math.max(0, 1 - eq.at(-1) / eq.at(-2)) : 0, fall = Math.abs(p.curve.drawdown.at(-1) ?? 0), n = (r?.alerts ?? []).length;
    return { stamps: `<span class="stamp">Market: close of ${day(m.date)}</span><span class="stamp">Practice account: ${day(p.date)}</span>`,
      html: (p.killed ? warn('The emergency stop is on. Everything is being sold and nothing new is bought.', '', 'badbox') : p.halt ? warn(`New buying is paused: ${esc(p.halt)}`) : '') + grid(
        card('c5', 'Market risk', tiles(tile('Market', cap(MOOD[g.label])), tile('Volatility', pct(g.vol), `higher than ${pct(g.vol_pct, 0)} of recent days`), quote ? tile('India VIX', num(quote.last), brief(quote.stamp?.as_of)) : '', tile('Shares above 200-day average', pct(g.breadth, 0))), g.vol_pct > .8 ? 'Prices are swinging more than usual.' : 'Prices are not swinging unusually.'),
        card('c7', 'Practice account limits', use('Money in shares', 1 - p.cash / p.equity, L.max_gross) + use('Largest share', big, L.max_position) + use('Largest sector', sec, L.max_sector) + use('Loss on the last day', loss, L.daily_loss) + use('Fall from the highest point', fall, L.max_drawdown) + use('Number of shares', p.positions.length, L.max_names, v => num(v, 0)), 'Reaching the fall limit triggers the emergency stop.', link('practice', 'Open account')),
        k ? card('c7', 'How today’s shares would have done in past shocks', '<div id="st"></div>') + card('c5', 'Which shares carry the risk', '<div id="rc"></div>', `One bad day in twenty: ${pct(k.hist_var, 2)} or worse.`) : card('c7', 'Past shocks', '<p>The practice account holds only cash, so a market shock would not affect it today. Replays appear here once it owns shares.</p>'),
        card(k ? '' : 'c5', 'Your holdings', h?.risk ? tiles(tile('One bad day in twenty', '−' + pct(Math.abs(h.risk.var95)), 'or worse'), tile('Worst fall of this mix', pct(h.risk.worst_fall))) : `<p>${h?.sectors ? 'Your shares have too little shared history to measure.' : 'You have not added any holdings.'}</p><p style="margin-top:10px">${link('holdings', h?.sectors ? 'Open my holdings' : 'Add my holdings')}</p>`),
        card('', 'Alerts', n ? `<ul class="list">${r.alerts.map(a => `<li>${esc(a)}</li>`).join('')}</ul>` : `<p>${r ? 'No alerts in the latest research. Markets can still fall without a warning.' : 'No research yet.'}</p>`),
        behind(card('', '', `<dl class="facts"><dt>Risk on each trade</dt><dd>At most ${pct(L.risk_per_trade)} of the account is lost if the planned exit is reached.</dd><dt>Similar shares</dt><dd>A share is refused if it moves too closely with one already held (correlation above ${num(L.max_correlation, 1)}).</dd><dt>Evidence</dt><dd>A pattern needs a score of ${L.min_t} before it can be traded.</dd><dt>Real orders</dt><dd>Switched off. QuantX has no connection to a broker.</dd></dl>`), 'See the other rules')),
      after() {
        if (!k) return;
        bars($('#rc'), Object.entries(k.contributions).sort((a, b) => b[1] - a[1]).map(([label, value]) => ({ label, value })), v => pct(v, 0));
        bars($('#st'), k.stress.map(s => ({ label: s.episode, value: s.return, note: `${s.from} to ${s.to}. ${pct(s.coverage, 0)} of the account’s shares were listed then.` })), spct);
      } };
  },

  async practice() {
    const p = await api('paper'), end = p.date === p.latest_bar || !!p.calendar_problem;
    return { title: `${inr(p.equity)} practice account`, stamps: `<span class="stamp">Account has reached ${day(p.date)}</span><span class="stamp">Prices run to ${day(p.latest_bar)}</span>`,
      html: `${p.calendar_problem ? warn(esc(p.calendar_problem), '', 'badbox') : ''}${p.killed ? warn('Emergency stop is on. Everything is being sold and nothing new is bought. Start again to resume.', '', 'badbox') : p.halt ? warn(`New buying is paused: ${esc(p.halt)}`) : ''}
      <div class="row"><button class="btn primary" data-n="1" ${end ? 'disabled' : ''}>Run next day</button><button class="btn" data-n="20" ${end ? 'disabled' : ''}>Run 20 days</button><button class="btn" id="reset">Start again</button><button class="btn danger" id="kill" ${p.killed ? 'disabled' : ''}>Emergency stop</button><span class="note" id="msg" role="status">${p.calendar_problem ? '' : end ? 'Up to date. Update data on the dashboard for newer prices.' : ''}</span></div>
      <div class="grid">${card('', '', tiles(tile('Profit so far', col(p.return), p.fills.length ? 'includes interest on cash' : 'interest on cash only; no trades made'), tile('Cash', inr(p.cash)), tile('Finished trades', p.trades_closed, p.win_rate == null ? '' : `${pct(p.win_rate, 0)} made money`), tile('Profit from finished trades', inr(p.realised_pnl)), tile('Fees paid', inr(p.fees)), tile('Worst fall', pct(p.stats?.max_drawdown))))}
      ${card('c8', 'Compared with simple choices', '<div id="q"></div>', 'What ₹1 became. “All stocks equally” buys every share on the list and rebalances monthly, after costs.' + (p.fills.length ? '' : ' With no trades yet, the account and cash lines are the same.'))}${card('c4', 'Orders for the next morning', '<div id="ord"></div>')}
      ${card('', 'Shares held', '<div id="pos"></div>')}${card('', 'Past trades', '<div id="f"></div>')}
      ${behind(card('', '', '<p>Each day the account fills last night’s orders at the opening price, sells anything that has fallen to its planned exit, checks its loss limits, then reviews the market for tomorrow.</p><p style="margin-top:10px">“Start again” wipes the account and goes back 250 trading days. The <a href="#audit">decision log</a> is kept.</p>'), 'How the account works')}</div>`,
      after() {
        growth($('#q'), p);
        table('#ord', [['Share', o => stockLink(o.symbol)], ['Side', o => o.qty > 0 ? 'Buy' : 'Sell', null, 'l'], ['Quantity', o => num(Math.abs(o.qty), 0)], ['Reason', o => cap(o.reason), null, 'l']], p.orders, { none: 'Nothing to buy or sell. No idea passed the tests.' });
        table('#pos', [['Share', x => stockLink(x.symbol)], ['Sector', x => esc(x.sector), null, 'l'], ['Opened', x => day(x.opened), x => x.opened, 'l'], ['Pattern', x => cap(x.reason), null, 'l'], ['Quantity', x => num(x.qty, 0)], ['Paid', x => num(x.entry)], ['Price', x => num(x.mark)], ['Planned exit', x => num(x.stop)], ['Weight', x => pct(x.weight), x => x.weight], ['Profit', x => col(x.pnl, inr), x => x.pnl]], p.positions, { none: 'No shares. The account is all in cash.' });
        table('#f', [['Date', x => day(x.date), x => x.date], ['Share', x => stockLink(x.symbol), x => x.symbol, 'l'], ['Side', x => x.side === 'BUY' ? 'Buy' : 'Sell', x => x.side, 'l'], ['Quantity', x => num(x.qty, 0)], ['Price', x => num(x.price)], ['Fees', x => inr(x.fees)], ['Reason', x => cap(x.reason), null, 'l'], ['Profit', x => x.pnl == null ? '–' : col(x.pnl, inr), x => x.pnl]], p.fills, { none: 'No trades yet.' });
        const all = () => $$('main .row .btn');
        const act = async (f, done) => { const was = all().map(b => b.disabled); all().forEach(b => b.disabled = true); $('#msg').textContent = 'Working…'; try { const r = await f(); document.dispatchEvent(new Event('quantx:refresh')); toast(done(r)); } catch (e) { $('#msg').textContent = e.message; toast(e.message, true); all().forEach((b, i) => b.disabled = was[i]); } };
        $$('[data-n]').forEach(b => b.onclick = () => act(() => api('paper/step', { n: +b.dataset.n }), r => r.advanced ? `Moved forward ${r.advanced} day${r.advanced > 1 ? 's' : ''}.` : 'Already at the latest prices.'));
        $('#reset').onclick = async () => { if (await sure('Start the practice account again?', 'This removes its shares, trades and results, and goes back 250 trading days. It cannot be undone. The decision log is kept.', 'Start again')) act(() => api('paper/reset', { sessions: 250 }), () => 'The practice account has started again.'); };
        $('#kill').onclick = async () => { if (await sure('Use the emergency stop?', 'Every practice share is sold on the next day you run, and nothing new is bought. Only starting again turns the account back on.', 'Stop trading')) act(() => api('paper/kill', {}), () => 'The emergency stop is on.'); };
      } };
  },

  async forecasts() {
    const [r, s] = await part('forecasts'), h = s.shares, ok = s.index.some(i => i.grades.some(g => g.trusted)) || h.trusted;
    return { lead: ok ? 'At least one model has beaten the usual rate in testing. Its forecasts are still chances, not promises.' : 'No model has beaten the usual rate in testing, so forecasts have no influence on any verdict.', stamps: made(r) + stamp(s.stamp),
      html: grid(card('', 'Chance that the NIFTY 50 rises', tiles(...s.index.map(i => tile(`Next ${i.horizon} session${i.horizon > 1 ? 's' : ''}`, pct(i.probability, 0), `usual rate ${pct(i.base_rate, 0)}`))), `${ok ? '' : 'These equal the usual rate, because no model has earned a say. '}From the close of ${day(s.index[0].origin)}.`)) + board(s.assessments)
        + `<p style="margin-top:20px"><span class="soon">Upcoming</span> Written analysis by language models. The forecasts here come from statistical models only.</p>`
        + grid(behind(card('', 'Index models, tested on days they had not seen', '<div id="x"></div>', 'A model is trusted only if its error is below the usual rate’s by more than luck explains, which means a score of 3.2.') + card('c7', 'Share ranking model', tiles(tile('Right', pct(h.hit_rate), `of ${num(h.forecasts, 0)} forecasts`), tile('Top tenth against average', p2(h.top_tenth), `per ${h.horizon} sessions, after costs`), tile('Score', num(h.score, 1), 'needs 3.2')) + '<div id="y" style="margin-top:16px"></div>', `Highest and lowest ranked now.${h.trusted ? '' : ' Not a recommendation: the model has shown no skill.'}`) + card('c5', 'What the ranking uses', '<div id="z"></div>', 'Effect of each input in the latest fit.') + card('', 'Days that looked like today', '<div id="sim"></div>', 'What the NIFTY 50 did after the 100 most similar past days.'), 'See how the models were tested')),
      after() {
        table('#x', [['Sessions ahead', x => x.h], ['Model', x => esc(x.model), null, 'l'], ['Right', x => pct(x.hit_rate)], ['Usual answer right', x => pct(x.base_hit_rate)], ['Error', x => num(x.brier, 4)], ['Usual-rate error', x => num(x.base_brier, 4)], ['Score', x => x.score == null ? 'Same as usual rate' : num(x.score, 1)], ['Trusted', x => x.trusted ? 'Yes' : 'No', null, 'l']], s.index.flatMap(i => i.grades.map(g => ({ h: i.horizon, ...g }))));
        table('#y', [['Share', x => stockLink(x.symbol), x => x.symbol], ['Model says', x => pct(x.model), x => x.model], ['Used', x => pct(x.probability), x => x.probability]], [...h.highest, ...h.lowest], { filter: false });
        table('#z', [['Input', x => esc(cap(x.name)), null, 'wrap'], ['Effect', x => num(x.effect, 3), x => Math.abs(x.effect)]], h.drivers);
        table('#sim', [['Sessions ahead', x => x.horizon], ['Rose', x => pct(x.similar.rose, 0)], ['Middle result', x => col(x.similar.median, p2)], ['Worst tenth', x => col(x.similar.worst_tenth, p2)], ['Best tenth', x => col(x.similar.best_tenth, p2)]], s.index.filter(i => i.similar));
      } };
  },

  async news() {
    const [r, s] = await part('events'), items = r.sections.news?.items ?? [], F = s.flows, pol = [['RBI rate decision', s.rbi], ['US Federal Reserve decision', s.fed]].filter(x => x[1]).map(([name, x]) => ({ name, ...x })), kinds = [...new Set(items.map(x => x.kind))];
    return { stamps: made(r) + stamp(s.stamp),
      html: grid(card('', 'Announcements that moved prices', '<div id="x"></div>', 'NIFTY 200 companies over the last five sessions, largest moves first. Select one to see what followed similar news.'), card('c7', 'Headlines', `${kinds.length > 1 ? `<div class="row" style="margin-top:0">${select('k', 'Source', [['', 'All sources'], ...kinds.map(x => [x, x])])}</div>` : ''}<div id="n"></div>`, 'Headlines never change a verdict. Links open the original.'), card('c5', 'Coming up', '<div id="w"></div>', F ? `Institutions on ${esc(F.date)}, net: ${Object.entries(F.net).map(([k, v]) => `${esc(k)} ₹${num(v, 0)} Cr`).join(', ')}.` : ''))
        + board(s.assessments, { heading: 'Does buying after news work?' })
        + `<p style="margin-top:20px"><span class="soon">Not available</span> Measured impact of government policy and world events. Headlines are shown, but their effect on prices is not estimated.</p>`
        + grid(behind(card('', 'What followed similar news since 2017', '<div id="y"></div>', `${num(s.filings, 0)} filings read. Returns are against the average share, from the open after the first reaction.`) + card('', 'Rate decisions and the NIFTY 50', '<div id="z"></div>', `The first session that could react.${s.us_inflation ? ` US consumer prices rose ${pct(s.us_inflation.yearly)} in the year to ${esc(s.us_inflation.month)}.` : ''} ${esc(s.notes.join(' '))}`))),
      after() {
        const more = x => drawer(`<h2>${esc(x.symbol)}</h2><p class="n">${esc(x.kind)} · filed ${brief(x.time)}</p><p class="big">${esc(x.text)}</p>${x.link ? `<p>${ext(x.link, 'Read the filing')}</p>` : ''}<h3>Price reaction</h3>${tiles(tile('Against the average share', col(x.reaction)), tile('Already reacted?', esc(x.reacted)))}
          <h3>After similar news since 2017</h3>${x.record ? `<p class="note">${num(x.record.events, 0)} events: ${esc(x.record.kind.toLowerCase())}, ${esc(x.record.side.toLowerCase())}. Against the average share, before costs.</p>${tiles(tile('Next 5 sessions', col(x.record.after5, p2)), tile('Next 20 sessions', col(x.record.after20, p2)), tile('Next 60 sessions', col(x.record.after60, p2)))}<p class="callout" style="margin-top:14px">${icon('info')}<span>${x.record.passes ? 'This passed the tests used here.' : `Not a reason to trade. ${esc(x.record.why ?? '')}`}</span></p>` : '<p class="note">There are too few similar events to compare.</p>'}
          <h3>This company’s last ones</h3>${x.examples.length ? `<ul>${x.examples.map(e => `<li>${day(e.date)}: ${spct(e.after20)} over the next 20 sessions</li>`).join('')}</ul>` : '<p class="note">None on record.</p>'}<p>${link('stock/' + encodeURIComponent(x.symbol), `Open the ${esc(x.symbol)} page`)}</p>`);
        table('#x', [['Share', x => stockLink(x.symbol), x => x.symbol], ['Announcement', x => esc(x.kind), x => x.kind, 'l wrap'], ['Filed', x => brief(x.time), x => x.time, 'l'], ['Move', x => col(x.reaction), x => x.reaction], ['Already reacted?', x => esc(x.reacted), null, 'l'], ['After similar news, 20 sessions', x => x.record?.after20 == null ? '–' : p2(x.record.after20), x => x.record?.after20]], s.recent, { pick: more, none: 'No filings in the last five sessions.' });
        const heads = () => table('#n', [['Headline', x => headline(x), null, 'wrap']], items.filter(x => !$('#k')?.value || x.kind === $('#k').value), { none: 'No headlines were collected.' });
        if ($('#k')) $('#k').onchange = heads; heads(); events('#w', eventTime(r));
        table('#y', [['News', x => esc(x.kind), x => x.kind], ['First reaction', x => esc(x.side), x => x.side, 'l'], ['Events', x => num(x.events, 0), x => x.events], ['Usual move that day', x => pct(x.typical_move), x => x.typical_move], ['5 sessions', x => col(x.after5, p2), x => x.after5], ['20 sessions', x => col(x.after20, p2), x => x.after20], ['60 sessions', x => col(x.after60, p2), x => x.after60], ['20 sessions, after costs', x => col(x.net20, p2), x => x.net20], ['Score', x => score(x.score20), x => x.score20]], s.tested);
        table('#z', [['Decision', x => esc(x.name)], ['Times', x => x.events], ['Average size of move', x => pct(x.average_size, 2)], ['Ordinary day', x => pct(x.ordinary_size, 2)], ['Rose', x => pct(x.rose, 0)], ['Rose on ordinary days', x => pct(x.ordinary_rose, 0)]], pol);
      } };
  },

  async patterns() {
    const s = await api('scanner'), blank = s.setups.every(x => x.t == null), proven = s.setups.some(x => x.t >= s.min_t), n = new Set(s.opportunities.map(o => o.symbol)).size;
    return { title: `${n} share${n === 1 ? ' shows' : 's show'} a pattern`, lead: proven ? 'At least one pattern has beaten luck in past tests.' : blank ? 'Whether the patterns work could not be measured today, so treat them as research only.' : 'None of these patterns has beaten luck in past tests, so QuantX does not trade them.', stamps: `<span class="stamp">Close of ${day(s.date)}</span>`,
      html: (blank ? warn(GAPNOTE) : '') + grid(card('c7', 'Showing a pattern', `<div class="row" style="margin-top:0">${select('p', 'Pattern', [['', 'All patterns'], ...s.setups.map(x => [x.name, cap(x.name)])])}</div><div id="o"></div>`), card('c5', 'Warning signs', '<div id="v"></div>', 'Shares the rules say to leave alone for now.'), card('', 'Has each pattern worked?', '<div id="e"></div>', `Buy at the next open, sell at the planned exit or after 20 sessions. A pattern must also beat the average share. The t-statistic is the weaker of the two tests, and trading needs ${s.min_t}.`)),
      after() {
        const draw = () => table('#o', [['Share', x => stockLink(x.symbol), x => x.symbol], ['Pattern', x => cap(x.setup), x => x.setup, 'l'], ['Research score', x => num(x.score, 0), x => x.score], ['Planned exit', x => pct(Math.abs(x.downside)) + ' lower', x => Math.abs(x.downside)], ['Trading cost', x => pct(x.cost, 2), x => x.cost]], s.opportunities.filter(x => !$('#p').value || x.setup === $('#p').value), { none: 'No share shows this pattern today.', pick: patternDetail });
        $('#p').onchange = draw; draw();
        table('#v', [['Share', x => stockLink(x.symbol), x => x.symbol], ['Why', x => esc(x.reasons.join('; ')), null, 'l wrap']], s.avoid, { none: 'None today.' });
        const q = f => x => x.t == null ? 'Not measured' : f(x);
        table('#e', [['Pattern', x => cap(x.name)], ['Rule', x => esc(cap(x.rule)), null, 'l wrap'], ['Signals', q(x => num(x.events, 0))], ['Over cash', q(x => col(x.edge, p2))], ['After costs', q(x => col(x.net_edge, p2))], ['Over average share', q(x => col(x.vs_universe, p2))], ['t-statistic', q(x => num(x.t))], ['Days in profit', q(x => pct(x.hit_rate, 0))]], s.setups);
      } };
  },

  async strategies() {
    const r = await api('research'), ok = r.strategies.filter(s => s.accepted).length;
    const mark = x => x.bench ? '<span class="note">Benchmark</span>' : x.accepted ? `<span class="tag good">${icon('Buy')}Passed</span>` : x.verdict === 'negative' ? `<span class="tag bad">${icon('Avoid')}Worse than benchmark</span>` : `<span class="tag">${icon('No trade')}Not proven</span>`;
    const bm = Object.entries(r.benchmarks).map(([name, oos]) => ({ name, oos, bench: true })), un = f => x => x.bench ? '–' : f(x), params = p => Object.entries(p).map(([k, v]) => `${words(k)} ${v}`).join(', ');
    const detail = s => {
      const v = s.validation, o = s.oos;
      $('#s').innerHTML = `<div class="hrow"><h2>${cap(s.name)}</h2>${mark(s)}</div>` + grid(card('c8', `Against ${plain(s.benchmark).toLowerCase()}`, '<div id="c1"></div>', 'What ₹1 would have become, after costs.'), card('c4', 'The idea', `<p>${esc(s.hypothesis)}</p><h2 style="margin:20px 0 8px">${s.accepted ? 'Why it passed' : 'Why it did not pass'}</h2><p>${s.accepted ? 'It beat its benchmark by more than luck explains.' : s.verdict === 'negative' ? 'It did worse than its benchmark, by more than luck explains.' : 'Its result is too close to its benchmark to tell skill from luck.'}</p>`),
        behind(card('c4', 'Tests', `<ul>${(s.failures.length ? s.failures : ['It cleared every gate.']).map(f => `<li>${esc(cap(f))}</li>`).join('')}</ul><h2 style="margin:16px 0 6px">Rule</h2><p>${esc(s.math)}</p><p class="note">${esc(s.assumptions)} Costs: ${esc(s.costs)}.</p>`) + card('c8', 'Falls from the highest point', '<div id="c2"></div>')
          + card('', 'Uncertainty', tiles(tile('Sharpe, 95% interval', `${num(v.sharpe_ci[0])} to ${num(v.sharpe_ci[1])}`), tile('Active return, 95% interval', `${spct(v.active_ci[0])} to ${spct(v.active_ci[1])}`), tile('Alpha t-statistic', num(v.alpha_t), 'after removing market exposure'), tile('Sharpe expected from luck', num(v.luck_threshold_annual), `best of ${v.trials} trials without skill`), tile('95% VaR, one day', pct(o.var95, 2), `passed ${s.var_test.breaches} times, ${num(s.var_test.expected, 0)} expected`), tile('Expected shortfall', pct(o.es95, 2))))
          + card('c6', 'Sharpe if costs were higher or lower', '<div id="c3"></div>') + card('c6', 'Return by year', '<div id="c4"></div>') + card('c6', 'Settings chosen in each window', '<div id="c5"></div>') + card('c6', 'Every setting tried', '<div id="c6"></div>', 'Full-period figures, shown so the search is visible. The best row is not evidence.'), 'See the tests, costs and settings'));
      line($('#c1'), { x: s.curve.dates, series: [{ name: cap(s.name), values: s.curve.strategy, color: S[0] }, { name: plain(s.benchmark), values: s.curve.benchmark, color: S[1] }], fmt: x => num(x), xfmt: day });
      line($('#c2'), { x: s.curve.dates, series: [{ name: 'Drawdown', values: s.curve.drawdown, color: S[0] }], fmt: x => pct(x, 0), xfmt: day, zero: true, area: true, height: 200 });
      bars($('#c3'), Object.entries(s.cost_sensitivity).map(([k, x]) => ({ label: `${k}× costs`, value: x })), x => num(x));
      table('#c4', [['Year', y => y.year], ['Strategy', y => col(y.strategy)], ['Benchmark', y => col(y.benchmark)]], s.years);
      table('#c5', [['From', f => day(f.from)], ['Settings', f => esc(params(f.params)), null, 'l wrap'], ['Active return', f => col(f.active_return)]], s.folds, { filter: false });
      table('#c6', [['Settings', g => esc(params(g.params)), null, 'wrap'], ['Sharpe', g => num(g.sharpe), g => g.sharpe], ['Active return', g => col(g.active_return), g => g.active_return]], s.grid, { filter: false });
    };
    return { title: ok ? `${ok} of ${r.strategies.length} strategies passed the tests` : 'No strategy has proved itself yet', lead: `Each was tested on ${esc(r.universe)} shares from ${day(r.period.oos_from)} to ${day(r.period.last)}, after costs. Past returns do not predict future ones.`, stamps: `<span class="stamp">Tested ${brief(r.generated_at)}</span>`,
      html: (r.stale ? warn('Prices have changed since these tests ran. Update data on the dashboard to run them again.') : '') + grid(card('', 'Results', '<div id="t"></div>')) + '<div id="s"></div>' + grid(behind(card('', 'All measurements', '<div id="all"></div>', `Settings are chosen on the previous three years, then traded for the next six months. To pass, a strategy needs an active-return t-statistic of at least ${r.gates.t_stat}, a deflated Sharpe of at least ${r.gates.dsr}, an overfitting chance of at most ${r.gates.pbo}, and a gain over its benchmark even at twice the assumed costs.`) + card('', 'Limits of these tests', `<ul>${r.caveats.map(c => `<li>${esc(c)}</li>`).join('')}</ul>`), 'Compare all measurements and read the limits')),
      after() {
        table('#t', [['Strategy', x => plain(x.name)], ['Result', mark, null, 'l'], ['Return a year', x => pct(x.oos.cagr), x => x.oos.cagr], ['Worst fall', x => pct(x.oos.max_drawdown), x => x.oos.max_drawdown], ['Against benchmark', un(x => col(x.validation.active_return)), x => x.validation?.active_return]], [...r.strategies, ...bm.filter(x => !x.name.includes('hindsight'))], { pick: x => { if (!x.bench) { detail(x); $('#s').scrollIntoView({ behavior: 'smooth' }); } } });
        table('#all', [['Strategy', x => plain(x.name), null, 'wrap'], ['Result', mark, null, 'l'], ['CAGR', x => pct(x.oos.cagr)], ['Sharpe', x => num(x.oos.sharpe)], ['Max drawdown', x => pct(x.oos.max_drawdown)], ['Yearly turnover', un(x => num(x.oos.annual_turnover, 1) + '×')], ['Yearly cost', un(x => pct(x.oos.annual_cost_drag))], ['Active return', un(x => col(x.validation.active_return))], ['Active t', un(x => num(x.validation.t_stat))], ['Beta', un(x => num(x.validation.beta))], ['Alpha', un(x => col(x.validation.alpha))], ['Deflated Sharpe', un(x => num(x.validation.dsr))], ['Overfitting', un(x => num(x.validation.pbo))]], [...r.strategies, ...bm]);
        detail(r.strategies[0]);
      } };
  },

  async simulator(id) { return simulated(id); },

  async predictions() {
    const [r, s] = await part('forecasts'), L = s.ledger, live = scored(L), wait = L.scorecard.reduce((t, x) => t + x.waiting, 0), done = L.scorecard.reduce((t, x) => t + x.scored, 0);
    return { lead: done ? `${num(done, 0)} results are in and ${num(wait, 0)} are waiting. A few weeks say little about skill.` : 'Recording has just begun, so no forecast has reached its end date yet.', stamps: made(r),
      html: (L.chain.ok ? '' : warn(`The record was altered at entry ${L.chain.broken_at}. Do not rely on it.`, '', 'badbox')) + grid(card('', '', tiles(tile('Entries stored', num(L.chain.entries, 0), L.chain.ok ? 'the record is intact' : 'the record was altered'), tile('Waiting for a result', num(wait, 0)), tile('Scored', num(done, 0)), tile('Right in past tests', pct(s.shares.hit_rate), `of ${num(s.shares.forecasts, 0)} share forecasts`)), L.note ? esc(L.note) : ''), card('', 'Results since recording began', '<div id="v"></div>'), card('', 'Latest recorded forecasts', '<div id="w"></div>'), card('', 'When a model said 60%, how often did it happen?', '<div id="u"></div>', 'NIFTY 50, on past days the models had not seen. The closer the two figures, the more honest the model.')),
      after() {
        scorecard('#v', live.length ? live : L.scorecard);
        table('#w', [['Made', x => brief(x.made_at), x => x.made_at], ['About', x => esc(x.instrument), null, 'l'], ['Model', x => esc(x.model), null, 'l'], ['Sessions', x => x.horizon], ['Chance of a rise', x => pct(x.probability)], ['Result', x => x.happened == null ? 'Waiting' : `${x.happened ? 'Happened' : 'Did not happen'}${x.value == null ? '' : `, ${p2(x.value)}`}`, null, 'l']], L.recent, { filter: false });
        table('#u', [['Model', x => esc(x.model)], ['Sessions', x => x.h], ['Said', x => pct(x.said)], ['Happened', x => pct(x.happened)], ['Days', x => num(x.n, 0)]], s.index.flatMap(i => i.grades.filter(x => x.model !== 'Combined').flatMap(x => x.calibration.map(c => ({ h: i.horizon, model: x.model, ...c })))), { filter: false });
      } };
  },

  async calculator() {
    const d = await api('options/defaults'), atm = Math.round(d.spot / 100) * 100;
    return { html: `<form class="row" id="f">${select('st', 'Position', [['bull', 'Bull call spread'], ['single', 'Single option'], ['straddle', 'Long straddle'], ['condor', 'Iron condor'], ['covered', 'Short strangle']])}<label class="field" id="typ">Type<select name="call"><option value="1">Call</option><option value="">Put</option></select></label>${[['spot', 'Index level now', d.spot.toFixed(2), 1, 1e7], ['strike', 'Strike price', atm, 1, 1e7], ['days', 'Days to expiry', 30, 1, 1825], ['vol', 'Volatility %', (d.vol * 100).toFixed(1), 1, 300], ['rate', 'Interest rate %', 6, -5, 50], ['div', 'Dividend yield %', 1.2, 0, 50]].map(([n, l, v, a, b]) => `<label class="field">${l}<input name="${n}" value="${v}" type="number" step="any" min="${a}" max="${b}" required></label>`).join('')}<button class="btn primary">Calculate</button></form><p id="about" class="note"></p><p id="err" class="down" role="alert"></p><div id="out"></div>`,
      after(alive) {
        const f = $('#f'), ABOUT = { bull: 'Gains if the index rises. Both the gain and the loss are limited.', single: 'One call or put bought. The most you can lose is the premium.', straddle: 'A call and a put bought together. Gains if the index moves a long way in either direction.', condor: 'Gains a little if the index stays in a range. The loss outside it is limited.', covered: 'A call and a put sold. Gains a little if the index stays calm, with an unlimited possible loss.' };
        const run = async e => {
          e?.preventDefault();
          const g = n => +f[n].value, st = $('#st'), K = g('strike'), w = Math.max(50, Math.round(K * .02 / 50) * 50), call = !!f.call.value, leg = (kind, strike, qty) => ({ kind, strike, qty });
          const legs = { straddle: [leg('call', K, 1), leg('put', K, 1)], condor: [leg('put', K - 2 * w, 1), leg('put', K - w, -1), leg('call', K + w, -1), leg('call', K + 2 * w, 1)], bull: [leg('call', K, 1), leg('call', K + w, -1)], covered: [leg('put', K - w, -1), leg('call', K + w, -1)], single: [leg(call ? 'call' : 'put', K, 1)] }[st.value];
          const go = $('.btn.primary', f); go.disabled = true;
          let r; try { r = await api('options', { spot: g('spot'), strike: K, days: g('days'), vol: g('vol') / 100, rate: g('rate') / 100, div: g('div') / 100, call, legs }); if (!alive()) return; $('#err').textContent = ''; } catch (x) { if (alive()) $('#err').textContent = x.message; return; } finally { go.disabled = false; }
          const s = r.strategy, lim = v => v == null ? 'Unlimited' : num(Math.abs(v)), G = r.greeks;
          $('#out').innerHTML = grid(card('c8', 'Profit or loss by index level', '<div id="pay"></div>', 'One unit of each contract, before trading costs. The dashed line is the index now.'), card('c4', esc(st.selectedOptions[0].text), tiles(tile(s.premium >= 0 ? 'You pay' : 'You receive', num(Math.abs(s.premium))), tile('Most you can make', lim(s.max_profit)), tile('Most you can lose', lim(s.max_loss)), tile('Breaks even at', s.breakevens.map(b => num(b, 0)).join(', ') || '–'), tile('Delta', num(s.greeks.delta, 3)), tile('Theta per day', num(s.greeks.theta))) + `<p class="note" style="margin-top:14px">The pricing model puts the chance of profit at ${pct(s.risk_neutral_prob_profit, 0)}. That is an assumption inside the model, not a forecast.</p>`),
            behind(card('c4', `${call ? 'Call' : 'Put'} at ${num(K, 0)}`, '<div id="m"></div>', 'Different methods should agree closely.') + card('c8', 'Greeks', tiles(tile('Delta', num(G.delta, 3)), tile('Gamma', num(G.gamma, 6)), tile('Theta', num(G.theta), 'a day'), tile('Vega', num(G.vega), 'for each volatility point'), tile('Rho', num(G.rho), 'for each rate point'))) + card('', 'Volatility smile under the Heston model', '<div id="sm"></div>', 'Implied volatility by distance from today’s price, in standard deviations. An illustration, not fitted to market prices.'), 'See the calculations'));
          table('#m', [['Method', x => x[0], null, 'wrap'], ['Price', x => num(x[1])]], [['Black-Scholes', r.black_scholes], ['Binomial tree, European', r.tree], ['Binomial tree, American', r.american], [`Monte Carlo (±${num(r.mc_error)})`, r.monte_carlo]]);
          line($('#pay'), { x: s.grid, series: [{ name: 'At expiry', values: s.expiry_pnl, color: S[0] }, { name: 'Today', values: s.today_pnl, color: S[1] }], fmt: v => num(v, 0), xfmt: v => num(v, 0), zero: true, mark: g('spot'), height: 300 });
          line($('#sm'), { x: r.smile[0].x, series: r.smile.map((q, i) => ({ name: q.days + ' days', values: q.iv, color: S[i] })), fmt: v => pct(v), xfmt: v => v.toFixed(1) + 'σ' });
        };
        const pick = () => { $('#typ').hidden = $('#st').value !== 'single'; $('#about').textContent = ABOUT[$('#st').value]; };
        $('#st').onchange = () => { pick(); if (f.reportValidity()) run(); }; f.onsubmit = run; pick(); run();
      } };
  },

  async exchange() {
    const st = await api('status'), q = st.bench;
    return { stamps: '<span class="stamp">Simulated data</span>', html: `<div class="row"><button class="btn primary" id="new">Run another session</button></div><div id="bk"></div>${grid(card('c8', 'Cost of buying, by order size', '<div id="ex"><p class="note">Running 360 simulated purchases…</p></div>', 'Average price paid above the starting price, in ticks, over 30 invented markets. Splitting an order gives sellers time to return.'), card('c4', 'Engine speed', q ? tiles(tile('Orders matched', num(q.throughput_mops, 1) + 'M/s', `middle of ${q.runs} runs`), tile('Through a queue', num(q.spsc_pipeline_mops, 1) + 'M/s', 'two threads'), tile('Typical delay', q.latency_ns.p50 + ' ns', `about ${q.latency_ns.timer} ns is the timer`), tile('Slowest 1%', q.latency_ns.p99 + ' ns', 'or more')) : '<p>Run <code>python -m quantx build</code> to measure it.</p>', q ? `Matching only, on this computer, with no network or storage. ${pct(q.idle_share, 0)} of the operations change nothing.` : ''))}`,
      after(alive) {
        let seed = 1;
        const draw = async () => {
          let b; try { b = await api(`book?seed=${seed}`); } catch (e) { if (alive()) $('#bk').innerHTML = warn(esc(e.message)); return; }
          if (!alive()) return;
          const top = Math.max(...b.bids.concat(b.asks).map(x => x.qty)), s = b.stats, row = (x, c) => `<tr><td>${x.orders}</td><td>${num(x.price, 0)}</td><td><span class="bar" style="width:${x.qty / top * 100}%;background:var(--${c})"></span><span class="num">${x.qty}</span></td></tr>`;
          $('#bk').innerHTML = grid(card('c4', 'Order book', `<table class="ladder"><thead><tr><th>Orders</th><th>Price</th><th>Quantity</th></tr></thead><tbody>${[...b.asks].reverse().map(x => row(x, 'neg')).join('')}<tr><td colspan="3" class="l note">Sellers above, buyers below. Gap: ${b.asks[0].price - b.bids[0].price}</td></tr>${b.bids.map(x => row(x, 's1')).join('')}</tbody></table>`), card('c8', 'Middle price', `<div id="mid"></div><div style="margin-top:18px">${tiles(tile('Trades', num(s.trades, 0)), tile('Volume', num(s.volume, 0)), tile('Average price', num(s.vwap)), tile('Average spread', num(s.mean_spread), 'ticks'), tile('Buyers against sellers', spct(s.imbalance, 0), 'top five levels'), tile('Net buying', num(s.signed_flow, 0)))}</div>`));
          line($('#mid'), { x: b.mid.map(m => m[0]), series: [{ name: 'Middle price', values: b.mid.map(m => m[1]), color: S[0] }], fmt: v => num(v, 1), xfmt: v => num(v, 0) + 's' });
        };
        $('#new').onclick = async e => { e.target.disabled = true; seed++; await draw(); e.target.disabled = false; }; draw();
        api('book/execution').then(ex => {
          if (!alive()) return;
          const sizes = [...new Set(ex.map(e => e.size))], sl = [...new Set(ex.map(e => e.slices))], partial = ex.filter(e => e.filled < .999), se = Math.max(...ex.map(e => e.se));
          line($('#ex'), { x: sizes, series: sl.map((n, i) => ({ name: n === 1 ? 'All at once' : `${n} parts`, color: S[i], values: sizes.map(z => ex.find(e => e.size === z && e.slices === n).cost) })), fmt: v => num(v, 1), xfmt: v => num(v, 0), zero: true });
          $('#ex').insertAdjacentHTML('beforeend', `<p class="note">Results can be off by about ${num(se)} ticks, so small gaps are noise.${partial.map(e => ` At size ${e.size} sent ${e.slices === 1 ? 'at once' : `in ${e.slices} parts`}, only ${pct(e.filled, 0)} was bought, so its cost is understated.`).join('')}</p>`);
        }).catch(e => { if (alive()) $('#ex').innerHTML = `<p class="note">${esc(e.message)}</p>`; });
      } };
  },

  async sources() {
    const [[r, s], st] = await Promise.all([part('checks'), api('status')]), F = { missing: 'missing', impossible: 'impossible', duplicates: 'repeated', out_of_order: 'out of order', not_a_session: 'on a closed day', large_moves: 'large moves', volume_spikes: 'volume spikes', no_volume: 'without volume' };
    const seen = new Map(); for (const a of Object.values(r.sections).flatMap(x => x?.assessments ?? [])) for (const x of a.stamps) if (!seen.has(x.source) || seen.get(x.source).as_of < x.as_of) seen.set(x.source, x);
    for (const x of Object.values(r.sections.quotes ?? {}).flat()) if (x.stamp && (!seen.has(x.stamp.source) || seen.get(x.stamp.source).as_of < x.stamp.as_of)) seen.set(x.stamp.source, x.stamp);
    return { stamps: `${made(r)}<span class="stamp">Share prices to ${day(st.latest_bar)}</span>`,
      html: (Object.keys(r.errors).length ? warn(`Some research could not be updated: ${esc(Object.entries(r.errors).map(([k, v]) => `${k} (${v})`).join('; '))}`) : '') + grid(card('', 'Where today’s numbers came from', '<div id="src"></div>', 'Nothing here is live. The status shows how far behind each source can be.'), card('', 'What each market has behind it', '<div id="cv"></div>'),
        card('c5', 'Two exchanges compared', tiles(tile('Closes compared', s.compared, `on ${day(s.date)}`), tile('Middle gap', pct(s.median_gap, 2), 'NSE and BSE'), tile('Differ by over 1%', s.disagree.length), tile('Bars corrected', num(st.corrections, 0), 'against NSE’s own files')) + `<div id="x" style="margin-top:16px"></div>${s.notes.length ? `<ul>${s.notes.map(n => `<li>${esc(n)}</li>`).join('')}</ul>` : ''}`, 'Small gaps are normal: the exchanges close on different trades.'), card('c7', 'Delayed prices beside the official close', '<div id="y"></div>', esc(s.provider)),
        behind(card('', 'Price history', tiles(tile('Latest day', day(st.latest_bar)), tile('Shares on the list', st.members, `${st.symbols} with past members`), tile('Trading days', num(st.sessions, 0))) + `<p class="note" style="margin-top:14px">${esc(st.source)}. Downloaded ${brief(st.fetched_at)}. Fingerprint <code>${esc(st.fingerprint)}</code>.${st.failed.length ? ` Failed: ${esc(st.failed.join(', '))}.` : ''}</p>`) + card('c6', 'Unusual days, past year', '<div id="z"></div>', 'Large moves and volumes are often real. Missing or impossible prices are faults.') + card('c6', 'Unusual prices in the full history', '<div id="ql"></div>', 'Moves over 20% and gaps, listed for review.') + card('', 'Index closes corrected', '<div id="v"></div>', 'Closes the price vendor left out or got wrong. QuantX uses NSE’s value everywhere.') + card('', 'Data providers considered', '<div id="w"></div>', 'Checked on 24 December 2026.'), 'See every check and correction')),
      after() {
        table('#src', [['Source', x => esc(x.source), null, 'wrap'], ['Data time', x => brief(x.as_of), x => x.as_of, 'l'], ['Collected', x => brief(x.fetched_at), null, 'l'], ['Status', x => esc(cap(x.status)), null, 'l'], ['Delay', x => esc(x.delay), null, 'l wrap']], [...seen.values()], { filter: false });
        table('#cv', [['Market', x => esc(x.asset), null, 'wrap'], ['Prices', x => esc(x.prices), null, 'l wrap'], ['History', x => esc(x.history), null, 'l wrap'], ['Research', x => esc(x.research), null, 'l wrap'], ['Practice', x => esc(x.paper), null, 'l'], ['Real orders', x => esc(x.live_orders), null, 'l']], r.coverage);
        table('#x', [['Share', x => stockLink(x.symbol)], ['NSE', x => num(x.nse)], ['BSE', x => num(x.bse)], ['Gap', x => p2(x.gap)]], s.disagree, { none: 'None differ by more than 1%.' });
        table('#y', [['Share', x => stockLink(x.symbol)], ['Last', x => num(x.last)], ['Bid', x => num(x.bid)], ['Ask', x => num(x.ask)], ['Against close', x => x.gap == null ? 'No close' : p2(x.gap)], ['Traded', x => `${brief(x.traded_at)}<span class="n">${esc(x.status)}</span>`, null, 'l'], ['Usable', x => x.suspect ? 'No' : 'Yes', null, 'l']], s.quotes);
        table('#z', [['Share', x => stockLink(x.symbol), x => x.symbol], ['Found', x => Object.entries(F).filter(([k]) => x[k]).map(([k, v]) => `${x[k]} ${v}`).join(', '), null, 'l wrap']], s.faults, { none: 'Nothing unusual.' });
        table('#ql', [['Share', x => esc(x.symbol), x => x.symbol], ['Issue', x => cap(x.issue), x => x.issue, 'l'], ['Detail', x => esc(x.detail), null, 'l wrap']], st.quality);
        table('#v', [['Date', x => day(x.date), x => x.date], ['Index', x => esc(x.index), x => x.index, 'l'], ['Vendor', x => x.stored == null ? 'Missing' : num(x.stored)], ['NSE', x => x.official == null ? 'Could not check' : num(x.official)], ['Error', x => x.official == null || x.stored == null ? '–' : p2(x.stored / x.official - 1)]], s.index_fixes, { none: 'None.' });
        table('#w', [['Provider', x => esc(x.name), null, 'wrap'], ['Cost', x => esc(x.cost), null, 'l wrap'], ['Needs', x => esc(x.needs), null, 'l wrap'], ['Limits', x => esc(x.limits), null, 'l wrap'], ['History', x => esc(x.history), null, 'l wrap'], ['Streaming', x => esc(x.stream), null, 'l'], ['Covers', x => esc(x.covers), null, 'l wrap'], ['How checked', x => esc(x.checked), null, 'l wrap'], ['Status', x => esc(x.status), null, 'l wrap']], s.providers);
      } };
  },

  async audit() {
    const a = await api('audit?limit=150'), C = a.chain;
    return { lead: C.intact ? `${num(C.entries, 0)} ${C.entries === 1 ? 'entry' : 'entries'}, and the record is intact. Each is locked to the one before it, so a later change would show.` : 'The record has been altered. Do not rely on it.', stamps: C.head ? `<span class="stamp">Latest entry code <code>${esc(C.head.slice(0, 16))}</code></span>` : '',
      html: (C.intact ? '' : warn(`The record was altered at entry ${C.broken_at}.`, '', 'badbox')) + `<form class="row" id="f">${select('kd', 'Type', [['', 'All'], ...['DECISION', 'FILL', 'REJECT', 'KILL', 'RESET'].map(k => [k, cap(k.toLowerCase())])])}<label class="field">Share<input id="sy" placeholder="RELIANCE" autocomplete="off"></label><button class="btn primary">Filter</button><span class="note" id="msg" role="status"></span></form>` + grid(card('', 'Entries', '<div id="l"></div>', 'Newest first.')),
      after(alive) {
        const detail = x => esc(x.payload.action ? `${cap(x.payload.action.toLowerCase())}, ${words(x.payload.setup)}` : x.payload.side ? `${cap(x.payload.side.toLowerCase())} ${num(x.payload.qty, 0)} at ${num(x.payload.price)}` : x.payload.reason ?? '');
        const draw = rows => table('#l', [['Entry', x => num(x.seq, 0), x => x.seq], ['Date', x => day(x.date), x => x.date, 'l'], ['Type', x => cap(x.kind.toLowerCase()), x => x.kind, 'l'], ['Share', x => esc(x.payload.symbol ?? '–'), x => x.payload.symbol, 'l'], ['Detail', detail, null, 'l wrap']], rows, { none: 'No entries match.', pick: x => drawer((x.kind === 'DECISION' ? committee(x.payload) : `<h2>${cap(x.kind.toLowerCase())}</h2><pre>${esc(JSON.stringify(x.payload, null, 1))}</pre>`) + `<p class="note">Entry ${num(x.seq, 0)}, ${day(x.date)}. Code <code>${esc(x.hash.slice(0, 24))}</code></p>`) });
        draw(a.entries);
        $('#f').onsubmit = async e => { e.preventDefault(); $('#msg').textContent = 'Searching…'; try { const v = await api('audit?' + new URLSearchParams({ limit: 300, kind: $('#kd').value, symbol: $('#sy').value.trim().toUpperCase() })); if (!alive()) return; draw(v.entries); $('#msg').textContent = `${v.entries.length}${v.entries.length === 300 ? ' newest' : ''} shown`; } catch (x) { if (alive()) $('#msg').textContent = x.message; } };
      } };
  },

  async phone() {
    const p = await api('phone');
    if (!p.owner) return { lead: 'You are signed in from another device.', html: grid(`<section class="card">${empty('Settings are on the computer', 'Phone access can only be changed on the computer running QuantX.', '', 'phone')}</section>`) };
    return { title: `Phone access is ${p.on ? 'on' : 'off'}`,
      html: (p.moved ? warn('The Wi-Fi has changed. Turn phone access off and on to get the new address.') : '') + `<p id="say" class="down" role="alert" style="margin-top:14px"></p><div class="grid phone">${p.on ? card('c7', 'Open QuantX on your phone', `<ol><li>Connect the phone to the same Wi-Fi as this computer.</li><li>Type this address in the phone’s browser.<p class="address">${esc(p.address)}</p></li><li>Sign in with your password.</li></ol><button class="btn danger" id="off" style="margin-top:18px">Turn off phone access</button>`)
        : card('c7', p.password_set ? 'Ready to turn on' : 'Set it up in two steps', p.password_set ? '<p>Your password is saved. Turn access on, then open the address on your phone.</p><button class="btn primary" id="on" style="margin-top:16px">Turn on phone access</button>' : '<ol><li>Choose a password below. Access turns on when you save it.</li><li>Type the address you are given into your phone’s browser.</li></ol>')}
        ${card('c5', 'Good to know', '<ul class="list"><li>This computer must stay on, with QuantX open.</li><li>Access turns off by itself when QuantX closes.</li><li>Use it only on Wi-Fi you trust. The link is not encrypted.</li><li>Shared and public Wi-Fi often stops devices from reaching each other.</li></ul>')}
        ${card('', p.password_set ? 'Change the password' : 'Choose a password', `<form class="row" id="f" style="margin:0"><label class="field">New password<input type="password" name="a" minlength="10" maxlength="200" autocomplete="new-password" required></label><label class="field">Type it again<input type="password" name="b" autocomplete="new-password" required></label><button class="btn ${p.password_set ? '' : 'primary'}">${p.password_set ? 'Change password' : 'Save and turn on'}</button></form>`, `At least 10 characters, and one you use nowhere else.${p.password_set ? ' Changing it signs out every phone.' : ''}`)}</div>`,
      after() {
        const send = async (body, done) => { const b = $$('main .phone .btn'); b.forEach(x => x.disabled = true); $('#say').textContent = ''; try { await api('phone', body); document.dispatchEvent(new Event('quantx:refresh')); toast(done); } catch (e) { $('#say').textContent = e.message; b.forEach(x => x.disabled = false); } };
        if ($('#on')) $('#on').onclick = () => send({ on: true }, 'Phone access is on.'); if ($('#off')) $('#off').onclick = () => send({ on: false }, 'Phone access is off.');
        $('#f').onsubmit = e => { e.preventDefault(); const f = e.target; if (f.a.value !== f.b.value) { $('#say').textContent = 'The two passwords are different.'; return; } send({ on: p.on || !p.password_set, password: f.a.value }, p.password_set ? 'The password is changed. Every phone must sign in again.' : 'The password is saved and phone access is on.'); };
      } };
  },

  async settings() {
    const [st, r] = await Promise.all([api('status').catch(() => null), api('report').catch(() => null)]), P = r?.sections.checks?.providers ?? [], uni = store.get('universe') === 'nifty50' ? 'nifty50' : 'nifty200';
    const radio = (n, now, opts) => opts.map(([v, t, d]) => `<label class="opt"><input type="radio" name="${n}" value="${v}" ${v === now ? 'checked' : ''}><span>${t}${d ? `<span class="n">${d}</span>` : ''}</span></label>`).join('');
    return { html: `<div class="grid">${card('c6', 'Appearance', `<fieldset><legend class="sr">Theme</legend>${radio('look', theme.choice, [['system', 'Follow this device', 'Changes with the light or dark setting of your computer or phone.'], ['light', 'Light'], ['dark', 'Dark']])}</fieldset>`, 'Saved in this browser.')}
      ${card('c6', 'Stock list', `<fieldset><legend class="sr">Stock list</legend>${radio('list', uni, [['nifty200', 'NIFTY 200', '200 large companies. Used by the daily research.'], ['nifty50', 'NIFTY 50', 'The 50 largest. It has its own practice account.']])}</fieldset>`, 'Used on Market overview, Market patterns, Strategy research, Risk monitor, Practice account and Audit logs.')}
      ${card('c6', 'Market data', `${tiles(tile('Prices to', st ? day(st.latest_bar) : 'No data'), tile('Downloaded', st ? brief(st.fetched_at) : '–'), tile('Research made', r ? brief(r.generated_at) : 'Not yet'))}<div class="row"><button class="btn primary" data-update>${icon('refresh')}Update data</button><span class="note" data-updating role="status"></span></div>`, 'An update downloads prices, tests the strategies again and writes new research. It takes a few minutes.')}
      ${card('c6', 'Connections', '<div id="cn"></div>', 'QuantX is not connected to a broker. Prices are delayed or end of day, and real orders are switched off.')}
      ${card('c6', 'What is stored', `<dl class="facts"><dt>On the computer</dt><dd>Market data, research, forecasts, practice accounts and your holdings file.</dd><dt>In this browser</dt><dd>Theme, stock list, menu state and whether you have seen the guide.</dd><dt>Sent to QuantX’s makers</dt><dd>Nothing.</dd></dl><p style="margin-top:12px"><a href="/privacy.html">Read the privacy policy</a></p>`)}
      ${card('c6', 'Reset this browser', '<p>Clears the choices saved in this browser and shows the welcome guide again. Your research, holdings and practice account stay as they are.</p><button class="btn" id="clear" style="margin-top:16px">Clear saved choices</button>')}</div>`,
      after() {
        $$('[name=look]').forEach(x => x.onchange = () => theme.choose(x.value === 'system' ? null : x.value));
        $$('[name=list]').forEach(x => x.onchange = () => { state.uni = x.value; store.set('universe', x.value); toast(`Showing ${x.value === 'nifty50' ? 'the NIFTY 50' : 'the NIFTY 200'}.`); });
        $('#clear').onclick = async () => { if (await sure('Clear saved choices?', 'QuantX goes back to its first settings in this browser.', 'Clear choices')) { store.clear(); location.hash = ''; location.reload(); } };
        table('#cn', [['Service', x => esc(x.name), null, 'wrap'], ['Status', x => esc(x.status), null, 'l wrap']], P, { none: 'The connection list appears after the first data update.', filter: false });
        const sync = e => { const x = $(`[name=look][value=${theme.choice}]`); if (x) x.checked = true; else removeEventListener('quantx:theme', sync); }; addEventListener('quantx:theme', sync);
        document.dispatchEvent(new Event('quantx:follow'));
      } };
  },

  async stock(sym) {
    const get = p => api(p, undefined, 'nifty200').catch(() => null), [m, n, sc, r] = await Promise.all([get('market'), names(), get('scanner'), api('report').catch(() => null)]), x = m?.stocks.find(s => s.symbol === sym), s = r?.sections ?? {};
    if (!x) return { title: esc(sym || 'Share'), lead: 'No price for this share.', html: grid(`<section class="card">${empty('Not covered', m ? `QuantX has no price for this share on ${day(m.date)}. It may be outside the NIFTY 200, or missing from the latest download.` : 'Market data could not be read.', `<button class="btn" data-search>${icon('search')}Search again</button>`, 'search')}</section>`) };
    const c = s.companies?.companies.find(c => c.symbol === sym), as = (s.companies?.assessments ?? []).concat(s.portfolio?.assessments ?? []).filter(a => a.instrument === sym), pat = (sc?.opportunities ?? []).filter(o => o.symbol === sym), av = sc?.avoid.find(a => a.symbol === sym), ev = (s.events?.recent ?? []).filter(e => e.symbol === sym), cal = (s.events?.calendar ?? []).filter(e => e.symbol === sym && e.date >= today()), op = s.options?.rows.find(o => o.symbol === sym), news = (s.news?.items ?? []).filter(i => i.symbols?.includes(sym)), sector = m.sectors.find(q => q.sector === x.sector);
    return { title: esc(n[sym] ?? sym), lead: `${esc(sym)}, ${esc(x.sector)}.`, stamps: `<span class="stamp">Close of ${day(m.date)}</span>${r ? made(r) : ''}`,
      html: grid(card('', '', tiles(tile('Close', '₹' + num(x.close)), tile('Day', col(x.ret, p2)), tile('Month', col(x.month), sector ? `sector ${spct(sector.month)}` : ''), tile('Year', col(x.year), sector ? `sector ${spct(sector.year)}` : ''), x.volume_ratio == null ? '' : tile('Volume', num(x.volume_ratio, 1) + '×', 'of usual')))) + (as.length ? board(as, { heading: 'Research verdict' }) : grid(`<section class="card">${empty('No verdict on this share', 'QuantX names only the strongest and weakest companies in its screen. Having no verdict is not a signal either way.', '', 'No trade')}</section>`))
        + grid(c ? card('c7', 'Company accounts', tiles(tile('ROE', pct(c.roe, 0)), tile('Profit growth', pct(c.profit_growth, 0), 'a year'), tile('Debt/equity', num(c.debt_equity, 1)), tile('P/E', num(c.pe, 0)), tile('Quality rank', pct(c.quality, 0), 'within its sector'), tile('Price rank', pct(c.value, 0), 'higher is cheaper')) + (c.flags.length ? `<h2 style="margin:20px 0 6px">Concerns</h2><ul>${c.flags.map(f => `<li>${esc(f)}</li>`).join('')}</ul>` : ''), `Year ended ${day(c.year_end)}.`) : card('c7', 'Company accounts', '<p class="note">Not enough yearly accounts to compare.</p>'),
          card('c5', 'Trade patterns', `${pat.length ? pat.map((o, i) => `<p style="margin-bottom:12px"><b>${cap(o.setup)}</b>, research score ${num(o.score, 0)} of 100 <button class="btn small" data-pat="${i}">For and against</button></p>`).join('') : '<p>No pattern on the latest day.</p>'}${av ? `<p class="warn" style="margin-top:10px">Warning: ${esc(av.reasons.join('; '))}.</p>` : ''}`),
          card('c7', 'News and events', ev.length || cal.length || news.length ? `<ul class="list">${cal.map(e => `<li>${esc(e.purpose)}<span class="n">Board meeting, ${day(e.date)}</span></li>`).join('')}${ev.map(e => `<li>${ext(e.link, e.text.slice(0, 140))}<span class="n">${esc(e.kind)} · ${brief(e.time)} · moved ${spct(e.reaction)} against the average share</span></li>`).join('')}${news.map(i => `<li>${headline(i)}</li>`).join('')}</ul>` : '<p class="note">Nothing collected in the last five sessions.</p>'),
          card('c5', 'Options', op ? tiles(tile('Implied volatility', pct(op.atm_iv), `expiry ${day(op.expiry)}`), tile('Realised volatility', pct(op.realised))) : '<p class="note">No option data for this share.</p>')) + '<p style="margin-top:24px"><span class="soon">Upcoming</span> Price charts for single shares.</p>',
      after() { $$('[data-pat]').forEach(b => b.onclick = () => patternDetail(pat[+b.dataset.pat])); } };
  },
};

function scorecard(host, rows) { table(host, [['Model', x => esc(x.model)], ['Sessions', x => x.horizon], ['Scored', x => x.scored], ['Waiting', x => x.waiting], ['Right', x => x.scored ? pct(x.hit_rate) : 'Too early'], ['Better than usual rate', x => x.scored ? spct(x.skill) : 'Too early']], rows, { filter: false }); }
function growth(host, p) {
  if (p.curve.dates.length > 1) line(host, { x: p.curve.dates, series: [{ name: 'Practice account', values: p.curve.equity, color: S[0] }, { name: 'All stocks equally', values: p.curve.benchmark, color: S[1] }, { name: 'Cash', values: p.curve.cash, color: S[2], dash: true }], fmt: (v, d) => num(v, d), xfmt: day });
  else host.innerHTML = '<p class="note">Run a day to start the chart.</p>';
}
