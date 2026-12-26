// The header and footer shared by the public pages.
import { icon, mark } from './icons.js';
const $ = s => document.querySelector(s);
document.querySelectorAll('.logo').forEach(a => { a.innerHTML = `${mark}<span>QuantX <small>AI</small></span>`; a.setAttribute('aria-label', 'QuantX AI, homepage'); });
$('#year').textContent = new Date().getFullYear();

const face = () => { const dark = theme.now === 'dark', b = $('#theme'), text = `Switch to ${dark ? 'light' : 'dark'} mode`; b.innerHTML = icon(dark ? 'sun' : 'moon'); b.title = text; b.setAttribute('aria-label', text); };
$('#theme').onclick = theme.toggle; addEventListener('quantx:theme', face); face();

const menu = $('#menu'), links = $('#links');
const open = on => { links.classList.toggle('open', on); menu.innerHTML = icon(on ? 'close' : 'menu'); menu.setAttribute('aria-expanded', on); menu.setAttribute('aria-label', on ? 'Close menu' : 'Open menu'); };
open(false);
menu.onclick = () => { const on = menu.getAttribute('aria-expanded') !== 'true'; open(on); if (on) links.querySelector('a').focus(); };
links.addEventListener('focusout', e => { if (e.relatedTarget && !e.relatedTarget.closest('.bar')) open(false); });
links.onclick = () => open(false);
addEventListener('keydown', e => { if (e.key === 'Escape' && links.classList.contains('open')) { open(false); menu.focus(); } });
document.addEventListener('click', e => { if (!e.target.closest('.bar')) open(false); });
