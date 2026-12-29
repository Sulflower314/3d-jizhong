/**
 * 中山纪念中学 3D 校园漫游轻量 Service Worker（零外部依赖，兼容子路径部署）
 * - 带内容哈希的 assets/optimized/*、draco/* 及构建产物 assets/*.(js|css|wasm) -> Cache-First
 * - assets-manifest.json 与 HTML 导航页 -> Network-First（离线回退缓存）
 */
const CACHE_NAME = 'jz-campus-v2';

const HASHED_BUNDLE_RE = /\/assets\/[^/]+-[A-Za-z0-9_-]{6,}\.(?:js|css|wasm)$/;

function isImmutableAsset(pathname) {
  return (
    pathname.includes('/assets/optimized/') ||
    pathname.includes('/draco/') ||
    HASHED_BUNDLE_RE.test(pathname)
  );
}

function isNetworkFirst(request, pathname) {
  return (
    request.mode === 'navigate' ||
    pathname.endsWith('/') ||
    pathname.endsWith('/index.html') ||
    pathname.endsWith('/assets/assets-manifest.json')
  );
}

self.addEventListener('install', (event) => {
  event.waitUntil(self.skipWaiting());
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((key) => key.startsWith('jz-campus-') && key !== CACHE_NAME)
            .map((key) => caches.delete(key)),
        ),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  const scopePath = new URL(self.registration.scope).pathname;
  if (!url.pathname.startsWith(scopePath)) return;

  if (isImmutableAsset(url.pathname)) {
    event.respondWith(
      caches.open(CACHE_NAME).then(async (cache) => {
        const cached = await cache.match(request);
        if (cached) return cached;
        const response = await fetch(request);
        if (response && response.ok && response.status === 200) {
          cache.put(request, response.clone()).catch(() => {});
        }
        return response;
      }),
    );
    return;
  }

  if (isNetworkFirst(request, url.pathname)) {
    event.respondWith(
      caches.open(CACHE_NAME).then(async (cache) => {
        try {
          const response = await fetch(request);
          if (response && response.ok && response.status === 200) {
            cache.put(request, response.clone()).catch(() => {});
          }
          return response;
        } catch (error) {
          const cached = await cache.match(request);
          if (cached) return cached;
          throw error;
        }
      }),
    );
  }
});
