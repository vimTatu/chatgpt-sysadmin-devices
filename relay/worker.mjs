// Public transport only. No registry, dashboard, MCP, or management routes.
// All authorization and durable state remain in the owner-private upstream.
const AGENT_PATHS = new Set([
  "/api/agent/poll", "/api/agent/start", "/api/agent/result",
  "/api/agent/decline", "/api/agent/end_session"
]);
const MAX_BODY = 65_536;
const MAX_REPLY = 65_536;
const DEVICE_ERRORS = new Set(["Missing or invalid device credential", "Invalid, revoked or expired enrollment"]);

function reply(status, value) {
  return Response.json(value, {status, headers: {
    "Cache-Control": "no-store, max-age=0", "X-Content-Type-Options": "nosniff"
  }});
}
function upstreamDown() {
  return reply(503, {error: "Device relay upstream unavailable; retry later"});
}
function isJson(headers) {
  return (headers.get("content-type") || "").split(";")[0].trim().toLowerCase() === "application/json";
}
async function readBounded(stream, max) {
  if (!stream) return "";
  const reader = stream.getReader();
  const parts = [];
  let length = 0;
  try {
    while (true) {
      const {done, value} = await reader.read();
      if (done) break;
      length += value.byteLength;
      if (length > max) {
        await reader.cancel();
        throw new RangeError("Body too large");
      }
      parts.push(value);
    }
    const data = new Uint8Array(length);
    let offset = 0;
    for (const part of parts) {
      data.set(part, offset);
      offset += part.byteLength;
    }
    return new TextDecoder("utf-8", {fatal: true}).decode(data);
  } finally {
    reader.releaseLock();
  }
}
function readObject(text) {
  const v = JSON.parse(text);
  if (!v || typeof v !== "object" || Array.isArray(v)) throw new TypeError("Expected JSON object");
  return v;
}
function targetOrigin(env) {
  const uri = new URL(env.PRIVATE_DEVICES_ORIGIN);
  if (uri.protocol !== "https:" || uri.username || uri.password ||
      uri.pathname !== "/" || uri.search || uri.hash) throw new TypeError("Invalid upstream origin");
  return uri.origin;
}

export async function handleAgentRelay(request, env, fetchUpstream = fetch) {
  const uri = new URL(request.url);
  // No arbitrary or user-selected upstream URLs. A query string is never forwarded.
  if (!AGENT_PATHS.has(uri.pathname) || uri.search) return reply(404, {error: "Not found"});
  if (request.method !== "POST") return reply(405, {error: "POST required"});
  const deviceToken = request.headers.get("X-Device-Token") || "";
  if (!/^[0-9a-f]{64}$/.test(deviceToken)) return reply(401, {error: "Missing or invalid device credential"});
  if (!isJson(request.headers)) return reply(415, {error: "Expected application/json"});
  const declared = request.headers.get("content-length");
  if (declared !== null && (!/^\d+$/.test(declared) || Number(declared) > MAX_BODY))
    return reply(413, {error: "Request too large"});
  let data;
  try {
    data = readObject(await readBounded(request.body, MAX_BODY));
  } catch (e) {
    return e instanceof RangeError ? reply(413, {error: "Request too large"}) : reply(400, {error: "Expected JSON object"});
  }
  // The platform authorization credential stays in this Worker environment.
  // Do not log it, expose it in responses, or trust inbound identity/auth headers.
  let origin;
  const secret = env.SITES_SERVICE_BEARER;
  try {
    origin = targetOrigin(env);
    if (origin === uri.origin || typeof secret !== "string" || !secret ||
        secret.length > 4096 || /\s/.test(secret)) return upstreamDown();
  } catch {
    return upstreamDown();
  }
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), 8000);
  try {
    const upstream = await fetchUpstream(origin + uri.pathname, {
      method: "POST",
      redirect: "manual",
      signal: abort.signal,
      headers: {
        "Content-Type": "application/json",
        "X-Device-Token": deviceToken,
        "OAI-Sites-Authorization": "Bearer " + secret
      },
      body: JSON.stringify(data)
    });
    // Never forward redirects, response headers, gateway HTML or platform errors.
    if (upstream.status >= 300 && upstream.status < 400) return upstreamDown();
    if (!isJson(upstream.headers)) return upstreamDown();
    const raw = await readBounded(upstream.body, MAX_REPLY);
    if (raw.includes(secret)) return upstreamDown();
    const result = readObject(raw);
    if (upstream.status === 401) {
      // Invalid device credentials must stop an agent. If platform authorization
      // is broken instead, return a retryable failure, not a device revocation.
      return DEVICE_ERRORS.has(result.error) ? reply(401, {error: result.error}) : upstreamDown();
    }
    if (upstream.status === 400 || upstream.status === 409)
      return reply(upstream.status, {error: upstream.status === 409 ? "Job no longer available" : "Invalid agent request"});
    if (upstream.status !== 200) return upstreamDown();
    if (uri.pathname === "/api/agent/poll") {
      if (typeof result.device_id !== "string" || !Object.hasOwn(result, "job")) return upstreamDown();
      return reply(200, result);
    }
    return result.ok === true ? reply(200, {ok: true}) : upstreamDown();
  } catch {
    // Do not retry in the relay: an interrupted start or result might have applied.
    return upstreamDown();
  } finally {
    clearTimeout(timer);
  }
}
export default {fetch(request, env) { return handleAgentRelay(request, env); }};
