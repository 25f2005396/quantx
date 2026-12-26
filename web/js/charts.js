// Small SVG charts: one y-axis, hairline grid, crosshair tooltip, and a data table for each.
const NS = 'http://www.w3.org/2000/svg';
export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const tip = document.getElementById('tip');
export function showTip(e, html) {
  tip.innerHTML = html; tip.hidden = false;
  const r = tip.getBoundingClientRect();
  tip.style.left = Math.max(4, e.clientX + 14 + r.width > innerWidth ? e.clientX - r.width - 14 : e.clientX + 14) + 'px';
  tip.style.top = Math.max(4, Math.min(e.clientY + 14, innerHeight - r.height - 4)) + 'px';
}
export const hideTip = () => { tip.hidden = true; };
const el = (n, a, parent, text) => { const x = document.createElementNS(NS, n); for (const k in a) x.setAttribute(k, a[k]); if (text != null) x.textContent = text; parent?.append(x); return x; };
function ticks(lo, hi, n = 4) {
  const raw = (hi - lo) / n, p = 10 ** Math.floor(Math.log10(raw)), s = [1, 2, 2.5, 5, 10].find(k => k * p >= raw) * p, out = [];
  for (let v = Math.ceil(lo / s) * s; v <= hi + s * 1e-6; v += s) out.push(Math.abs(v) < s * 1e-9 ? 0 : v);
  return out;
}
const watch = new ResizeObserver(es => es.forEach(e => e.target._draw?.()));

// x: labels or numbers. series: [{name, values, color, dash}]. fmt formats y; xfmt formats x.
export function line(host, { x, series, fmt, xfmt = String, height = 260, zero = false, area = false, mark = null, label = '' }) {
  const numeric = typeof x[0] === 'number';
  host.innerHTML = (series.length > 1 ? `<div class="legend">${series.map(s => `<span><i style="background:${s.color}"></i>${esc(s.name)}</span>`).join('')}</div>` : '') +
    `<div class="plot"></div><details><summary>Show data</summary><div class="scroll tall"></div></details>`;
  // What the picture shows, for people who cannot see it. The full figures are under "Show data".
  const said = 'Line chart. ' + series.map(s => { const at = s.values.map((v, i) => v == null ? -1 : i).filter(i => i >= 0), v = at.map(i => s.values[i]); return v.length ? `${s.name}: ${fmt(v[0])} at ${xfmt(x[at[0]])}, ${fmt(v.at(-1))} at ${xfmt(x[at.at(-1)])}, lowest ${fmt(Math.min(...v))}, highest ${fmt(Math.max(...v))}.` : `${s.name}: no data.`; }).join(' ');
  const plot = host.querySelector('.plot'), det = host.querySelector('details');
  det.ontoggle = () => {
    const step = Math.ceil(x.length / 200);
    det.lastElementChild.innerHTML = `<table><thead><tr><th scope="col">Point</th>${series.map(s => `<th scope="col">${esc(s.name)}</th>`).join('')}</tr></thead><tbody>` +
      x.map((v, i) => i % step ? '' : `<tr><td>${esc(xfmt(v))}</td>${series.map(s => `<td>${s.values[i] == null ? '–' : esc(fmt(s.values[i]))}</td>`).join('')}</tr>`).join('') + '</tbody></table>';
  };
  plot._draw = () => {
    const W = plot.clientWidth; if (!W) return;
    const vals = series.flatMap(s => s.values).filter(v => v != null);
    let lo = Math.min(...vals), hi = Math.max(...vals);
    if (zero) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
    if (hi === lo) hi = lo + 1;
    const pad = (hi - lo) * .05; hi += zero && hi === 0 ? 0 : pad; lo -= zero && lo === 0 ? 0 : pad;
    // A small range needs more decimals, or every line on the axis reads the same.
    const ys = ticks(lo, hi); let deep; for (const d of [3, 4, 5, 6]) { if (new Set(ys.map(v => fmt(v, deep))).size === ys.length) break; deep = d; }
    const L = 12 + 7.3 * Math.max(...ys.map(v => fmt(v, deep).length)), R = 12, T = 8, B = 24;
    const x0 = numeric ? Math.min(...x) : 0, x1 = numeric ? Math.max(...x) : x.length - 1;
    const X = i => L + ((numeric ? x[i] : i) - x0) / (x1 - x0 || 1) * (W - L - R), Y = v => T + (hi - v) / (hi - lo) * (height - T - B);
    plot.innerHTML = '';
    const svg = el('svg', { height, role: 'img', 'aria-label': label || said }, plot);
    for (const v of ys) { el('line', { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: 'var(--line)' }, svg); el('text', { x: L - 6, y: Y(v) + 4, 'text-anchor': 'end' }, svg, fmt(v, deep)); }
    const n = Math.max(2, Math.min(7, numeric ? 7 : x.length, Math.floor(W / 130)));
    if (numeric) for (const v of ticks(x0, x1, n)) el('text', { x: L + (v - x0) / (x1 - x0) * (W - L - R), y: height - 6, 'text-anchor': 'middle' }, svg, xfmt(v));
    else for (let k = 0; k < n; k++) { const i = Math.round(k * (x.length - 1) / (n - 1)); el('text', { x: X(i), y: height - 6, 'text-anchor': k === 0 ? 'start' : k === n - 1 ? 'end' : 'middle' }, svg, xfmt(x[i])); }
    if (mark != null && mark >= x0 && mark <= x1) { const m = L + (mark - x0) / (x1 - x0) * (W - L - R); el('line', { x1: m, x2: m, y1: T, y2: height - B, stroke: 'var(--ink2)', 'stroke-dasharray': '6 4', 'stroke-width': 1.5 }, svg); }
    for (const s of series) {
      let d = '', on = false, a = -1, b = 0;
      s.values.forEach((v, i) => { if (v == null) { on = false; return; } if (a < 0) a = i; b = i; d += `${on ? 'L' : 'M'}${X(i).toFixed(1)},${Y(v).toFixed(1)}`; on = true; });
      if (area) el('path', { d: `${d}L${X(b)},${Y(0)}L${X(a)},${Y(0)}Z`, fill: s.color, opacity: .1 }, svg);
      el('path', { d, fill: 'none', stroke: s.color, 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round', ...(s.dash ? { 'stroke-dasharray': '6 4' } : {}) }, svg);
    }
    const cross = el('line', { y1: T, y2: height - B, stroke: 'var(--ink2)', visibility: 'hidden' }, svg);
    const dots = series.map(s => el('circle', { r: 4, fill: s.color, stroke: 'var(--surface)', 'stroke-width': 2, visibility: 'hidden' }, svg));
    svg.onpointermove = e => {
      const px = e.clientX - svg.getBoundingClientRect().left;
      let i = Math.round((px - L) / (W - L - R) * (x.length - 1));
      if (numeric) i = x.reduce((m, _, k) => Math.abs(X(k) - px) < Math.abs(X(m) - px) ? k : m, 0);
      i = Math.max(0, Math.min(x.length - 1, i));
      cross.setAttribute('x1', X(i)); cross.setAttribute('x2', X(i)); cross.setAttribute('visibility', 'visible');
      series.forEach((s, k) => { const v = s.values[i]; dots[k].setAttribute('visibility', v == null ? 'hidden' : 'visible'); if (v != null) { dots[k].setAttribute('cx', X(i)); dots[k].setAttribute('cy', Y(v)); } });
      showTip(e, `<b>${esc(xfmt(x[i]))}</b>` + series.map(s => `<br><i style="background:${s.color}"></i>${esc(s.name)} ${s.values[i] == null ? '–' : esc(fmt(s.values[i]))}`).join(''));
    };
    svg.onpointerleave = () => { hideTip(); cross.setAttribute('visibility', 'hidden'); dots.forEach(d => d.setAttribute('visibility', 'hidden')); };
  };
  watch.observe(plot); plot._draw();
}

// Horizontal bars from a shared zero line. rows: [{label, value, note}]. Sign picks the colour.
export function bars(host, rows, fmt, { signed = true } = {}) {
  host.innerHTML = '<div class="plot"></div>';
  const plot = host.firstChild, H = 26, lab = 7.3 * Math.max(...rows.map(r => r.label.length)) + 12;
  plot._draw = () => {
    const W = plot.clientWidth; if (!W) return;
    const lo = Math.min(0, ...rows.map(r => r.value)), hi = Math.max(0, ...rows.map(r => r.value)), gut = 60;
    // On a phone each name goes on its own line above its bar.
    const own = W < 460 ? 20 : 0, step = H + own, L = (own ? 0 : lab) + (lo < 0 ? gut : 0), X = v => L + (v - lo) / (hi - lo || 1) * (W - L - gut);
    plot.innerHTML = '';
    const svg = el('svg', { height: rows.length * step, role: 'img', 'aria-label': rows.map(r => `${r.label} ${fmt(r.value)}`).join('; ') }, plot);
    rows.forEach((r, i) => {
      const top = i * step, y = top + own, a = X(0), b = X(r.value), neg = r.value < 0;
      const g = el('g', {}, svg);
      el('rect', { x: 0, y: top, width: W, height: step, fill: 'transparent' }, g);
      el('text', { x: 0, y: top + 17 }, g, r.label).style.fill = 'var(--ink)';
      el('rect', { x: Math.min(a, b), y: y + 6, width: Math.abs(b - a), height: 14, fill: signed && neg ? 'var(--neg)' : 'var(--s1)' }, g);
      el('text', { x: neg ? b - 6 : b + 6, y: y + 17, 'text-anchor': neg ? 'end' : 'start' }, g, fmt(r.value));
      if (r.note) { g.onpointermove = e => showTip(e, `<b>${esc(r.label)}</b><br>${esc(r.note)}`); g.onpointerleave = hideTip; }
    });
    el('line', { x1: X(0), x2: X(0), y1: 0, y2: rows.length * step, stroke: 'var(--ink2)' }, svg);
  };
  watch.observe(plot); plot._draw();
}
