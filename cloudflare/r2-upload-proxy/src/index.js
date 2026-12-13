const UPSTREAM_HOST = "c1146fcf099816072d53204c8d0f33c8.r2.cloudflarestorage.com";
const ALLOWED_ORIGINS = new Set([
  "https://www.papergradeai.in",
  "https://papergradeai.in",
  "http://localhost:3000",
]);

function corsHeadersFor(request) {
  const origin = request.headers.get("Origin") || "";
  const allowOrigin = ALLOWED_ORIGINS.has(origin) ? origin : "https://www.papergradeai.in";
  return {
    "Access-Control-Allow-Origin": allowOrigin,
    "Access-Control-Allow-Methods": "PUT, GET, HEAD, OPTIONS",
    "Access-Control-Allow-Headers": "content-type",
    "Access-Control-Max-Age": "3600",
    "Vary": "Origin",
  };
}

export default {
  async fetch(request) {
    const corsHeaders = corsHeadersFor(request);

    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: corsHeaders });
    }

    if (request.method !== "PUT" && request.method !== "GET" && request.method !== "HEAD") {
      return new Response("Method Not Allowed", { status: 405, headers: corsHeaders });
    }

    const incomingUrl = new URL(request.url);
    if (!incomingUrl.searchParams.has("X-Amz-Signature")) {
      return new Response("Forbidden: presigned URL required", { status: 403, headers: corsHeaders });
    }

    const upstreamUrl = new URL(request.url);
    upstreamUrl.protocol = "https:";
    upstreamUrl.hostname = UPSTREAM_HOST;
    upstreamUrl.port = "";

    const headers = new Headers();
    const contentType = request.headers.get("Content-Type");
    if (contentType) {
      headers.set("Content-Type", contentType);
    }

    const upstreamRes = await fetch(upstreamUrl.toString(), {
      method: request.method,
      headers,
      body: request.method === "PUT" ? request.body : undefined,
    });

    const outHeaders = new Headers(upstreamRes.headers);
    for (const [k, v] of Object.entries(corsHeaders)) {
      outHeaders.set(k, v);
    }

    return new Response(upstreamRes.body, {
      status: upstreamRes.status,
      statusText: upstreamRes.statusText,
      headers: outHeaders,
    });
  },
};
