// Offline cache for the app and engine (game data lives in IndexedDB, not here).
const VERSION = 'hlmobile-v3';
const ASSETS = [
  './',
  'index.html',
  'manifest.webmanifest',
  'css/style.css',
  'js/app.js',
  'js/dl.js',
  'js/game.js',
  'js/store.js',
  'js/zip.js',
  'icons/icon-192.png',
  'icons/icon-512.png',
  'engine/index.js',
  'engine/constants.js',
  'engine/xash3d.js',
  'engine/generated/xash.js',
  'engine/net/index.js',
  'engine/net/net.js',
  'engine/net/emNet.js',
  'engine/utils/index.js',
  'engine/utils/queue.js',
  'engine/utils/rb.js',
  'engine/xash.wasm',
  'engine/filesystem_stdio.wasm',
  'engine/libmenu.wasm',
  'engine/libref_webgl2.wasm',
  'engine/libref_soft.wasm',
  'engine/hl/client_emscripten_wasm32.wasm',
  'engine/hl/hl_emscripten_wasm32.wasm',
  'engine/valve/extras.pk3',
];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => c.addAll(ASSETS)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener('fetch', (e) => {
  if (e.request.method !== 'GET' || new URL(e.request.url).origin !== location.origin) return;
  e.respondWith(
    caches.match(e.request, { ignoreSearch: true }).then((hit) => hit || fetch(e.request)),
  );
});
