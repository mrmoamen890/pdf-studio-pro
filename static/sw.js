// SPDX-License-Identifier: AGPL-3.0-or-later
// Bump for each change to the application or bundled libraries.
const CACHE = 'pdf-studio-pro-0.2.0-v1';
const ASSETS = [
  '/', '/style.css', '/app.js', '/tools.js', '/network.js', '/pdf-ranges.js',
  '/pdf-worker.js', '/vendor/pdf-lib.min.js', '/vendor/pdf-lib-LICENSE.md',
  '/local-image.js', '/image-worker.js', '/zip.min.js', '/manifest.webmanifest',
  '/icon.svg', '/icon-192.png', '/icon-512.png', '/about.html'
];

self.addEventListener('install', event => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE);
    await cache.addAll(ASSETS.map(path => new Request(path, {cache:'reload'})));
  })());
});
self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) {
      if (key.startsWith('pdf-studio-pro-') && key !== CACHE) await caches.delete(key);
    }
    await self.clients.claim();
  })());
});
self.addEventListener('message', event => {
  if (event.data?.type === 'SKIP_WAITING') event.waitUntil(self.skipWaiting());
});
self.addEventListener('fetch', event => {
  const req = event.request, url = new URL(req.url);
  const path = url.pathname === '/index.html' ? '/' : url.pathname;
  // Cache only our known static files. Never intercept jobs, uploads, or downloads.
  if (req.method !== 'GET' || url.origin !== self.location.origin || !ASSETS.includes(path)) return;
  event.respondWith((async () => {
    const cache = await caches.open(CACHE);
    return (await cache.match(path)) || fetch(req);
  })());
});
