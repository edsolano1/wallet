// Opens the page with no signal: always the newest from the network, else the last copy this device saw.
// Only the page itself. The numbers are the page's job (it keeps the last sealed snapshot).
const BOX = "wallet-page", PAGE = "./";
self.addEventListener("install", e => { self.skipWaiting(); e.waitUntil(caches.open(BOX).then(c => c.add(new Request(PAGE, {cache: "reload"}))).catch(() => {})); });
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", e => {
  if (e.request.mode !== "navigate") return;
  e.respondWith(fetch(e.request).then(r => {
    if (r.ok) { const copy = r.clone(); e.waitUntil(caches.open(BOX).then(c => c.put(PAGE, copy))); }
    return r;
  }).catch(() => caches.open(BOX).then(c => c.match(PAGE)).then(r => r || Response.error())));
});
