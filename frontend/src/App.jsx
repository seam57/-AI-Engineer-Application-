import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, getApiKey, setApiKey } from "./api.js";

const ACTIVE = ["queued", "processing"];
const FIELDS = [["invoice_number", "Invoice no."], ["invoice_date", "Invoice date"], ["supplier_name", "Supplier"],
  ["customer_name", "Customer"], ["subtotal", "Subtotal"], ["tax", "Tax"], ["total", "Total"], ["currency", "Currency"]];
const NUMERIC = ["subtotal", "tax", "total"];

const Badge = ({ s }) => <span className={`badge ${s}`}>{s.replace("_", " ")}</span>;
const Bar = ({ v }) => <div className="bar"><div style={{ width: `${v || 0}%` }} /></div>;

function useDocs(params, enabled = true) {
  const [data, setData] = useState({ items: [], total: 0 });
  const [err, setErr] = useState(null);
  const load = useCallback(() => api.list(params).then((d) => { setData(d); setErr(null); }).catch((e) => setErr(e.message)),
    [JSON.stringify(params)]);
  useEffect(() => { if (enabled) load(); }, [load, enabled]);
  useEffect(() => {  // poll while anything is queued/processing
    if (!enabled || !data.items.some((d) => ACTIVE.includes(d.status))) return;
    const t = setInterval(load, 1500);
    return () => clearInterval(t);
  }, [data, load, enabled]);
  return { ...data, err, reload: load };
}

function Upload({ onUploaded }) {
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState([]);
  const [err, setErr] = useState(null);
  const input = useRef();
  const send = async (files) => {
    if (!files.length) return;
    setBusy(true); setErr(null);
    try { const r = await api.upload([...files]); setResults(r.results); onUploaded(); } catch (e) { setErr(e.message); }
    setBusy(false);
  };
  return (
    <div className="card">
      <div className="drop" onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); send(e.dataTransfer.files); }}
        onClick={() => input.current.click()}>
        {busy ? "Uploading…" : "Drop files here or click to choose (PDF, JPG, PNG, TIFF, XLSX, XLS, CSV)"}
        <input ref={input} type="file" multiple hidden accept=".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv"
          onChange={(e) => { send(e.target.files); e.target.value = ""; }} />
      </div>
      {err && <p className="err">{err}</p>}
      {results.length > 0 && (
        <table><thead><tr><th>File</th><th>Result</th></tr></thead><tbody>
          {results.map((r, i) => (
            <tr key={i}><td>{r.filename}</td>
              <td>{r.duplicate_file ? `Already uploaded (document #${r.document_id})` : r.accepted ? `Queued as #${r.document_id}` : <span className="err">{r.error}</span>}</td></tr>
          ))}</tbody></table>)}
    </div>
  );
}

function Documents({ onOpen, refreshKey }) {
  const [f, setF] = useState({ status: "", needs_review: "", supplier: "" });
  const params = { ...f, limit: 100, _k: refreshKey };
  const { items, total, err, reload } = useDocs(params);
  const [stats, setStats] = useState(null);
  useEffect(() => { api.stats().then(setStats).catch(() => {}); }, [items]);
  const active = items.filter((d) => ACTIVE.includes(d.status));
  const avg = active.length ? Math.round(active.reduce((a, d) => a + (d.progress || 0), 0) / active.length) : 100;
  return (
    <div className="card">
      {stats && <div className="stats">
        <span>Total <b>{stats.total}</b></span>
        <span>Success rate <b>{stats.success_rate == null ? "–" : `${(stats.success_rate * 100).toFixed(0)}%`}</b></span>
        <span>Failed <b>{stats.by_status.failed || 0}</b></span>
        <span>Needs review <b>{stats.by_status.needs_review || 0}</b></span>
        <span>Avg time <b>{stats.avg_processing_ms ? `${(stats.avg_processing_ms / 1000).toFixed(1)}s` : "–"}</b></span>
      </div>}
      {active.length > 0 && <div className="batch">Processing {active.length} document(s) <Bar v={avg} /></div>}
      <div className="filters">
        <select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}>
          <option value="">All statuses</option>
          {["queued", "processing", "done", "needs_review", "failed"].map((s) => <option key={s}>{s}</option>)}
        </select>
        <select value={f.needs_review} onChange={(e) => setF({ ...f, needs_review: e.target.value })}>
          <option value="">Any review state</option><option value="true">Needs review</option><option value="false">No review needed</option>
        </select>
        <input placeholder="Supplier…" value={f.supplier} onChange={(e) => setF({ ...f, supplier: e.target.value })} />
        <button onClick={() => api.reprocessFailed().then(reload)}>Retry all failed</button>
      </div>
      {err && <p className="err">{err}</p>}
      <table>
        <thead><tr><th>#</th><th>File</th><th>Status</th><th>Progress</th><th>Invoice</th><th>Supplier</th><th>Total</th><th>Time</th></tr></thead>
        <tbody>
          {items.map((d) => (
            <tr key={d.id} className="row" onClick={() => onOpen(d.id)}>
              <td>{d.id}</td><td>{d.filename}</td>
              <td><Badge s={d.status} />{d.needs_review && d.status === "done" ? " ⚠" : ""}</td>
              <td>{ACTIVE.includes(d.status) ? <><Bar v={d.progress} /><small>{d.stage}</small></> : d.error ? <small className="err">{d.error.slice(0, 60)}</small> : ""}</td>
              <td>{d.summary?.invoice_number}{d.invoice_count > 1 ? ` (+${d.invoice_count - 1})` : ""}</td>
              <td>{d.summary?.supplier_name}</td>
              <td>{d.summary?.total != null ? `${d.summary.currency || ""} ${d.summary.total}` : ""}</td>
              <td>{d.processing_ms ? `${(d.processing_ms / 1000).toFixed(1)}s` : ""}</td>
            </tr>))}
          {!items.length && <tr><td colSpan="8" className="muted">No documents yet.</td></tr>}
        </tbody>
      </table>
      <small className="muted">{total} document(s)</small>
    </div>
  );
}

function InvoiceForm({ inv, onSaved }) {
  const init = () => ({ ...Object.fromEntries(FIELDS.map(([k]) => [k, inv[k] ?? ""])), line_items: inv.line_items || [] });
  const [form, setForm] = useState(init);
  const [err, setErr] = useState(null);
  const [saving, setSaving] = useState(false);
  useEffect(() => setForm(init()), [inv.id, inv.corrected, inv.needs_review, inv.total, inv.reviewed]);
  const conf = inv.field_confidence || {};
  const save = async (approve) => {
    setSaving(true); setErr(null);
    const body = { approve, line_items: form.line_items.map((l) => ({
      description: l.description || null, quantity: l.quantity === "" ? null : Number(l.quantity),
      unit_price: l.unit_price === "" ? null : Number(l.unit_price), line_total: l.line_total === "" ? null : Number(l.line_total) })) };
    FIELDS.forEach(([k]) => { const v = form[k]; body[k] = v === "" ? null : NUMERIC.includes(k) ? Number(v) : v; });
    try { await api.patchInvoice(inv.id, body); onSaved(); } catch (e) { setErr(e.message); }
    setSaving(false);
  };
  const setItem = (i, k, v) => setForm({ ...form, line_items: form.line_items.map((l, j) => (j === i ? { ...l, [k]: v } : l)) });
  return (
    <div className="invoice">
      <h4>Invoice #{inv.id} {inv.needs_review ? <span className="badge needs_review">needs review</span> : <span className="badge done">ok</span>}
        {inv.reviewed && <span className="badge done">approved</span>} {inv.corrected && <span className="badge processing">corrected</span>}</h4>
      <small className="muted">{inv.extraction_method} · {inv.source_ref}{inv.source_confidence != null ? ` · OCR ${(inv.source_confidence * 100).toFixed(0)}%` : ""}</small>
      {inv.issues.length > 0 && <ul className="issues">{inv.issues.map((i) => (
        <li key={i.id} className={i.severity}><b>{i.code}</b>{i.field ? ` (${i.field})` : ""}: {i.message}</li>))}</ul>}
      <div className="grid">
        {FIELDS.map(([k, label]) => (
          <label key={k} className={inv.issues.some((i) => i.field === k && i.severity === "error") ? "bad" : ""}>
            {label}{conf[k] != null && <small> ({Math.round(conf[k] * 100)}%)</small>}
            <input value={form[k]} onChange={(e) => setForm({ ...form, [k]: e.target.value })} placeholder="(not found)" />
          </label>))}
      </div>
      <table className="items"><thead><tr><th>Description</th><th>Qty</th><th>Unit price</th><th>Line total</th><th /></tr></thead><tbody>
        {form.line_items.map((l, i) => (
          <tr key={i}>
            {["description", "quantity", "unit_price", "line_total"].map((k) => (
              <td key={k}><input value={l[k] ?? ""} onChange={(e) => setItem(i, k, e.target.value)} /></td>))}
            <td><button onClick={() => setForm({ ...form, line_items: form.line_items.filter((_, j) => j !== i) })}>✕</button></td>
          </tr>))}
      </tbody></table>
      <button onClick={() => setForm({ ...form, line_items: [...form.line_items, { description: "", quantity: "", unit_price: "", line_total: "" }] })}>+ Line</button>
      {err && <p className="err">{err}</p>}
      <div className="actions">
        <button disabled={saving} onClick={() => save(false)}>Save &amp; re-validate</button>
        <button disabled={saving} className="primary" onClick={() => save(true)}>Save &amp; approve</button>
      </div>
    </div>
  );
}

function Detail({ id, onClose }) {
  const [d, setD] = useState(null);
  const [text, setText] = useState(null);
  const [err, setErr] = useState(null);
  const load = useCallback(() => api.get(id).then(setD).catch((e) => setErr(e.message)), [id]);
  useEffect(() => { setD(null); setText(null); load(); }, [load]);
  useEffect(() => {
    if (!d || !ACTIVE.includes(d.status)) return;
    const t = setInterval(load, 1500);
    return () => clearInterval(t);
  }, [d, load]);
  return (
    <div className="drawer">
      <button className="close" onClick={onClose}>✕</button>
      {err && <p className="err">{err}</p>}
      {!d ? <p>Loading…</p> : <>
        <h3>{d.filename} <Badge s={d.status} /></h3>
        <small className="muted">{d.page_count ?? "?"} page(s) · {d.extraction_method || "–"} · attempts {d.attempts}{d.processing_ms ? ` · ${(d.processing_ms / 1000).toFixed(1)}s` : ""}</small>
        {ACTIVE.includes(d.status) && <><Bar v={d.progress} /><small>{d.stage}</small></>}
        {d.error && <p className="err">Failed: {d.error}</p>}
        {d.note && <p className="warn">{d.note}</p>}
        <div className="actions">
          <button onClick={() => api.openFile(d.id)}>View original</button>
          {!ACTIVE.includes(d.status) && <button onClick={() => api.reprocess(d.id).then(load)}>Reprocess</button>}
          <button onClick={() => api.text(d.id).then(setText)}>Show extracted text</button>
        </div>
        {d.invoices.map((inv) => <InvoiceForm key={inv.id} inv={inv} onSaved={load} />)}
        {text && <pre className="text">{text.text}{text.length > text.text.length ? "\n… (truncated)" : ""}</pre>}
        <h4>Processing history</h4>
        <ul className="events">{d.events.map((e) => (
          <li key={e.id}><b>{e.stage}</b> <Badge s={e.status === "ok" ? "done" : e.status === "error" ? "failed" : e.status} />
            {e.duration_ms != null && ` ${e.duration_ms}ms`} <small>{new Date(e.created_at).toLocaleTimeString()}</small>
            {e.message && <div className="muted">{e.message.slice(0, 200)}</div>}</li>))}</ul>
      </>}
    </div>
  );
}

function Search({ onOpen }) {
  const [q, setQ] = useState("");
  const [mode, setMode] = useState("hybrid");
  const [flt, setFlt] = useState({ supplier: "", currency: "", date_from: "", date_to: "", min_total: "", max_total: "" });
  const [res, setRes] = useState(null);
  const [err, setErr] = useState(null);
  const go = (e) => { e?.preventDefault(); if (!q.trim()) return; setErr(null);
    api.search({ q, mode, ...flt }).then(setRes).catch((x) => setErr(x.message)); };
  return (
    <div className="card">
      <form onSubmit={go} className="filters">
        <input className="wide" placeholder="Search text, invoice number, supplier…" value={q} onChange={(e) => setQ(e.target.value)} />
        <select value={mode} onChange={(e) => setMode(e.target.value)}>
          <option value="hybrid">Hybrid</option><option value="keyword">Keyword</option><option value="semantic">Semantic</option></select>
        <button className="primary">Search</button>
      </form>
      <div className="filters">
        {[["supplier", "Supplier"], ["currency", "Currency"], ["date_from", "From (YYYY-MM-DD)"], ["date_to", "To (YYYY-MM-DD)"], ["min_total", "Min total"], ["max_total", "Max total"]].map(([k, p]) => (
          <input key={k} placeholder={p} value={flt[k]} onChange={(e) => setFlt({ ...flt, [k]: e.target.value })} />))}
      </div>
      {err && <p className="err">{err}</p>}
      {res && <p className="muted">{res.count} result(s)</p>}
      {res?.results.map((r) => (
        <div key={r.document.id} className="hit" onClick={() => onOpen(r.document.id)}>
          <b>{r.document.filename}</b> <Badge s={r.document.status} /> <small className="muted">{r.match}{r.score != null ? ` · ${r.score}` : ""}</small>
          <div>{r.document.summary?.invoice_number} {r.document.summary?.supplier_name} {r.document.summary?.total != null ? `· ${r.document.summary.currency || ""} ${r.document.summary.total}` : ""}</div>
          <small className="muted">{r.snippet}</small>
        </div>))}
    </div>
  );
}

export default function App() {
  const [tab, setTab] = useState("documents");
  const [open, setOpen] = useState(null);
  const [k, setK] = useState(0);
  const [key, setKey] = useState(getApiKey());
  return (
    <div className="app">
      <header>
        <h1>📄 Document Intelligence</h1>
        <nav>{["upload", "documents", "search"].map((t) => (
          <button key={t} className={tab === t ? "active" : ""} onClick={() => setTab(t)}>{t}</button>))}</nav>
        <input className="key" type="password" title="API key" value={key} onChange={(e) => { setKey(e.target.value); setApiKey(e.target.value); }} />
      </header>
      <main>
        {tab === "upload" && <Upload onUploaded={() => { setK(k + 1); setTab("documents"); }} />}
        {tab === "documents" && <Documents onOpen={setOpen} refreshKey={k} />}
        {tab === "search" && <Search onOpen={setOpen} />}
      </main>
      {open && <Detail id={open} onClose={() => setOpen(null)} />}
    </div>
  );
}
