/* Only the application shell is cached. Account data, progress and rankings always use the server. */
const CACHE = __PDR_CACHE__;
const SHELL = __PDR_SHELL__;
self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(SHELL.map(path => new Request(path, {cache:'reload'}))))
    .then(() => self.skipWaiting()));
});
self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(key => key.startsWith('pdr-shell-') && key !== CACHE)
    .map(key => caches.delete(key)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', event => {
  const url = new URL(event.request.url);
  if(event.request.method !== 'GET' || url.origin !== self.location.origin || url.pathname.startsWith('/api/')) return;
  if(event.request.mode === 'navigate') {
    if(url.searchParams.has('auth') || url.searchParams.has('email-pilot') || url.searchParams.has('email-link')) {
      event.respondWith(fetch(event.request,{cache:'no-store'}).catch(() => new Response(
        'Для входу, реєстрації та відновлення пароля потрібне інтернет-з’єднання.',
        {status:503,headers:{'Content-Type':'text/plain; charset=utf-8'}})));
      return;
    }
    event.respondWith(fetch(event.request,{cache:'no-cache'}).then(response => {
      if(response.ok) { const copy=response.clone(); event.waitUntil(caches.open(CACHE).then(cache => cache.put('/index.html',copy))); }
      return response;
    }).catch(() => caches.match('/index.html')));
  } else if(SHELL.includes(url.pathname)) {
    event.respondWith(caches.match(event.request).then(cached => cached || fetch(event.request)));
  }
});
