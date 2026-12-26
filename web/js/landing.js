// Fills the landing page with figures from the stored research. The page's words are in index.html, so they show without this file.
import './site.js';
import { api, esc, $, $$, num, spct, pct, day, tally } from './core.js';

// Bookmarks from before the landing page existed still open the right page.
const old = location.hash.slice(1);
if (old && !document.getElementById(old) && !old.startsWith('%')) location.replace('/app.html#' + old);

// The menu marks the section being read.
const spy = new IntersectionObserver(es => es.forEach(e => { const a = $(`#links a[href="/#${e.target.id}"]`); e.isIntersecting ? a.setAttribute('aria-current', 'location') : a.removeAttribute('aria-current'); }), { rootMargin: '-45% 0px -54% 0px' });
$$('#capabilities, #how, #trust').forEach(s => spy.observe(s));

const stamp = s => `${day(s)}, ${new Date(s).toLocaleTimeString('en-GB', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit' })} IST`;
const short = s => new Date(s + 'T00:00Z').toLocaleDateString('en-GB', { timeZone: 'UTC', month: 'short', year: '2-digit' });
const get = p => api(p, undefined, 'nifty200').catch(() => null);
const all = ['market', 'report', 'status', 'research'].map(get);

// The price panel. Lengths are counted in trading days, because that is what the stored series holds.
function chart(host, { dates, index, sma200 }) {
  const box = $('.plotbox', host), read = $('.read', host), total = dates.length;
  let n = Math.min(250, total), at = null, X, Y, from;
  const draw = () => {
    from = total - n;
    const W = box.clientWidth, H = box.clientHeight, R = 66, T = 14, B = 28, v = index.slice(from), a = sma200.slice(from), d = dates.slice(from), known = [...v, ...a].filter(x => x != null);
    if (!W) return;
    let lo = Math.min(...known), hi = Math.max(...known); const pad = (hi - lo) * .06; lo -= pad; hi += pad;
    X = i => i / (n - 1) * (W - R - 5); Y = x => T + (hi - x) / (hi - lo) * (H - T - B);
    const raw = (hi - lo) / 7, p = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].find(k => k * p >= raw) * p, last = Y(v.at(-1));
    let g = '';
    for (let y = Math.ceil(lo / step) * step; y <= hi; y += step) g += `<line x1="0" x2="${W - R}" y1="${Y(y)}" y2="${Y(y)}" stroke="var(--line)"/>${Math.abs(Y(y) - last) > 17 ? `<text x="${W - R + 8}" y="${Y(y) + 4}">${num(y, 0)}</text>` : ''}`;
    const months = d.map((s, i) => i && s.slice(0, 7) !== d[i - 1].slice(0, 7) ? i : 0).filter(Boolean), skip = Math.ceil(months.length * 72 / (W - R));
    for (const i of months.filter((_, k) => k % skip === 0)) if (X(i) > 26 && X(i) < W - R - 26) g += `<line x1="${X(i)}" x2="${X(i)}" y1="${T}" y2="${H - B + 6}" stroke="var(--line)"/><text x="${X(i)}" y="${H - 7}" text-anchor="middle">${short(d[i])}</text>`;
    const path = z => { let on = false; return z.map((x, i) => { if (x == null) { on = false; return ''; } const s = `${on ? 'L' : 'M'}${X(i).toFixed(1)},${Y(x).toFixed(1)}`; on = true; return s; }).join(''); };
    $('svg', box).innerHTML = `${g}<line x1="0" x2="${W - R}" y1="${H - B}" y2="${H - B}" stroke="var(--line2)"/><path d="${path(a)}" fill="none" stroke="var(--average)" stroke-width="2.4" stroke-dasharray="7 4"/><path d="${path(v)}" fill="none" stroke="var(--price)" stroke-width="2.2" stroke-linejoin="round"/>
      <circle cx="${X(n - 1)}" cy="${last}" r="3.5" fill="var(--price)"/><g class="mark"><rect x="${W - R + 3}" y="${last - 10}" width="${R - 4}" height="20" fill="var(--price)"/><text x="${W - R + 8}" y="${last + 4}">${num(v.at(-1), 0)}</text></g>
      <g class="cross" visibility="hidden"><line y1="${T}" y2="${H - B}" stroke="var(--ink2)" stroke-dasharray="3 3"/><circle r="4" fill="var(--surface)" stroke="var(--price)" stroke-width="2"/><circle r="3.5" fill="var(--surface)" stroke="var(--average)" stroke-width="2"/></g>`;
    const move = v.at(-1) / v[0] - 1;
    $('.side', host).innerHTML = `<b class="${move < 0 ? 'down' : 'up'}">${spct(move)}</b><span>${day(d[0])} to</span> <span>${day(d.at(-1))}</span>`;
    $$('.span button', host).forEach(b => b.setAttribute('aria-pressed', +b.dataset.n === n));
    box.setAttribute('aria-valuemax', n); if (at == null) say(n - 1); else show(at);
  };
  const say = i => { const k = from + i; box.setAttribute('aria-valuenow', i + 1); box.setAttribute('aria-valuetext', `${day(dates[k])}: close ${num(index[k])}, 200-day average ${num(sma200[k])}`); };
  const show = i => {
    at = Math.max(0, Math.min(n - 1, i)); const k = from + at, c = $('.cross', box), [l, p, a] = c.children, x = X(at); say(at);
    l.setAttribute('x1', x); l.setAttribute('x2', x); p.setAttribute('cx', x); p.setAttribute('cy', Y(index[k])); a.setAttribute('cx', x); a.setAttribute('cy', Y(sma200[k] ?? index[k])); a.setAttribute('visibility', sma200[k] == null ? 'hidden' : 'inherit'); c.setAttribute('visibility', 'visible');
    read.innerHTML = `${day(dates[k])}<div><span>Close</span>${num(index[k])}</div><div><span>200-day avg</span>${num(sma200[k])}</div>`; read.hidden = false;
    const w = read.offsetWidth; read.style.left = `${x + 14 + w > box.clientWidth ? Math.max(0, x - w - 14) : x + 14}px`;
  };
  const hide = () => { at = null; read.hidden = true; $('.cross', box)?.setAttribute('visibility', 'hidden'); say(n - 1); };
  const point = e => show(Math.round((e.clientX - box.getBoundingClientRect().left) / X(1)));
  box.onpointermove = point; box.onpointerdown = point; box.onpointerleave = () => { if (document.activeElement !== box) hide(); };
  box.onfocus = () => { if (at == null) show(n - 1); }; box.onblur = hide;
  box.onkeydown = e => { const now = at ?? n - 1, to = { ArrowLeft: now - 1, ArrowDown: now - 1, ArrowRight: now + 1, ArrowUp: now + 1, PageDown: now - 20, PageUp: now + 20, Home: 0, End: n - 1 }[e.key]; if (e.key === 'Escape') hide(); if (to == null) return; e.preventDefault(); show(to); };
  $$('.span button', host).forEach(b => b.onclick = () => { n = +b.dataset.n; at = null; read.hidden = true; draw(); });
  new ResizeObserver(draw).observe(box);
}

const [m, r, s, q] = await Promise.all(all), panel = $('#panel');
if (m) {
  const c = m.chart, spans = [...[60, 125, 250].filter(x => x < c.dates.length), c.dates.length];
  const n = r && tally(Object.values(r.sections).flatMap(x => x?.assessments ?? [])).filter(([k, v]) => v || ['Buy', 'Watch', 'Avoid', 'No trade'].includes(k)), sum = n?.reduce((t, x) => t + x[1], 0), cls = k => 'v-' + (k === 'No trade' ? 'none' : k.toLowerCase());
  panel.innerHTML = `<div class="ph"><div><h2>NIFTY 200</h2><div class="last">${num(c.index.at(-1))}</div></div><div class="side"></div></div>
    <div class="pbar"><div class="keys"><span><i></i>Closing price</span><span class="avg"><i></i>200-day average</span></div><div class="span" role="group" aria-label="Trading days shown"><span>Trading days</span>${spans.map(x => `<button type="button" data-n="${x}">${x}</button>`).join('')}</div></div>
    <div class="plotbox" tabindex="0" role="slider" aria-label="NIFTY 200 closing price by date. Use the arrow keys to read each day." aria-valuemin="1"><svg aria-hidden="true"></svg><div class="read" hidden></div></div>
    ${n ? `<div class="verdicts"><h3>Verdicts <span>${sum} total</span></h3><div class="seg" aria-hidden="true">${n.filter(x => x[1]).map(([k, v]) => `<i class="${cls(k)}" style="flex-grow:${v}"></i>`).join('')}</div><dl class="vkey">${n.map(([k, v]) => `<div class="${cls(k)}"><dt>${k}</dt><dd>${v}</dd></div>`).join('')}</dl></div>` : ''}
    <figcaption><p>Real closing prices, with the 200-day average in orange.${n ? ` Verdicts from the research of ${stamp(r.generated_at)}.` : ''}</p><p>End of day, close of ${day(c.dates.at(-1))}.${s?.source ? ` Source: ${esc(s.source.split(';')[0])}.` : ''}</p></figcaption>`;
  chart(panel, c);
} else panel.innerHTML = '<div class="load">Market history is not available on this device. Open the dashboard to sign in or to run the first data update.</div>';

const F = r?.sections.forecasts, add = (id, text) => { $(id).append(' ' + text); };
if (r) add('#d-sources', `The latest research was made ${stamp(r.generated_at)}.`);
if (s) $('#d-delay').textContent = `Quotes are delayed and share prices are end of day, currently to ${day(s.latest_bar)}. Nothing is labelled live.`;
if (F && !F.index.some(i => i.grades.some(g => g.trusted)) && !F.shares.trusted) add('#d-limits', 'So far no model here has beaten simply quoting the usual rate.');
if (F && q && s) {
  const f = F.shares, ok = q.strategies.filter(x => x.accepted).length, all = q.strategies.length, marks = Math.ceil(s.sessions / 25);
  $('#proof').innerHTML = `<div><b>${ok} of ${all}</b><div class="vis"><div class="five" aria-hidden="true">${q.strategies.map((_, i) => `<i${i < ok ? ' class="on"' : ''}></i>`).join('')}</div><small>One box per strategy. Filled means passed.</small></div><p>trading strategies have passed every test so far on the NIFTY 200.</p></div>
    <div><b>${pct(f.hit_rate)}</b><div class="vis"><div class="scale" aria-hidden="true"><i style="left:0"></i><i style="left:50%"></i><i style="left:100%"></i><i class="at" style="left:${f.hit_rate * 100}%"></i></div><small class="ends"><span>0%</span><span>50% coin toss</span><span>100%</span></small></div><p>of ${num(f.forecasts, 0)} share forecasts were right. A coin toss would give 50%.${f.trusted ? '' : ' The model has no influence on verdicts.'}</p></div>
    <div><b>${num(s.sessions, 0)}</b><div class="vis"><svg class="ticks" viewBox="0 0 ${marks * 4} 34" preserveAspectRatio="none" aria-hidden="true">${Array.from({ length: marks }, (_, i) => `<path d="M${i * 4 + 1},${i % 10 ? 14 : 0}V34" stroke="var(--${i % 10 ? 'muted' : 'ink2'})" vector-effect="non-scaling-stroke"/>`).join('')}</svg><small>One mark for every 25 trading days.</small></div><p>trading days of history, checked against the National Stock Exchange’s own files.</p></div>`;
} else $('#proof').hidden = true;
