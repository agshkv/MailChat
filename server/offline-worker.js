// Only static resources are cached. The fallback HTML has no bridge token.
const cacheName = 'mailchat-shell-__VERSION__';
const assets = ['/offline', '/language.js', '/app.js', '/chat.js'];
self.addEventListener('install', event => {
  event.waitUntil(caches.open(cacheName).then(cache => cache.addAll(assets)));
});
self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    for (const name of await caches.keys()) {
      if (name.startsWith('mailchat-shell-') && name !== cacheName) await caches.delete(name);
    }
    await self.clients.claim();
  })());
});
self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== location.origin) return;
  const path = url.pathname === '/' ? '/offline' : url.pathname;
  if (!assets.includes(path)) return;
  event.respondWith(fetch(request).catch(async () => (await caches.open(cacheName)).match(path)));
});
