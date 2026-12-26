// Runs before the page paints, so the chosen theme never flashes. With nothing chosen, QuantX follows the system.
(() => {
  const root = document.documentElement, dark = matchMedia('(prefers-color-scheme: dark)');
  const read = () => { try { const t = localStorage.getItem('theme'); return t === 'dark' || t === 'light' ? t : null; } catch { return null; } };
  const paint = () => {
    const t = read() ?? root.dataset.unsaved ?? (dark.matches ? 'dark' : 'light');
    root.dataset.theme = t;
    document.querySelector('meta[name=theme-color]')?.setAttribute('content', t === 'dark' ? '#131413' : '#dfe0dc');
    dispatchEvent(new CustomEvent('quantx:theme', { detail: t }));
  };
  const choose = t => {
    delete root.dataset.unsaved;
    try { t ? localStorage.setItem('theme', t) : localStorage.removeItem('theme'); } catch { if (t) root.dataset.unsaved = t; }
    paint();
  };
  window.theme = { get now() { return root.dataset.theme; }, get choice() { return read() ?? 'system'; }, choose, toggle: () => choose(root.dataset.theme === 'dark' ? 'light' : 'dark') };
  dark.addEventListener('change', paint);
  addEventListener('storage', e => { if (e.key === 'theme' || e.key === null) paint(); });   // another tab changed it
  addEventListener('pageshow', e => { if (e.persisted) paint(); });                          // the Back button
  paint();
})();
