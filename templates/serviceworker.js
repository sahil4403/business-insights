/**
 * Business Insights Service Worker
 * Caching Strategies:
 * - Cache-First: Static assets (CSS, JS, fonts, icons, manifest)
 * - Network-First: Dynamic pages (HTML, API responses)
 * - Fresh Prefetch: hover/touch prefetch HTML cached briefly; navigation instant
 * - Stale-While-Revalidate: Media files (/media/)
 * Version: 20261230.1 - shared Dashboard top nav across Home, Customers, Trips
 */

const CACHE_VERSION = 'bizinsights-v20261230.1';
const STATIC_CACHE = `${CACHE_VERSION}-static`;
const DYNAMIC_CACHE = `${CACHE_VERSION}-dynamic`;
const MEDIA_CACHE = `${CACHE_VERSION}-media`;
const OFFLINE_CACHE = `${CACHE_VERSION}-offline`;
const PREFETCH_CACHE = `${CACHE_VERSION}-prefetch`;
const PREFETCH_TTL_MS = 10000; // 10s fresh window; navigation par one-time use
const prefetchInflight = new Map();

// Assets to pre-cache on install
const PRECACHE_ASSETS = [
  '/',
  '/static/manifest.json',
  '/static/css/app.css',
  '/static/css/liquid-glass.css?v=20260826glass3',
  '/static/css/dark-glass.css?v=20261008dark1',
  '/static/icons/icon-192.svg',
  '/static/icons/icon-512.svg',
  '/static/js/liquid-tabbar.js?v=20261222skeleton1',
  'https://fonts.googleapis.com/css2?family=Fira+Sans:wght@400;500;600;700;800&family=Fira+Code:wght@500;600;700&display=swap',
];

// Pages to cache for offline access
const OFFLINE_PAGES = [
  '/',
  '/offline/',
];

// Install event - pre-cache critical assets
self.addEventListener('install', (event) => {
  event.waitUntil(
    Promise.all([
      caches.open(STATIC_CACHE).then((cache) => {
        console.log('[SW] Pre-caching static assets');
        return cache.addAll(PRECACHE_ASSETS.map(url => new Request(url, { credentials: 'same-origin' })));
      }),
      caches.open(OFFLINE_CACHE).then((cache) => {
        console.log('[SW] Caching offline pages');
        return cache.addAll(OFFLINE_PAGES.map(url => new Request(url, { credentials: 'same-origin' })));
      }),
    ]).then(() => {
      console.log('[SW] Install complete');
      return self.skipWaiting();
    })
  );
});

// Activate event - clean up old caches
self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((cacheNames) => {
      return Promise.all(
        cacheNames
          .filter((name) => {
            // Current version ke saare caches (static/dynamic/media/offline/
            // prefetch) rakho; purane version ke caches hi delete karo.
            return name.startsWith('bizinsights-') &&
              !name.startsWith(`${CACHE_VERSION}-`);
          })
          .map((name) => {
            console.log('[SW] Deleting old cache:', name);
            return caches.delete(name);
          })
      );
    }).then(() => {
      console.log('[SW] Activate complete');
      return self.clients.claim();
    })
  );
});

// Helper: Check if request is for static assets
function isStaticAsset(request) {
  const url = new URL(request.url);
  return (
    url.pathname.startsWith('/static/') ||
    url.pathname.startsWith('/static/icons/') ||
    url.pathname.endsWith('.css') ||
    url.pathname.endsWith('.js') ||
    url.pathname.endsWith('.svg') ||
    url.pathname.endsWith('.png') ||
    url.pathname.endsWith('.jpg') ||
    url.pathname.endsWith('.jpeg') ||
    url.pathname.endsWith('.woff') ||
    url.pathname.endsWith('.woff2') ||
    url.pathname.endsWith('.ttf') ||
    url.pathname.endsWith('.eot') ||
    url.pathname === '/manifest.json'
  );
}

// Helper: Check if request is for media files
function isMediaRequest(request) {
  const url = new URL(request.url);
  return url.pathname.startsWith('/media/');
}

// Helper: Check if request is for API or dynamic pages
function isDynamicRequest(request) {
  const url = new URL(request.url);
  return (
    !isStaticAsset(request) &&
    !isMediaRequest(request) &&
    (url.pathname === '/' || url.pathname.startsWith('/customers/') ||
     url.pathname.startsWith('/trips/') || url.pathname.startsWith('/labour/') ||
     url.pathname.startsWith('/vehicles/') || url.pathname.startsWith('/expenses/') ||
     url.pathname.startsWith('/core/') || url.pathname.startsWith('/authentication/'))
  );
}

// Fresh prefetch cache: hover/touch par background fetch, navigation par
// ek baar turant serve; POST/write par invalidate. Vary/Set-Cookie strip
// taaki Cache API match reliable ho aur stale cookie replay na ho.
function isHtmlResponse(response) {
  return !!(
    response && response.ok &&
    /text\/html/i.test(response.headers.get('content-type') || '')
  );
}

async function matchFreshPrefetch(url) {
  try {
    const cache = await caches.open(PREFETCH_CACHE);
    const cached = await cache.match(url);
    if (!cached) return null;
    const fetchedAt = Number(cached.headers.get('X-SR-Prefetched-At') || 0);
    if (!fetchedAt || (Date.now() - fetchedAt) > PREFETCH_TTL_MS) {
      await cache.delete(url);
      return null;
    }
    return { cache, response: cached };
  } catch (error) {
    return null;
  }
}

function startPrefetch(event, request) {
  const key = request.url;
  const existing = prefetchInflight.get(key);
  if (existing && (Date.now() - existing.startedAt) <= PREFETCH_TTL_MS) {
    return existing;
  }
  const entry = { startedAt: Date.now(), shared: null };
  entry.shared = fetch(request).then(async (response) => {
    if (!isHtmlResponse(response) || response.redirected) return;
    const headers = new Headers(response.headers);
    headers.delete('Vary');
    headers.delete('Set-Cookie');
    headers.set('X-SR-Prefetched-At', String(Date.now()));
    const cache = await caches.open(PREFETCH_CACHE);
    await cache.put(key, new Response(response.body, {
      status: response.status,
      statusText: response.statusText,
      headers,
    }));
  }).finally(() => {
    if (prefetchInflight.get(key) === entry) prefetchInflight.delete(key);
  });
  prefetchInflight.set(key, entry);
  event.waitUntil(entry.shared.catch(() => {}));
  return entry;
}

async function servePrefetched(event, request) {
  const key = request.url;
  const inflight = prefetchInflight.get(key);
  if (inflight) {
    prefetchInflight.delete(key);
    try { await inflight.shared; } catch (error) {}
  }
  const fresh = await matchFreshPrefetch(key);
  if (!fresh) return null;
  event.waitUntil(fresh.cache.delete(key).catch(() => {}));
  return fresh.response;
}

// Fetch event - implement caching strategies
self.addEventListener('fetch', (event) => {
  const { request } = event;
  const url = new URL(request.url);

  // Skip cross-origin requests
  if (url.origin !== location.origin) {
    return;
  }

  // Skip non-GET requests; koi bhi write fresh prefetch cache invalidate kare.
  if (request.method !== 'GET') {
    event.waitUntil(caches.delete(PREFETCH_CACHE).catch(() => {}));
    return;
  }

  // Strategy 1: Cache-First for static assets
  if (isStaticAsset(request)) {
    event.respondWith(cacheFirst(request, STATIC_CACHE));
    return;
  }

  // Strategy 2: Stale-While-Revalidate for media files
  if (isMediaRequest(request)) {
    event.respondWith(staleWhileRevalidate(request, MEDIA_CACHE));
    return;
  }

  // Explicit page prefetch: turant 204 do, network fetch background me chale
  // aur fresh prefetch cache me store ho (navigation usi ko join karegi).
  if (request.headers.get('X-SR-Prefetch') === '1') {
    startPrefetch(event, request);
    event.respondWith(new Response(null, { status: 204 }));
    return;
  }

  // Navigations: fresh prefetched HTML ho to turant serve karo.
  if (request.mode === 'navigate') {
    event.respondWith((async () => {
      const prefetched = await servePrefetched(event, request);
      if (prefetched) return prefetched;
      return networkFirst(request, DYNAMIC_CACHE);
    })());
    return;
  }

  // Strategy 3: Network-First for dynamic pages / API calls
  if (isDynamicRequest(request)) {
    event.respondWith(networkFirst(request, DYNAMIC_CACHE));
    return;
  }

  // Default: Network-First for everything else
  event.respondWith(networkFirst(request, DYNAMIC_CACHE));
});

// Cache-First Strategy: Serve from cache, fallback to network
async function cacheFirst(request, cacheName) {
  const cache = await caches.open(cacheName);
  const cachedResponse = await cache.match(request);

  if (cachedResponse) {
    return cachedResponse;
  }

  try {
    const networkResponse = await fetch(request);
    if (networkResponse.ok) {
      cache.put(request, networkResponse.clone());
    }
    return networkResponse;
  } catch (error) {
    console.log('[SW] Cache-first failed for:', request.url, error);
    // Return offline page for navigation requests
    if (request.mode === 'navigate') {
      const offlineCache = await caches.open(OFFLINE_CACHE);
      return offlineCache.match('/offline/') || new Response('Offline', { status: 503 });
    }
    throw error;
  }
}

// Network-First Strategy: Try network first, fallback to cache.
// Cache open fetch ke baad — response ke pehle koi extra await nahi.
async function networkFirst(request, cacheName) {
  try {
    const networkResponse = await fetch(request);
    if (networkResponse.ok) {
      const copy = networkResponse.clone();
      caches.open(cacheName)
        .then((cache) => cache.put(request, copy))
        .catch(() => {});
    }
    return networkResponse;
  } catch (error) {
    console.log('[SW] Network-first failed for:', request.url, error);
    try {
      const cache = await caches.open(cacheName);
      const cachedResponse = await cache.match(request);
      if (cachedResponse) {
        return cachedResponse;
      }
    } catch (cacheError) {}
    // Return offline page for navigation requests
    if (request.mode === 'navigate') {
      try {
        const offlineCache = await caches.open(OFFLINE_CACHE);
        const offlinePage = await offlineCache.match('/offline/');
        if (offlinePage) return offlinePage;
      } catch (offlineError) {}
      return new Response('Offline', { status: 503 });
    }
    throw error;
  }
}

// Stale-While-Revalidate Strategy: Serve stale content while fetching fresh
async function staleWhileRevalidate(request, cacheName) {
  const cache = await caches.open(cacheName);
  const cachedResponse = await cache.match(request);

  // Fetch fresh version in background
  const fetchPromise = fetch(request).then((networkResponse) => {
    if (networkResponse.ok) {
      cache.put(request, networkResponse.clone());
    }
    return networkResponse;
  }).catch(() => null); // Silently fail background fetch

  // Return cached version immediately if available
  if (cachedResponse) {
    return cachedResponse;
  }

  // If no cache, wait for network
  return fetchPromise;
}

// Handle messages from clients (e.g., skip waiting)
self.addEventListener('message', (event) => {
  if (event.data === 'SKIP_WAITING') {
    self.skipWaiting();
  }
});

console.log('[SW] Service Worker loaded:', CACHE_VERSION);