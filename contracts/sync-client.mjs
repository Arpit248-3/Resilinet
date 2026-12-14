// Shared v1 wire adapter. The PWA owns its outbox, protected secrets and UI.
// Supply one operation and identity per batch. Never persist a bearer in the queue.
const retryable = new Set(["awaiting_sync", "pending_dependency", "saved_locally"]);
const MAX_ATTEMPTS = 6;
export const REQUEST_TIMEOUT_MS = 15000;
export const CLAIM_LEASE_MS = REQUEST_TIMEOUT_MS + 10000;

export const HONEST_STATES = Object.freeze({
  saved_locally: "Saved locally",
  awaiting_sync: "Awaiting synchronization",
  sync_in_progress: "Synchronization in progress",
  received_by_server: "Received by server",
  analysis_pending: "Analysis pending",
  under_assessment: "Under assessment",
  response_assigned: "Response assigned",
  response_in_progress: "Response in progress",
  partially_fulfilled: "Partially fulfilled",
  resolved: "Resolved",
});

export function deriveHonestState(row, serverStatus = null) {
  if (!row) return null;
  if (row.state === "saved_locally") return HONEST_STATES.saved_locally;
  if (row.state === "awaiting_sync" || row.state === "pending_dependency") {
    return HONEST_STATES.awaiting_sync;
  }
  if (row.state === "sync_in_progress") return HONEST_STATES.sync_in_progress;
  if (row.state === "received_by_server") {
    if (!serverStatus) return HONEST_STATES.received_by_server;
    if (serverStatus.incident_state === "resolved") return HONEST_STATES.resolved;
    if (serverStatus.incident_state === "partially_fulfilled") {
      return HONEST_STATES.partially_fulfilled;
    }
    if (
      serverStatus.assignment_state === "response_in_progress" ||
      serverStatus.incident_state === "response_in_progress"
    ) {
      return HONEST_STATES.response_in_progress;
    }
    if (serverStatus.assignment_state === "response_assigned") {
      return HONEST_STATES.response_assigned;
    }
    if (
      serverStatus.processing_status === "processing" ||
      serverStatus.status === "assessed" ||
      serverStatus.incident_state === "assessing_needs" ||
      serverStatus.incident_state === "response_pending"
    ) {
      return HONEST_STATES.under_assessment;
    }
    if (serverStatus.processing_status === "pending" || serverStatus.status === "received") {
      return HONEST_STATES.analysis_pending;
    }
    return HONEST_STATES.received_by_server;
  }
  return row.state;
}

export function due(row, now = Date.now(), manual = false) {
  if (row.state === "sync_in_progress") return (row.leaseUntil ?? 0) <= now;
  if (row.state === "retry_paused" || row.state === "authentication_required") return manual;
  if (!retryable.has(row.state)) return false;
  return manual || (row.retryAt ?? 0) <= now;
}

function parseRetryAfter(headerValue) {
  if (headerValue == null) return 0;
  const trimmed = String(headerValue).trim();
  if (!trimmed) return 0;
  if (/^\d+(?:\.\d+)?$/.test(trimmed)) return Math.max(0, Number(trimmed));
  const parsed = Date.parse(trimmed);
  if (Number.isFinite(parsed)) return Math.max(0, (parsed - Date.now()) / 1000);
  return 0;
}

function wait(row, code, seconds, pending = false) {
  const attempts = (row.attempts ?? 0) + 1;
  const cap = Math.min(300, 2 ** Math.min(attempts, 9));
  const jitter = cap * (0.5 + Math.random() / 2);
  const delay = Math.max(Number.isFinite(seconds) ? seconds : 0, jitter);
  const state = attempts >= MAX_ATTEMPTS ? "retry_paused"
    : pending ? "pending_dependency" : "awaiting_sync";
  return {
    state,
    code,
    attempts,
    retryAt: Date.now() + Math.ceil(delay * 1000),
    claim: null,
    leaseUntil: null,
  };
}

function interpret(row, result, index) {
  const id = row.event.event_id;
  if (result?.index !== index || result.event_id !== id) return wait(row, "bad_response", 0);
  switch (result.status) {
    case "accepted":
    case "duplicate":
      if (result.server_ref !== id || !Number.isFinite(Date.parse(result.received_at)) ||
          (row.event.event_type !== "delivery" && !result.job_id)) {
        return wait(row, "missing_ack", 0);
      }
      return {
        state: "received_by_server",
        acknowledgement: result,
        claim: null,
        leaseUntil: null,
      };
    case "invalid":
    case "conflict":
    case "authentication_required":
      return { state: result.status, code: result.error_code, claim: null, leaseUntil: null };
    case "pending_dependency":
    case "retryable_error":
      return wait(row, result.error_code, result.retry_after_seconds,
                  result.status === "pending_dependency");
    default:
      return wait(row, "bad_response", 0);
  }
}

export async function transmit({ disasterId, rows, token, getCapability, clientId,
                                 send = fetch, url = "/api/sync" }) {
  if (!rows.length || rows.length > 50) throw new RangeError("Batch size must be 1–50");
  // Partition pre-flight failures per row so an unauthenticated or missing-proof item never blocks valid neighbors.
  const outcomes = new Array(rows.length);
  const sendIndices = [];
  const events = [];
  for (let i = 0; i < rows.length; i++) {
    const row = rows[i];
    const item = { ...row.event, retry_count: row.attempts ?? 0, batch_position: events.length };
    if (!token && item.event_type !== "delivery") {
      if (!row.guest) {
        outcomes[i] = { state: "authentication_required", code: "unauthorized", claim: null, leaseUntil: null };
        continue;
      }
      item.capability_token = await getCapability(item.event_id);
      if (!item.capability_token) {
        outcomes[i] = { state: "conflict", code: "missing_proof", claim: null, leaseUntil: null };
        continue;
      }
    } else if (!token && item.event_type === "delivery") {
      outcomes[i] = { state: "authentication_required", code: "unauthorized", claim: null, leaseUntil: null };
      continue;
    } else if (token && row.guest) {
      throw new Error("Send guest and account events separately");
    }
    sendIndices.push(i);
    events.push(item);
  }
  if (!events.length) return outcomes;

  const sentRows = sendIndices.map(i => rows[i]);
  const batch_id = crypto.randomUUID();
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = "Bearer " + token;
  if (clientId) headers["X-Client-Id"] = clientId;
  const body = JSON.stringify({ schema_version: 1, disaster_id: disasterId, batch_id, events });
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  let sentResults;
  try {
    const response = await send(url, { method: "POST", headers, body, signal: controller.signal,
                                      cache: "no-store", credentials: "omit", redirect: "error" });
    if (response.status === 401) {
      sentResults = sentRows.map(() => ({ state: "authentication_required", claim: null, leaseUntil: null }));
    } else if ((response.status === 413 || response.status === 422) && sentRows.length > 1) {
      const half = Math.floor(sentRows.length / 2);
      const part = subset => transmit({ disasterId, rows: subset, token, getCapability, clientId, send, url });
      sentResults = [...await part(sentRows.slice(0, half)), ...await part(sentRows.slice(half))];
    } else if ([400, 403, 404, 409, 413, 422].includes(response.status)) {
      sentResults = sentRows.map(() => ({
        state: "invalid",
        code: "http_" + response.status,
        claim: null,
        leaseUntil: null,
      }));
    } else if (!response.ok) {
      const retryAfter = parseRetryAfter(response.headers?.get?.("Retry-After"));
      sentResults = sentRows.map(row => wait(row, "temporary_http", retryAfter));
    } else {
      const data = await response.json();
      if (data.schema_version !== 1 || data.batch_id !== batch_id || data.disaster_id !== disasterId ||
          !Array.isArray(data.results) || data.results.length !== sentRows.length) {
        sentResults = sentRows.map(row => wait(row, "bad_response", 0));
      } else {
        sentResults = sentRows.map((row, idx) => interpret(row, data.results[idx], idx));
      }
    }
  } catch {
    sentResults = sentRows.map(row => wait(row, "network_error", 0));
  } finally {
    clearTimeout(timer);
  }
  sendIndices.forEach((origIdx, k) => { outcomes[origIdx] = sentResults[k]; });
  return outcomes;
}

export async function fetchReportStatus({
  disasterId,
  eventId,
  token = null,
  capabilityToken = null,
  details = true,
  send = fetch,
  baseUrl = "",
}) {
  if (token && capabilityToken) {
    throw new Error("Supply either bearer token or guest capability, never both");
  }
  const headers = {};
  if (token) headers.Authorization = "Bearer " + token;
  else if (capabilityToken) headers["X-Report-Capability"] = capabilityToken;
  const query = details ? "?details=true" : "";
  const url = `${baseUrl}/api/disasters/${disasterId}/reports/${eventId}/status${query}`;
  const response = await send(url, {
    method: "GET",
    headers,
    cache: "no-store",
    credentials: "omit",
    redirect: "error",
  });
  if (!response.ok) {
    return { ok: false, httpStatus: response.status };
  }
  return { ok: true, status: await response.json() };
}

export async function coordinate(lockName, fn) {
  if (!globalThis.navigator?.locks?.request) return fn(false);
  return globalThis.navigator.locks.request(lockName, { ifAvailable: true }, lock =>
    lock ? fn(true) : "busy"
  );
}

// Read due records on startup, at retry deadlines, on reconnect, and on manual retry.
// Persist before returning from flush. An offline browser need not fire any background event.
export function recovery(flush) {
  let timer;
  let running;
  let stopped = false;
  function pump(manual = false) {
    if (running || stopped) return running;
    clearTimeout(timer);
    running = Promise.resolve().then(() => flush(manual)).then(next => {
      if (Number.isFinite(next) && !stopped) {
        timer = setTimeout(() => pump(), Math.max(0, next - Date.now()));
      }
    }).finally(() => { running = undefined; });
    return running;
  }
  const online = () => pump();
  globalThis.addEventListener("online", online);
  return {
    start: online, retry: () => pump(true),
    stop() { stopped = true; clearTimeout(timer); globalThis.removeEventListener("online", online); }
  };
}
