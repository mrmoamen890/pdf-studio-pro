// Update this version when deploying new static assets.
const CACHE='pdf-studio-pro-0.1.0-v1', ASSETS=['/','/index.html','/style.css','/app.js','/tools.js','/local-image.js','/image-worker.js','/zip.min.js','/manifest.webmanifest','/icon.svg','/icon-192.png','/icon-512.png','/about.html'];
self.addEventListener('install',e=>{e.waitUntil(caches.open(CACHE).then(c=>c.addAll(ASSETS)))});
self.addEventListener('activate',e=>{e.waitUntil((async()=>{for(let k of await caches.keys())if(k.startsWith('pdf-studio-pro-')&&k!==CACHE)await caches.delete(k);await self.clients.claim()})())});
self.addEventListener('message',e=>{if(e.data?.type==='SKIP_WAITING')self.skipWaiting()});
self.addEventListener('fetch',e=>{const u=new URL(e.request.url);if(e.request.method!=='GET'||u.origin!==location.origin||u.pathname.startsWith('/api/')||u.pathname==='/source.zip')return;if(e.request.mode==='navigate'){e.respondWith(fetch(e.request).catch(()=>caches.match(u.pathname).then(r=>r||caches.match('/'))));return}if(ASSETS.includes(u.pathname))e.respondWith(caches.match(e.request).then(r=>r||fetch(e.request)))});
