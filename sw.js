self.addEventListener('install',e=>self.skipWaiting());
self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));
self.addEventListener('fetch',e=>{if(e.request.method!=='GET')return;const u=new URL(e.request.url);const same=u.origin===location.origin;e.respondWith(fetch(e.request,same?{cache:'no-store'}:undefined).then(r=>{const c=r.clone();caches.open('v0.8.11').then(x=>x.put(e.request,c));return r}).catch(()=>caches.match(e.request)))});
