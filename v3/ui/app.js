"use strict";

// All untrusted text (dataset names, URLs, notes come from papers and remote APIs)
// is rendered with textContent / createElement, never innerHTML.

const $ = (id) => document.getElementById(id);
const state = { previews: [], pollTimer: null, jobTimer: null, jobId: null, checked: new Set() };

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v;
    else node[k] = v;
  }
  for (const c of children) node.append(c);
  return node;
}

function humanBytes(n) {
  if (n == null) return "unknown size";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(n >= 10 || i === 0 ? 0 : 1)} ${units[i]}`;
}

async function api(path, options = {}) {
  const resp = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", "X-API-Key": $("apiKey").value, ...(options.headers || {}) },
  });
  const body = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(body.detail || `HTTP ${resp.status}`);
  return body;
}

function safeLink(url, label) {
  if (typeof url === "string" && url.startsWith("https://")) {
    return el("a", { href: url, target: "_blank", rel: "noopener noreferrer", textContent: label });
  }
  return document.createTextNode("");
}

// ---- search: keywords -> job -> live papers + datasets ----
async function startSearch() {
  const topic = $("topic").value.trim();
  if (topic.length < 3) { $("loadMsg").textContent = "Describe your project or type some keywords first."; return; }
  $("searchBtn").disabled = true;
  try {
    const known_papers = $("knownPapers").value.split("\n").map((s) => s.trim()).filter(Boolean).slice(0, 20);
    const job = await api("/search", { method: "POST", body: JSON.stringify({ topic, limit: Number($("limit").value), known_papers }) });
    $("jobId").value = job.job_id;
    followJob(job.job_id);
  } catch (e) {
    $("loadMsg").textContent = `Error: ${e.message}`;
  } finally {
    $("searchBtn").disabled = false;
  }
}

function loadExistingJob() {
  const id = $("jobId").value.trim();
  if (id) followJob(id);
}

function followJob(jobId) {
  clearInterval(state.jobTimer);
  state.jobId = jobId;
  state.checked = new Set();
  $("tabs").hidden = false;
  showTab("papers");
  const tick = async () => {
    try {
      const [papers, results] = await Promise.all([
        api(`/jobs/${encodeURIComponent(jobId)}/papers`),
        api(`/jobs/${encodeURIComponent(jobId)}/results`),
      ]);
      renderJobStatus(papers);
      renderPapers(papers.papers);
      renderResults(results.datasets);
      if (["completed", "failed"].includes(papers.status)) clearInterval(state.jobTimer);
    } catch (e) {
      $("loadMsg").textContent = `Error: ${e.message}`;
      clearInterval(state.jobTimer);
    }
  };
  tick();
  state.jobTimer = setInterval(tick, 3000);
}

function renderJobStatus(job) {
  const phase = { queued: "Queued", discovering: "Searching for papers...", processing: "Reading papers...", completed: "Done", failed: "Failed" }[job.status] || job.status;
  let text = `${phase} ${job.papers_done}/${job.papers_total} papers read`;
  if (job.papers_failed) text += `, ${job.papers_failed} failed`;
  if (job.error) text += ` - ${job.error}`;
  $("loadMsg").textContent = text;
  $("queries").textContent = job.queries && job.queries.length ? `Steps: ${job.queries.join("  |  ")}` : "";
}

function showTab(name) {
  for (const t of ["papers", "datasets"]) {
    $(`tab-${t}`).classList.toggle("active", t === name);
    $(`panel-${t}`).hidden = t !== name;
  }
}

// ---- tab 1: research papers ----
function renderPapers(papers) {
  $("tab-papers").textContent = `Research papers (${papers.length})`;
  const tbody = $("papersTable").querySelector("tbody");
  tbody.replaceChildren();
  papers.forEach((p, i) => {
    const titleCell = el("td", {});
    titleCell.append(p.url && p.url.startsWith("https://") ? safeLink(p.url, p.title || "(untitled)") : el("span", { textContent: p.title || "(untitled)" }));
    const meta = [(p.authors || []).slice(0, 3).join(", ") + ((p.authors || []).length > 3 ? " et al." : ""), p.venue].filter(Boolean).join(" - ");
    if (meta) titleCell.append(el("div", { class: "muted", textContent: meta }));
    if (p.abstract) {
      const details = el("details", {}, el("summary", { textContent: "Abstract" }), el("p", { class: "desc", textContent: p.abstract }));
      titleCell.append(details);
    }
    let found;
    if (p.status === "pending") found = el("span", { class: "muted", textContent: "reading..." });
    else if (p.status === "failed") found = el("span", { class: "error", textContent: p.error || "failed" });
    else if (!p.datasets.length) found = el("span", { class: "muted", textContent: "none named" });
    else found = el("span", { textContent: p.datasets.join("; ") });
    const read = p.text_used === "full text" ? "full text" : p.text_used === "abstract" ? "abstract only" : p.status === "pending" ? "" : "no text";
    if (p.found_by) titleCell.append(el("div", { class: "muted", textContent: `found by: ${p.found_by}` }));
    tbody.append(el("tr", {},
      el("td", { class: "muted", textContent: String(i + 1) }),
      titleCell,
      el("td", { textContent: (p.year ? String(p.year) : "-") + (p.relevance != null ? ` (${Math.round(p.relevance * 100)}%)` : "") }),
      el("td", { class: read === "full text" ? "" : "muted", textContent: read }),
      el("td", {}, found),
    ));
  });
}

// ---- tab 2: datasets (same flow as before) ----
function renderResults(datasets) {
  $("tab-datasets").textContent = `Datasets (${datasets.length})`;
  const tbody = $("resultsTable").querySelector("tbody");
  tbody.replaceChildren();
  for (const d of datasets) {
    const box = el("input", { type: "checkbox", disabled: !d.downloadable, checked: state.checked.has(d.dataset_id) });
    box.dataset.datasetId = d.dataset_id;
    box.addEventListener("change", () => {
      box.checked ? state.checked.add(d.dataset_id) : state.checked.delete(d.dataset_id);
      updatePreviewButton();
    });
    const nameCell = el("td", {}, el("div", { textContent: d.name }));
    if (d.url) nameCell.append(safeLink(d.url, d.downloadable ? "dataset page" : "open manually"));
    tbody.append(el("tr", {},
      el("td", {}, box),
      nameCell,
      el("td", {}, el("span", { class: `badge ${d.status}`, textContent: d.status || "?" })),
      el("td", { textContent: d.source || "-" }),
      el("td", { textContent: String(d.papers.length) }),
    ));
  }
  updatePreviewButton();
}
function selectedIds() {
  return [...state.checked];
}
function updatePreviewButton() { $("previewBtn").disabled = selectedIds().length === 0; }

// ---- step 2: preview (metadata only) ----
async function previewSelected() {
  try {
    const data = await api("/downloads/preview", { method: "POST", body: JSON.stringify({ dataset_ids: selectedIds() }) });
    state.previews = data.previews;
    renderPreviews();
  } catch (e) {
    alert(`Preview failed: ${e.message}`);
  }
}

function statsLine(stats) {
  return Object.entries(stats || {}).map(([k, v]) => `${k}: ${typeof v === "number" ? v.toLocaleString() : v}`).join("  |  ");
}

function section(title, ...children) {
  return el("div", { class: "sect" }, el("div", { class: "sect-title", textContent: title }), ...children);
}

function typeTable(summary) {
  const table = el("table", { class: "sub" }, el("thead", {}, el("tr", {},
    el("th", { textContent: "File type" }), el("th", { textContent: "Files" }), el("th", { textContent: "Size" }))));
  const body = el("tbody");
  for (const t of summary.by_type) {
    body.append(el("tr", {}, el("td", { textContent: t.ext }), el("td", { textContent: t.files.toLocaleString() }), el("td", { textContent: humanBytes(t.bytes) })));
  }
  if (summary.other_types > 0) body.append(el("tr", {}, el("td", { colSpan: 3, class: "muted", textContent: `...and ${summary.other_types} other file type(s)` })));
  table.append(body);
  return table;
}

function plainList(items) {
  const list = el("ul");
  for (const text of items) list.append(el("li", { textContent: text }));
  return list;
}

function renderPreviewCard(p) {
  const card = el("div", { class: "card" }, el("h3", { textContent: p.name || `dataset ${p.dataset_id}` }));
  if (p.url) card.append(safeLink(p.url, "Open the dataset page"));
  if (p.error) {
    card.append(el("div", { class: "error", textContent: p.error }));
    return card;
  }

  const more = p.size_is_lower_bound ? "+" : "";
  const about = p.about || {};
  const lines = [about.owner && `by ${about.owner}`, about.updated && `updated ${about.updated}`, statsLine(about.stats)].filter(Boolean);
  if (about.title && about.title.trim() !== p.name) card.append(el("div", { class: "muted", textContent: `Listed as: ${about.title}` }));
  if (about.description) card.append(el("p", { class: "desc", textContent: about.description }));
  if (lines.length) card.append(el("div", { class: "muted", textContent: lines.join("  |  ") }));
  if (about.tags && about.tags.length) card.append(el("div", { class: "muted", textContent: `Tags: ${about.tags.join(", ")}` }));

  card.append(el("div", { class: "headline", textContent:
    `${p.source}: ${p.file_count.toLocaleString()}${more} file(s), ${humanBytes(p.total_bytes)}${more}, license: ${p.license || "not stated"}` }));
  if (p.exceeds_limit) card.append(el("div", { class: "error", textContent: `Larger than the ${humanBytes(p.limit_bytes)} limit; it cannot be confirmed.` }));

  const s = p.summary;
  if (s) {
    card.append(section(`What is inside (${s.data_file_count.toLocaleString()} of ${p.file_count.toLocaleString()}${more} files look like data)`, typeTable(s)));
    if (s.largest.length) card.append(section("Largest files", plainList(s.largest.map((f) => `${f.name} (${humanBytes(f.size)})`))));
    if (s.top_level.length > 1) card.append(section("Folders", plainList(s.top_level.map((d) => `${d.name} - ${d.files.toLocaleString()} file(s)`))));
  }
  const shown = p.files.slice(0, 10);
  card.append(section("Sample of files", plainList([...shown.map((f) => `${f.name} (${humanBytes(f.size)})`),
    ...(p.file_count > shown.length ? [`...and ${(p.file_count - shown.length).toLocaleString()}${more} more`] : [])])));
  for (const n of p.notes) card.append(el("div", { class: "warn", textContent: n }));
  return card;
}

function renderPreviews() {
  const holder = $("previewCards");
  holder.replaceChildren();
  for (const p of state.previews) holder.append(renderPreviewCard(p));
  $("ackBox").checked = false;
  $("confirmBtn").disabled = true;
  $("previewPanel").hidden = false;
}
function confirmableIds() {
  return state.previews.filter((p) => p.request_id && !p.exceeds_limit).map((p) => p.request_id);
}

// ---- step 3: confirm + progress ----
async function confirmDownloads() {
  try {
    const data = await api("/downloads/confirm", {
      method: "POST",
      body: JSON.stringify({ request_ids: confirmableIds(), acknowledge_terms: $("ackBox").checked }),
    });
    const started = data.results.filter((r) => r.status === "confirmed").map((r) => r.request_id);
    const failed = data.results.filter((r) => r.error);
    if (failed.length) alert(failed.map((r) => r.error).join("\n"));
    $("previewPanel").hidden = true;
    startPolling(started);
  } catch (e) {
    alert(`Confirm failed: ${e.message}`);
  }
}

async function cancelPreviews() {
  for (const p of state.previews) {
    if (p.request_id) await api(`/downloads/${p.request_id}/cancel`, { method: "POST" }).catch(() => {});
  }
  state.previews = [];
  $("previewPanel").hidden = true;
}

function startPolling(ids) {
  $("progressPanel").hidden = false;
  clearInterval(state.pollTimer);
  const poll = async () => {
    const rows = await Promise.all(ids.map((id) => api(`/downloads/${id}`).catch((e) => ({ request_id: id, status: "failed", error: e.message }))));
    const list = $("progressList");
    list.replaceChildren();
    for (const r of rows) {
      const item = el("div", { class: "item" },
        el("div", {}, el("strong", { textContent: r.name || r.request_id }), document.createTextNode(" "),
          el("span", { class: `badge ${r.status}`, textContent: r.status })));
      const bar = el("progress", { max: r.total_bytes || 1, value: r.status === "completed" ? (r.total_bytes || 1) : r.bytes_downloaded });
      const sizeText = r.status === "completed" ? `${humanBytes(r.bytes_downloaded)} downloaded`
        : `${humanBytes(r.bytes_downloaded)}${r.total_bytes ? " of about " + humanBytes(r.total_bytes) : ""}`;
      item.append(bar, el("div", { class: "muted", textContent: sizeText }));
      if (r.location) item.append(el("div", { textContent: `Saved to: ${r.location}` }));
      if (r.error) item.append(el("div", { class: "error", textContent: r.error }));
      list.append(item);
    }
    if (rows.every((r) => ["completed", "failed", "cancelled"].includes(r.status))) clearInterval(state.pollTimer);
  };
  poll();
  state.pollTimer = setInterval(poll, 2000);
}

$("searchBtn").addEventListener("click", startSearch);
$("loadBtn").addEventListener("click", loadExistingJob);
$("tab-papers").addEventListener("click", () => showTab("papers"));
$("addBtn").addEventListener("click", async () => {
  const reference = $("addRef").value.trim();
  if (!reference || !state.jobId) return;
  $("addMsg").textContent = "Looking up...";
  try {
    const r = await api(`/jobs/${encodeURIComponent(state.jobId)}/papers`, { method: "POST", body: JSON.stringify({ reference }) });
    $("addMsg").textContent = `Added: ${r.title}`;
    $("addRef").value = "";
    followJob(state.jobId);
  } catch (e) { $("addMsg").textContent = `Could not add: ${e.message}`; }
});
$("uploadBtn").addEventListener("click", async () => {
  const f = $("pdfFile").files[0];
  if (!f || !state.jobId) return;
  $("addMsg").textContent = `Uploading ${f.name}...`;
  const form = new FormData();
  form.append("file", f);
  try {
    const resp = await fetch(`/jobs/${encodeURIComponent(state.jobId)}/uploads`, { method: "POST", headers: { "X-API-Key": $("apiKey").value }, body: form });
    const body = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(body.detail || `HTTP ${resp.status}`);
    $("addMsg").textContent = `Uploaded: ${body.title}${body.doi ? " (" + body.doi + ")" : ""}`;
    $("pdfFile").value = "";
    followJob(state.jobId);
  } catch (e) { $("addMsg").textContent = `Upload failed: ${e.message}`; }
});
$("tab-datasets").addEventListener("click", () => showTab("datasets"));
$("previewBtn").addEventListener("click", previewSelected);
$("confirmBtn").addEventListener("click", confirmDownloads);
$("cancelBtn").addEventListener("click", cancelPreviews);
$("ackBox").addEventListener("change", () => { $("confirmBtn").disabled = !$("ackBox").checked || confirmableIds().length === 0; });

const preset = new URLSearchParams(location.search).get("job");
if (preset) { $("jobId").value = preset; }
