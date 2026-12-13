// Lets the page be added to the home screen and open while the PC is away.
// Network first, so a running daemon always serves the current page.

const CACHE = "omi-v3";
const SHELL = ["/", "/style.css", "/theme.css", "/app.js", "/mic-worklet.js", "/manifest.webmanifest",
  "/icon.svg", "/icon-192.png", "/icon-512.png"];
// The mascot's runtime and looks. Cached one by one, so a look that is missing does not
// stop the page from installing; any other /mascot/ file is cached when first fetched.
const MASCOT = ["mascot", "runtime", "parts", "omi", "owl", "terminal", "butler", "sticky", "cat", "ghost", "dog"]
  .map((name) => `/mascot/${name}.js`);

self.addEventListener("install", (e) => {
  e.waitUntil(
    caches.open(CACHE)
      .then((c) => c.addAll(SHELL).then(() => Promise.allSettled(MASCOT.map((url) => c.add(url)))))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || url.pathname === "/ws") return;
  e.respondWith(
    fetch(e.request)
      .then((res) => {
        if (res.ok) {
          const copy = res.clone();
          caches.open(CACHE).then((c) => c.put(e.request, copy));
        }
        return res;
      })
      .catch(() => caches.match(e.request).then((hit) => hit || Response.error())),
  );
});
