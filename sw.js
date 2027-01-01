/* Alfalqi PDF app-shell service worker.
   Cache public UI assets and pinned local libraries for offline use; never cache API
   responses, OAuth tokens, user documents, or Drive content. */
const CACHE_PREFIX = "alfalqi-pdf-";
const CACHE_VERSION = "shell-v11";
const CACHE_NAME = CACHE_PREFIX + CACHE_VERSION;
const REQUIRED_OFFLINE_ASSETS = [
  "./vendor/bentopdf-editcore/editcore/pdfium/pdfium.js",
  "./vendor/bentopdf-editcore/editcore/pdfium/pdfium.wasm",
  "./vendor/local-libs/pdfjs-3.11.174/pdf.min.js",
  "./vendor/local-libs/pdfjs-3.11.174/pdf.worker.min.js",
  "./vendor/local-libs/pdf-lib-1.17.1/pdf-lib.min.js",
  "./vendor/local-libs/jszip-3.10.1/jszip.min.js",
  "./pdfjs-document-adapter.js",
  "./overlay-geometry.js",
  "./viewer-upgrade.js",
  "./experience-toolbar.js",
  "./render-tools.js"
];
const APP_SHELL = [
  "./",
  "./index.html",
  "./config.js",
  "./experience.css",
  "./viewer-upgrade.css",
  "./engine-inspection-report.css",
  "./browser-ocr-runtime.js",
  "./paddleocr-browser.js",
  "./device-runtime.js",
  "./engine-inspection-report.js",
  "./manifest.webmanifest",
  "./icon-192.png",
  "./icon-512.png",
  "./privacy.html",
  ...REQUIRED_OFFLINE_ASSETS
];

self.addEventListener("install", event => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE_NAME);
    await Promise.all(APP_SHELL.map(async path => {
      const url = new URL(path, self.registration.scope);
      try {
        const response = await fetch(new Request(url, { cache: "reload" }));
        if (response.ok) {
          await cache.put(url, response);
        } else if (REQUIRED_OFFLINE_ASSETS.includes(path)) {
          throw new Error("Required offline asset failed: " + path);
        }
      } catch (error) {
        if (REQUIRED_OFFLINE_ASSETS.includes(path)) throw error;
        // A failed optional shell resource must not block app installation.
      }
    }));
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    const names = await caches.keys();
    await Promise.all(names.filter(name => name.startsWith(CACHE_PREFIX) && name !== CACHE_NAME)
      .map(name => caches.delete(name)));
    await self.clients.claim();
  })());
});

function isCacheableExternalAsset(url, request) {
  if (url.hostname === "fonts.googleapis.com") return request.destination === "style";
  if (url.hostname === "fonts.gstatic.com") return request.destination === "font";
  return false;
}

async function cachedExternalAsset(request) {
  const cache = await caches.open(CACHE_NAME);
  const cached = await cache.match(request);
  const refresh = fetch(request).then(response => {
    if (response && (response.ok || response.type === "opaque")) {
      cache.put(request, response.clone()).catch(() => {});
    }
    return response;
  }).catch(() => null);
  if (cached) {
    refresh.catch(() => {});
    return cached;
  }
  return (await refresh) || Response.error();
}

async function localAsset(request, url) {
  // Integrity-verified OCR assets are activated as a separate versioned cache.
  // Serve them before the general app-shell cache so an older copy cannot win.
  if (url.origin === self.location.origin && url.pathname.includes("/static/vendor/ocr/")) {
    const names = (await caches.keys()).filter(name => name.startsWith("alfalqi-ocr-assets-") && !name.endsWith("-staging"));
    for (const name of names) {
      const ocrCache = await caches.open(name);
      const verifiedAsset = await ocrCache.match(request);
      if (verifiedAsset) return verifiedAsset;
    }
  }
  const cache = await caches.open(CACHE_NAME);
  if (request.mode === "navigate") {
    try {
      const response = await fetch(request);
      if (response.ok) cache.put(new URL("./index.html", self.registration.scope), response.clone()).catch(() => {});
      return response;
    } catch (_) {
      return (await cache.match(new URL("./index.html", self.registration.scope))) ||
        (await cache.match(new URL("./", self.registration.scope))) || Response.error();
    }
  }
  const cached = await cache.match(request);
  if (cached) return cached;
  try {
    const response = await fetch(request);
    if (response.ok && url.origin === self.location.origin &&
        url.pathname.startsWith(new URL(self.registration.scope).pathname)) {
      cache.put(request, response.clone()).catch(() => {});
    }
    return response;
  } catch (_) {
    return Response.error();
  }
}

self.addEventListener("fetch", event => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);

  // API calls are always live and are never stored by this service worker.
  if (url.origin === self.location.origin && /\/api(?:\/|$)/.test(url.pathname)) return;

  if (url.origin === self.location.origin) {
    if (!url.pathname.startsWith(new URL(self.registration.scope).pathname)) return;
    event.respondWith(localAsset(request, url));
    return;
  }

  // Only cache exact, pinned, non-sensitive public assets and fonts.
  if (isCacheableExternalAsset(url, request)) {
    event.respondWith(cachedExternalAsset(request));
  }
});
