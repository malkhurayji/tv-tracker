const CACHE_NAME = "tv-tracker-shell-v1";
const SHELL_ASSETS = [
  "/", "/style.css", "/app.js", "/nav.js",
  "/show.html", "/show.css", "/show.js",
  "/search.html", "/search.css", "/search.js",
  "/upnext.html", "/upnext.js",
  "/calendar.html", "/calendar.js",
  "/stats.html", "/stats.css", "/stats.js",
  "/list-page.css",
  "/manifest.json", "/icons/icon.svg",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL_ASSETS))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

// Network-first for API calls (always want fresh data), cache-first for the app shell.
self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (url.pathname.startsWith("/api/")) return;

  event.respondWith(
    caches.match(event.request).then((cached) => cached || fetch(event.request))
  );
});
