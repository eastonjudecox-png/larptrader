// Caches the app shell so MT5 opens instantly and offline. Price APIs are never cached.
const V = 'larptrader-shell-v10';
const SHELL = ['./', './index.html', './engine.js', './config.js', './lwc.js', './manifest.webmanifest', './apple-touch-icon-v2.png', './icon-192-v2.png', './icon-512-v2.png', './icon-512-maskable-v2.png', './favicon-32-v2.png', './favicon-16-v2.png', './fonts/pt-sans-narrow-latin-400.woff2', './fonts/pt-sans-narrow-latin-700.woff2'];
self.addEventListener('install', e => { e.waitUntil(caches.open(V).then(c => c.addAll(SHELL)).then(() => self.skipWaiting())); });
self.addEventListener('activate', e => { e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== V).map(k => caches.delete(k)))).then(() => self.clients.claim())); });
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin) return;
  const isIcon = /\.(png|ico|webmanifest)$/.test(u.pathname);
  if (isIcon) {
    // network-first so icon and manifest updates are never served stale
    e.respondWith(fetch(e.request).then(r => {
      if (r && r.ok) caches.open(V).then(c => c.put(e.request, r.clone()));
      return r;
    }).catch(() => caches.open(V).then(c => c.match(e.request, { ignoreSearch: true }))));
    return;
  }
  // stale-while-revalidate for the rest of the shell
  e.respondWith(caches.open(V).then(async c => {
    const hit = await c.match(e.request, { ignoreSearch: true });
    const net = fetch(e.request).then(r => { if (r && r.ok) c.put(e.request, r.clone()); return r; }).catch(() => hit);
    return hit || net;
  }));
});
