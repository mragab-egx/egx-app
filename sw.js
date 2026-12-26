// AlfaChart service worker — network-first, with a versioned cache so a deploy can never be hidden by a stale shell.
// Bump CACHE_VERSION on every release that must invalidate the offline copy.
const CACHE_VERSION = 'ac-2026-12-26b';
const CACHE = 'alfachart-' + CACHE_VERSION;

self.addEventListener('install', e => self.skipWaiting());

self.addEventListener('activate', e => e.waitUntil((async () => {
  const keys = await caches.keys();
  await Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k)));
  await self.clients.claim();
})()));

self.addEventListener('fetch', e => {
  if (e.request.method !== 'GET') return;
  const u = new URL(e.request.url);
  if (u.origin !== location.origin) return;
  e.respondWith(
    fetch(e.request, { cache: 'no-store' })
      .then(r => { const c = r.clone(); caches.open(CACHE).then(x => x.put(e.request, c)); return r; })
      .catch(() => caches.match(e.request))
  );
});
