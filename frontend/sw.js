// Service worker mínimo: guarda el armazón estático para abrir la app sin red.
// Nunca toca /api: las respuestas autenticadas no se almacenan en caché.
const CACHE = "nexaro-shell-v17";
const SHELL = ["/", "/css/tokens.css", "/css/base.css", "/css/layout.css", "/css/components.css", "/css/studio.css", "/css/code-workbench.css", "/manifest.webmanifest", "/icons/icon.svg"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin || url.pathname.startsWith("/api/")) {
    return;
  }
  // Red primero (así un despliegue nuevo se ve enseguida); la caché solo cubre la falta de red.
  event.respondWith(
    fetch(request)
      .then((response) => {
        if (response.ok) {
          const copy = response.clone();
          caches.open(CACHE).then((cache) => cache.put(request, copy));
        }
        return response;
      })
      .catch(() => caches.match(request).then((hit) => hit ?? caches.match("/"))),
  );
});
