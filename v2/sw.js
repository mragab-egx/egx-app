// AlfaChart service worker — the shell is precached and served from cache first so the app paints
// before any network call; data files are stale-while-revalidate so last-known values show instantly.
const CACHE_VERSION = 'ac-2026-12-31-r383';
const CACHE = 'alfachart-' + CACHE_VERSION;
const SHELL = ['./', './index.html', '../manifest.webmanifest', '../icon-192.png', '../icon-512.png', '../lwc.js', '../data/meta.json', '../data/egx/symbols.json'];

self.addEventListener('install', e => {
  e.waitUntil((async () => {
    const c = await caches.open(CACHE);
    await Promise.all(SHELL.map(u => c.add(new Request(u, { cache: 'reload' })).catch(() => {})));
    self.skipWaiting();
  })());
});

self.addEventListener('activate', e => {
  e.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k)));
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', e => {
  if (e.request.method !== 'GET') return;
  const u = new URL(e.request.url);
  if (u.origin !== location.origin) return;

  const isData = u.pathname.indexOf('/data/') !== -1;

  if (isData) {
    // price series (data/s, data/i) are network-first so a chart is never a stale copy;
    // everything else stays stale-while-revalidate so the app paints instantly.
    const isSeries = u.pathname.indexOf('/data/s/') !== -1 || u.pathname.indexOf('/data/i/') !== -1;
    e.respondWith((async () => {
      const c = await caches.open(CACHE);
      const cached = await c.match(e.request, { ignoreSearch: true });
      if (isSeries) {
        try {
          const r = await fetch(e.request);
          if (r && r.ok) { c.put(e.request, r.clone()).catch(() => {}); return r; }
        } catch (err) {}
        return cached || new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      const net = fetch(e.request).then(r => { c.put(e.request, r.clone()).catch(() => {}); return r; }).catch(() => null);
      if (cached) return cached;
      const r = await net;
      return r || new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } });
    })());
    return;
  }

  // navigations go to the network first, so a new deploy shows on the very first open;
  // the cached shell is only the offline fallback.
  if (e.request.mode === 'navigate') {
    e.respondWith((async () => {
      const c = await caches.open(CACHE);
      try {
        /* GitHub Pages serves the shell with max-age=600: a plain fetch can hand back a copy
           from ten minutes ago, which is how a deploy that is live looks stale on a phone */
        const r = await fetch(new Request(e.request.url, { cache: 'no-store', credentials: 'same-origin' }));
        if (r && r.ok) { c.put('./index.html', r.clone()).catch(() => {}); return r; }
      } catch (err) {}
      const shell = await c.match('./index.html', { ignoreSearch: true });
      return shell || new Response('offline', { status: 503 });
    })());
    return;
  }

  e.respondWith((async () => {
    const c = await caches.open(CACHE);
    const cached = await c.match(e.request, { ignoreSearch: true });
    if (cached) {
      fetch(e.request).then(r => c.put(e.request, r.clone())).catch(() => {});
      return cached;
    }
    try {
      const r = await fetch(e.request);
      c.put(e.request, r.clone()).catch(() => {});
      return r;
    } catch (err) {
      const shell = await c.match('./index.html', { ignoreSearch: true });
      return shell || new Response('offline', { status: 503 });
    }
  })());
});
