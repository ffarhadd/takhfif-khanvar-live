const REPO = "ffarhadd/takhfif-khanvar-live";
const WORKFLOW = "collect-and-publish.yml";
const API = "https://api.github.com";

function cors(origin, env) {
  const allowed = env.ALLOWED_ORIGIN || "https://ffarhadd.github.io";
  return origin === allowed ? {
    "Access-Control-Allow-Origin": allowed,
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Authorization",
    "Vary": "Origin"
  } : {};
}

function json(data, status, headers = {}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", ...headers }
  });
}

export default {
  async fetch(request, env) {
    const origin = request.headers.get("Origin") || "";
    const headers = cors(origin, env);
    if (request.method === "OPTIONS") {
      if (!headers["Access-Control-Allow-Origin"]) return new Response(null, { status: 403 });
      return new Response(null, { status: 204, headers });
    }
    if (!headers["Access-Control-Allow-Origin"]) return json({ ok: false, error: "origin_not_allowed" }, 403);
    if (new URL(request.url).pathname !== "/run") return json({ ok: false, error: "not_found" }, 404, headers);
    if (request.method !== "POST") return json({ ok: false, error: "method_not_allowed" }, 405, headers);
    if (!env.GITHUB_TOKEN || !env.WORKER_SECRET) {
      return json({ ok: false, error: "worker_not_configured" }, 503, headers);
    }

    const auth = request.headers.get("Authorization") || "";
    if (auth !== "Bearer " + env.WORKER_SECRET) {
      return json({ ok: false, error: "unauthorized" }, 401, headers);
    }

    let body;
    try { body = await request.json(); } catch (_) {
      return json({ ok: false, error: "invalid_json" }, 400, headers);
    }
    if (!body || body.action !== "run") {
      return json({ ok: false, error: "invalid_action" }, 400, headers);
    }

    const response = await fetch(
      API + "/repos/" + REPO + "/actions/workflows/" + WORKFLOW + "/dispatches",
      {
        method: "POST",
        headers: {
          "Authorization": "Bearer " + env.GITHUB_TOKEN,
          "Accept": "application/vnd.github+json",
          "X-GitHub-Api-Version": "2022-11-28",
          "Content-Type": "application/json",
          "User-Agent": "takhfif-khanvar-worker"
        },
        body: JSON.stringify({ ref: "main" })
      }
    );

    if (response.status !== 204) {
      const detail = await response.text();
      return json({
        ok: false,
        error: "github_dispatch_failed",
        status: response.status,
        detail: detail.slice(0, 500)
      }, 502, headers);
    }

    return json({
      ok: true,
      accepted: true,
      message: "درخواست جمع‌آوری به گیت‌هاب ارسال شد."
    }, 202, headers);
  }
};
