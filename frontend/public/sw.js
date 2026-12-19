const CACHE_NAME = "papergrade-shell-v10";

// Bypass and do not cache on localhost / dev
const isLocalhost =
  self.location.hostname === "localhost" ||
  self.location.hostname === "127.0.0.1" ||
  self.location.hostname === "[::1]";

self.addEventListener("install", (event) => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => {
      return Promise.all(
        keys.map((key) => {
          // Delete all old caches or all caches on localhost
          if (isLocalhost || key !== CACHE_NAME) {
            return caches.delete(key);
          }
        })
      );
    })
  );
  self.clients.claim();
});

const IMMUTABLE_STATIC_PREFIXES = ["/cmaps/", "/icons/", "/manual/", "/docs/"];
const IMMUTABLE_STATIC_EXACT = new Set([
  "/pdf.worker.min.js",
  "/favicon.ico",
  "/icon-192.png",
  "/icon-512.png",
  "/apple-touch-icon.png",
  "/landing-logo.png",
  "/manifest.webmanifest",
]);

self.addEventListener("fetch", (event) => {
  // Always bypass for localhost, non-GET, API calls, Next.js build chunks, and RSC payloads
  if (
    isLocalhost ||
    event.request.method !== "GET" ||
    event.request.url.includes("/api/") ||
    event.request.url.includes("/_next/") ||
    event.request.headers.get("RSC") === "1" ||
    event.request.headers.get("Next-Router-State-Tree")
  ) {
    return;
  }

  // Strictly only intercept immutable same-origin public static assets — NEVER cache HTML or RSC
  let reqUrl;
  try {
    reqUrl = new URL(event.request.url);
    if (reqUrl.origin !== self.location.origin) {
      return;
    }
    if (reqUrl.searchParams.has("_rsc")) {
      return;
    }
  } catch (e) {
    return;
  }

  const pathname = reqUrl.pathname;
  const isStaticAsset =
    IMMUTABLE_STATIC_EXACT.has(pathname) ||
    IMMUTABLE_STATIC_PREFIXES.some((prefix) => pathname.startsWith(prefix));
  if (!isStaticAsset) {
    return;
  }

  // Network-First for immutable public static assets only
  event.respondWith(
    fetch(event.request)
      .then((response) => {
        if (response && response.status === 200 && response.type === "basic") {
          const clone = response.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(event.request, clone));
        }
        return response;
      })
      .catch(async () => {
        const cached = await caches.match(event.request);
        if (cached) return cached;
        return new Response("Offline", { status: 503, statusText: "Service Unavailable" });
      })
  );
});

// Push notification incoming event from Google/Apple WebPush cloud
self.addEventListener("push", (event) => {
  let data = {
    id: null,
    tag: null,
    title: "PaperGrade AI",
    body: "You have a new academic update.",
    url: "/overview"
  };

  if (event.data) {
    try {
      data = { ...data, ...event.data.json() };
    } catch (e) {
      data.body = event.data.text() || data.body;
    }
  }

  const origin = self.location.origin;
  const dedupeTag = String(
    data.tag || data.id || `papergrade-push-${data.title || ""}-${data.url || "/overview"}`
  ).slice(0, 120);

  const options = {
    body: data.body,
    icon: new URL("/icon-192.png", origin).href,
    badge: new URL("/badge.png", origin).href,
    ...(data.image ? { image: new URL(data.image, origin).href } : {}),
    vibrate: [200, 100, 200],
    tag: dedupeTag,
    renotify: false,
    data: {
      id: data.id || null,
      title: data.title,
      body: data.body,
      url: data.url || "/overview",
    },
    actions: [
      { action: "open", title: "View Update" }
    ]
  };

  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clientList) => {
      const hasFocusedClient = clientList.some((c) => c.focused === true);
      // Tell open tabs (foreground or backgrounded) so NotificationContext deduplicates toasts
      for (const client of clientList) {
        try {
          client.postMessage({
            type: "WEBPUSH_RECEIVED",
            id: data.id || null,
            title: data.title,
            body: data.body,
            url: data.url || "/overview",
            shownInOs: !hasFocusedClient,
          });
        } catch {
          // Ignore postMessage failures
        }
      }
      // Only show an OS notification when no app window is currently focused
      if (hasFocusedClient) {
        return undefined;
      }
      return self.registration.showNotification(data.title, options);
    })
  );
});

// Client message event for foreground notification dispatch
self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "SHOW_NOTIFICATION") {
    const { title, options } = event.data;
    event.waitUntil(self.registration.showNotification(title, options));
  }
});

// User clicked on system notification
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const nData = event.notification.data || {};
  const rawUrl = nData.url || "/overview";
  const targetUrl = rawUrl.startsWith("http") ? rawUrl : new URL(rawUrl, self.location.origin).href;

  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clientList) => {
      for (const client of clientList) {
        try {
          client.postMessage({
            type: "WEBPUSH_CLICKED",
            id: nData.id || null,
            title: nData.title || event.notification.title,
            body: nData.body || event.notification.body,
            url: rawUrl,
          });
        } catch {
          // Ignore postMessage failures
        }
      }
      // Focus existing open window if possible
      for (const client of clientList) {
        if ("focus" in client) {
          if (client.url.includes(self.location.origin)) {
            client.navigate(targetUrl);
            return client.focus();
          }
        }
      }
      // Otherwise open a new window
      if (self.clients.openWindow) {
        return self.clients.openWindow(targetUrl);
      }
    })
  );
});
