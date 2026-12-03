// Manage API client. Relative URLs: nginx (prod) or the Vite proxy (dev) routes /api.

async function request(method, path, body) {
  const res = await fetch(`/api${path}`, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
    credentials: "same-origin",
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      detail = (await res.json()).detail || detail;
    } catch {
      // Not JSON: a proxy login's own 401 (AUTH_MODE=proxy, e.g. the Authelia
      // session ran out). Reloading the page sends the browser to the portal.
      if (res.status === 401) window.location.reload();
    }
    throw new Error(typeof detail === "string" ? detail : `HTTP ${res.status}`);
  }
  return res.json();
}

function query(params) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (Array.isArray(value)) value.forEach((v) => search.append(key, v));
    else if (value !== undefined && value !== null && value !== "" && value !== false) search.set(key, value);
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export const api = {
  // { before, tags, tagMode, q, inbox, trash, day }
  listCaptures: ({ tagMode, ...rest } = {}) => request("GET", `/captures${query({ ...rest, tag_mode: tagMode })}`),
  calendar: (month) => request("GET", `/captures/calendar${query({ month })}`),
  updateCapture: (id, changes) => request("PATCH", `/captures/${id}`, changes),
  trashCapture: (id) => request("DELETE", `/captures/${id}`),
  restoreCapture: (id) => request("POST", `/captures/${id}/restore`),
  purgeCapture: (id) => request("DELETE", `/captures/${id}?permanent=true`),
  audioUrl: (id) => `/api/captures/${id}/audio`,
  getCapture: (id) => request("GET", `/captures/${id}`),

  listTranscripts: (captureId) => request("GET", `/captures/${captureId}/transcripts`),
  // { engine, model, language } (all optional) -> the queued job
  transcribe: (captureId, options) => request("POST", `/captures/${captureId}/transcripts`, options),
  updateTranscript: (id, changes) => request("PATCH", `/transcripts/${id}`, changes),
  deleteTranscript: (id) => request("DELETE", `/transcripts/${id}`),
  listJobs: (captureId) => request("GET", `/jobs${query({ capture: captureId })}`),
  engines: () => request("GET", "/engines"),
  getSettings: () => request("GET", "/settings"),
  updateSettings: (changes) => request("PATCH", "/settings", changes),
  transcribeMissing: () => request("POST", "/transcribe-missing"),

  listTags: () => request("GET", "/tags"),
  createTag: (tag) => request("POST", "/tags", tag),
  updateTag: (id, changes) => request("PATCH", `/tags/${id}`, changes),
  deleteTag: (id) => request("DELETE", `/tags/${id}`),
  mergeTag: (id, into) => request("POST", `/tags/${id}/merge`, { into }),

  listDevices: () => request("GET", "/devices"),
  createPairingCode: () => request("POST", "/devices/pairing"),
  revokeDevice: (id) => request("DELETE", `/devices/${id}`),
};
