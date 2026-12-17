// Only this file talks to the server.
export async function getSession() {
  const response = await fetch("/api/session", { signal: AbortSignal.timeout(8000) });
  if (!response.ok) throw new Error("server error");
  return response.json();
}

export async function getState() {
  const response = await fetch("/api/state", { signal: AbortSignal.timeout(8000) });
  if (response.status === 401) return null;       // logged out
  if (!response.ok) throw new Error("server error");
  return response.json();
}

export async function getDiagnostics() {
  const started = performance.now();
  const response = await fetch("/api/diagnostics", { signal: AbortSignal.timeout(5000) });
  if (!response.ok) throw new Error("server error");
  return { ...(await response.json()), browser_ms: Math.round(performance.now() - started) };
}

export async function post(path, body = {}) {
  let response;
  try {
    response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-AlgoTrade": "1" },
      body: JSON.stringify(body),
    });
  } catch {
    return { ok: false, error: "Server not reachable" };
  }
  const data = await response.json().catch(() => ({}));
  return { ...data, ok: response.ok };
}
