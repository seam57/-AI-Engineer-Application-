const BASE = import.meta.env.VITE_API_URL || "/api";
let apiKey = localStorage.getItem("apiKey") || import.meta.env.VITE_API_KEY || "dev-key";

export const setApiKey = (k) => { apiKey = k; localStorage.setItem("apiKey", k); };
export const getApiKey = () => apiKey;

async function req(path, opts = {}) {
  const res = await fetch(BASE + path, { ...opts, headers: { "X-API-Key": apiKey, ...(opts.headers || {}) } });
  if (!res.ok) {
    let msg = res.statusText;
    try { const j = await res.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch {}
    throw new Error(`${res.status}: ${msg}`);
  }
  return res.status === 204 ? null : res.json();
}
const qs = (o) => new URLSearchParams(Object.entries(o).filter(([, v]) => v !== "" && v != null)).toString();

export const api = {
  upload: (files) => { const fd = new FormData(); files.forEach((f) => fd.append("files", f)); return req("/documents", { method: "POST", body: fd }); },
  list: (p) => req("/documents?" + qs(p)),
  get: (id) => req(`/documents/${id}`),
  text: (id) => req(`/documents/${id}/text?limit=20000`),
  reprocess: (id) => req(`/documents/${id}/reprocess`, { method: "POST" }),
  reprocessFailed: () => req("/documents/reprocess-failed", { method: "POST" }),
  patchInvoice: (id, body) => req(`/invoices/${id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  search: (p) => req("/search?" + qs(p)),
  stats: () => req("/stats"),
  openFile: async (id) => {
    const res = await fetch(`${BASE}/documents/${id}/file`, { headers: { "X-API-Key": apiKey } });
    if (!res.ok) throw new Error("Could not download file");
    window.open(URL.createObjectURL(await res.blob()), "_blank");
  },
};
