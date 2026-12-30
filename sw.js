// AlfaChart service worker — the shell is precached and served from cache first so the app paints
// before any network call; data files are stale-while-revalidate so last-known values show instantly.
// HTML is network-first: a new deploy must win over a cached page, otherwise a phone keeps the old build.
const CACHE_VERSION = 'ac-2026-12-28-r265';
const CACHE = 'alfachart-' + CACHE_VERSION;
const SHELL = ['./', './index.html', '../manifest.webmanifest', '../icon-192.png', '../icon-512.png', '../lwc.js'];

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

self.addEventListener('message', e => {
  if(e.data && e.data.type === 'SKIP_WAITING') self.skipWaiting();
});

self.addEventListener('fetch', e => {
  if (e.request.method !== 'GET') return;
  const u = new URL(e.request.url);
  if (u.origin !== location.origin) return;

  const isData = u.pathname.indexOf('/data/') !== -1;
  const isHTML = e.request.mode === 'navigate' ||
                 /\.html?$/i.test(u.pathname) || u.pathname.endsWith('/');

  /* a page is always fetched fresh; the cache is only the offline fallback */
  if (isHTML) {
    e.respondWith((async () => {
      const c = await caches.open(CACHE);
      try {
        const r = await fetch(new Request(e.request, { cache: 'reload' }));
        if (r && r.ok) c.put(e.request, r.clone()).catch(() => {});
        return r;
      } catch (err) {
        const hit = await c.match(e.request, { ignoreSearch: true });
        return hit || new Response('offline', { status: 503, headers: { 'Content-Type': 'text/plain' } });
      }
    })());
    return;
  }

  if (isData) {
    e.respondWith((async () => {
      const c = await caches.open(CACHE);
      const cached = await c.match(e.request, { ignoreSearch: true });
      const net = fetch(e.request).then(r => { c.put(e.request, r.clone()).catch(() => {}); return r; }).catch(() => null);
      if (cached) return cached;
      const r = await net;
      return r || new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } });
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

/* ---------- notifications ----------
   Two ways in, same handler: a real Web Push from the worker (when it sends one), or the page
   asking for a local notification when it opens and finds a newer setups file. Tapping either
   one opens the Setups tab. */
self.addEventListener('push', e => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch(err){ d = {}; }
  const title = d.title || 'AlfaChart';
  const body = d.body || '';
  e.waitUntil(self.registration.showNotification(title, {
    body: body,
    icon: '../icon-192.png',
    badge: '../icon-192.png',
    tag: d.tag || 'setups',
    data: { url: d.url || '../#/opps' }
  }));
});

self.addEventListener('message', e => {
  const d = e.data || {};
  if(d.type !== 'SHOW_NOTIFICATION') return;
  e.waitUntil(self.registration.showNotification(d.title || 'AlfaChart', {
    body: d.body || '',
    icon: '../icon-192.png',
    badge: '../icon-192.png',
    tag: d.tag || 'setups',
    data: { url: d.url || '../#/opps' }
  }));
});

self.addEventListener('notificationclick', e => {
  e.notification.close();
  const url = (e.notification.data && e.notification.data.url) || '../#/opps';
  e.waitUntil((async () => {
    const all = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    for(const c of all){
      try { if('focus' in c){ await c.focus(); if('navigate' in c) await c.navigate(url); return; } } catch(err){}
    }
    await self.clients.openWindow(url);
  })());
});
