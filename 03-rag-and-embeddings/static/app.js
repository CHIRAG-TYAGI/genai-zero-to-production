const remoteDot = document.getElementById("remoteDot");
const remoteStatusText = document.getElementById("remoteStatusText");
const statusMeta = document.getElementById("statusMeta");
const modelPill = document.getElementById("modelPill");
const chunksBadge = document.getElementById("chunksBadge");
const docsList = document.getElementById("docsList");

const dropzone = document.getElementById("dropzone");
const fileInput = document.getElementById("fileInput");
const forceReindex = document.getElementById("forceReindex");
const reindexBtn = document.getElementById("reindexBtn");
const uploadStatus = document.getElementById("uploadStatus");

const chatMessages = document.getElementById("chatMessages");
const welcomeCard = document.getElementById("welcomeCard");
const chatForm = document.getElementById("chatForm");
const chatInput = document.getElementById("chatInput");
const sendBtn = document.getElementById("sendBtn");
const newChatBtn = document.getElementById("newChatBtn");

const sourceDrawer = document.getElementById("sourceDrawer");
const drawerTitle = document.getElementById("drawerTitle");
const drawerMeta = document.getElementById("drawerMeta");
const drawerBody = document.getElementById("drawerBody");
const closeDrawerBtn = document.getElementById("closeDrawerBtn");

const toggleLogsBtn = document.getElementById("toggleLogsBtn");
const logsCount = document.getElementById("logsCount");
const logsPanel = document.getElementById("logsPanel");
const logsBody = document.getElementById("logsBody");
const logFilter = document.getElementById("logFilter");
const clearLogsBtn = document.getElementById("clearLogsBtn");
const collapseLogsBtn = document.getElementById("collapseLogsBtn");

let chatHistory = [];
let isBusy = false;
let logEntries = [];
let seenLogIds = new Set();

function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatMarkdown(raw) {
  const codeBlocks = [];
  let safe = escapeHtml(raw).replace(/```([\w-]*)\n([\s\S]*?)```/g, (_, _lang, code) => {
    const idx = codeBlocks.length;
    codeBlocks.push(`<pre><code>${code}</code></pre>`);
    return `@@CODEBLOCK_${idx}@@`;
  });

  safe = safe.replace(/`([^`\n]+)`/g, "<code>$1</code>");
  safe = safe.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");

  // Turn [filename, Page X] into clickable citation pills
  safe = safe.replace(
    /\[([^\]\n,]+?\.(?:pdf|md|txt)),\s*Page\s*(\d+)\]/gi,
    (_, src, page) =>
      `<button type="button" class="citation-pill" data-source="${src}" data-page="${page}">${src}, p.${page}</button>`
  );

  const lines = safe.split(/\r?\n/);
  const html = [];
  let inList = false;
  for (const line of lines) {
    const li = line.match(/^\s*[-*•]\s+(.*)$/);
    const numLi = line.match(/^\s*\d+\.\s+(.*)$/);
    if (li || numLi) {
      if (!inList) {
        html.push("<ul>");
        inList = true;
      }
      html.push(`<li>${(li || numLi)[1]}</li>`);
    } else {
      if (inList) {
        html.push("</ul>");
        inList = false;
      }
      if (line.trim()) {
        html.push(`<p>${line}</p>`);
      }
    }
  }
  if (inList) html.push("</ul>");

  let rendered = html.join("");
  codeBlocks.forEach((block, idx) => {
    rendered = rendered.replace(`@@CODEBLOCK_${idx}@@`, block);
  });
  return rendered || "<p></p>";
}

function setUploadStatus(text, kind = "") {
  uploadStatus.textContent = text;
  uploadStatus.className = `upload-status ${kind}`.trim();
}

function renderDocs(totalChunks, documents) {
  chunksBadge.textContent = `${totalChunks} chunk${totalChunks === 1 ? "" : "s"}`;
  if (!documents || !documents.length) {
    docsList.innerHTML = `<div class="empty-docs">No documents indexed yet. Upload a PDF above.</div>`;
    return;
  }

  docsList.innerHTML = documents
    .map(
      (doc) => `
      <div class="doc-item">
        <div class="doc-info">
          <div class="doc-name" title="${escapeHtml(doc.source)}">${escapeHtml(doc.source)}</div>
          <div class="doc-meta">${doc.chunks} chunk(s) • ${doc.size_kb} KB</div>
        </div>
        <div class="doc-actions">
          <button class="doc-btn" type="button" data-chunks-source="${escapeHtml(doc.source)}">Chunks</button>
          <button class="doc-btn" type="button" data-view-source="${escapeHtml(doc.source)}">View</button>
        </div>
      </div>`
    )
    .join("");
}

async function refreshHealthAndDocs() {
  try {
    const [healthRes, docsRes] = await Promise.all([
      fetch("/api/health"),
      fetch("/api/documents"),
    ]);
    const health = await healthRes.json();
    const docsData = await docsRes.json();

    modelPill.textContent = `Model: ${health.llm_model}`;
    if (health.remote_ok) {
      remoteDot.className = "dot dot-ok";
      remoteStatusText.textContent = "Remote GPU Connected";
      const vram = health.remote_info?.vram_gb ?? "?";
      statusMeta.textContent = `VRAM used: ${vram} GB • Qdrant: ${health.total_chunks} chunks`;
    } else {
      remoteDot.className = "dot dot-err";
      remoteStatusText.textContent = "Remote GPU Offline";
      statusMeta.textContent = health.remote_error || "Check .env MODAL_BASE_URL";
    }
    renderDocs(docsData.total_chunks, docsData.documents);
  } catch (err) {
    remoteDot.className = "dot dot-err";
    remoteStatusText.textContent = "Local Server Error";
    statusMeta.textContent = err.message;
  }
}

function formatNowTs() {
  const d = new Date();
  return d.toTimeString().slice(0, 8) + "." + String(d.getMilliseconds()).padStart(3, "0");
}

function matchesLogFilter(entry) {
  const f = logFilter.value;
  if (f === "error") return entry.level === "ERROR" || entry.level === "WARN" || entry.level === "WARNING";
  if (f === "tools") return ["mcp", "llm", "chat", "httpx"].includes(entry.source);
  if (f === "ingest") return ["upload", "ingest"].includes(entry.source);
  return true;
}

function renderLogs() {
  const visible = logEntries.filter(matchesLogFilter);
  logsCount.textContent = String(logEntries.length);
  logsBody.innerHTML = visible
    .map(
      (e) =>
        `<div class="log-line lvl-${escapeHtml(e.level)}">` +
        `<span class="log-ts">${escapeHtml(e.ts)}</span>` +
        `<span class="log-src">[${escapeHtml(e.source)}]</span>` +
        `<span class="log-msg">${escapeHtml(e.message)}</span>` +
        `</div>`
    )
    .join("");
  logsBody.scrollTop = logsBody.scrollHeight;
}

function pushLog(entry) {
  if (entry.id != null) {
    if (seenLogIds.has(entry.id)) return;
    seenLogIds.add(entry.id);
  }
  logEntries.push(entry);
  if (logEntries.length > 400) {
    logEntries = logEntries.slice(-400);
  }
  renderLogs();
}

function logUiClick(message) {
  pushLog({ ts: formatNowTs(), level: "INFO", source: "ui", message });
}

function connectLogStream() {
  const es = new EventSource("/api/logs/stream");
  es.onmessage = (event) => {
    try {
      const entry = JSON.parse(event.data);
      pushLog(entry);
    } catch (_err) {
      // ignore keepalive/malformed lines
    }
  };
  es.onerror = () => {
    // EventSource auto-reconnects
  };
}

async function uploadFiles(fileList) {
  if (!fileList || !fileList.length) return;
  const names = Array.from(fileList).map((f) => f.name).join(", ");
  logUiClick(`Upload clicked: ${names}`);
  const formData = new FormData();
  for (const file of fileList) {
    formData.append("files", file);
  }
  formData.append("force", forceReindex.checked ? "true" : "false");

  setUploadStatus(`Uploading & indexing ${fileList.length} file(s)...`, "busy");
  reindexBtn.disabled = true;
  try {
    const res = await fetch("/api/upload", { method: "POST", body: formData });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.detail || "Upload failed");
    }
    renderDocs(data.total_chunks, data.documents);
    setUploadStatus(`Indexed: ${data.uploaded.join(", ")}`, "ok");
    await refreshHealthAndDocs();
  } catch (err) {
    setUploadStatus(`Error: ${err.message}`, "err");
  } finally {
    reindexBtn.disabled = false;
    fileInput.value = "";
  }
}

async function openDocumentChunks(source) {
  logUiClick(`Chunks clicked: ${source}`);
  drawerTitle.textContent = `${source} — Chunking Inspector`;
  drawerMeta.textContent = "Loading exact chunks & split rules...";
  drawerBody.innerHTML = "Loading...";
  sourceDrawer.classList.remove("hidden");

  try {
    const res = await fetch(`/api/document-chunks?source=${encodeURIComponent(source)}`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Failed to load chunks");

    const cfg = data.chunking_config;
    drawerMeta.textContent = `${data.total_chunks} chunk(s) • hash ${String(data.doc_hash).slice(0, 12)}...`;

    const specHtml = `
      <div class="chunk-spec-card">
        <div><strong>Chunk Size:</strong> ${cfg.chunk_size} chars | <strong>Overlap:</strong> ${cfg.overlap} chars</div>
        <div><strong>Split Basis:</strong> ${escapeHtml(cfg.boundary_priority)}</div>
        <div><strong>Dedup:</strong> ${escapeHtml(cfg.dedup_method)}</div>
        <div><strong>Vectors:</strong> ${escapeHtml(cfg.vectors.join(" + "))}</div>
      </div>`;

    const cardsHtml = data.chunks
      .map((ch, idx) => {
        const tokens = (ch.top_sparse_tokens || [])
          .map((t) => `<span class="token-chip">${escapeHtml(t.token)} (${t.weight})</span>`)
          .join("");
        return `
          <div class="chunk-card">
            <div class="chunk-card-head">
              <span>#${idx + 1} • Page ${ch.page}, Chunk ${ch.chunk_index}</span>
              <span>${ch.char_len} chars • ${ch.sparse_unique_tokens} BM25 terms</span>
            </div>
            <div class="token-strip">${tokens}</div>
            <div class="chunk-card-text">${escapeHtml(ch.text)}</div>
          </div>`;
      })
      .join("");

    drawerBody.innerHTML = specHtml + (cardsHtml || "<div>No chunks indexed for this file yet.</div>");
  } catch (err) {
    drawerBody.textContent = `Failed to load chunks: ${err.message}`;
  }
}

function renderRagTraceCard(step, trace) {
  const tm = trace.timings_ms || {};
  const rerankBadge = trace.rerank_executed
    ? `<span class="step-pill ok">3. Reranker: YES (${tm.rerank} ms)</span>`
    : `<span class="step-pill skip">3. Reranker: SKIPPED</span>`;

  const sparseChips = (trace.sparse_tokens || [])
    .map((t) => `<span class="token-chip">${escapeHtml(t.token)} (tf=${t.tf}, w=${t.weight})</span>`)
    .join("");

  const renderProbes = (items) =>
    (items || []).length
      ? items
          .map(
            (p) =>
              `<div class="probe-row"><strong>#${p.rank}</strong> [${escapeHtml(p.source)} p.${p.page}] score=${p.score}<br><span style="color:var(--muted)">${escapeHtml(p.snippet)}...</span></div>`
          )
          .join("")
      : `<div class="probe-row" style="color:var(--muted)">No matches</div>`;

  const tableRows = (trace.rerank_table || [])
    .map((r) => {
      const moved = r.rrf_rank - r.final_rank;
      const moveTag = moved > 0 ? ` (+${moved})` : moved < 0 ? ` (${moved})` : "";
      return `
        <tr>
          <td>#${r.final_rank}</td>
          <td>#${r.rrf_rank}${moveTag}</td>
          <td>${r.rerank_score}</td>
          <td class="${r.kept ? "badge-kept" : "badge-drop"}">${r.kept ? "KEPT" : "DROPPED"}</td>
          <td><strong>${escapeHtml(r.source)} p.${r.page}</strong><br>${escapeHtml(r.snippet)}...</td>
        </tr>`;
    })
    .join("");

  const item = document.createElement("div");
  item.className = "trace-item";
  item.innerHTML = `
    <div class="trace-label">Step ${step} • Retrieval &amp; Reranking Breakdown</div>
    <div class="pipeline-steps">
      <span class="step-pill ok">1. Embed Query (${tm.embed ?? 0} ms)</span>
      <span class="step-pill ok">2. Qdrant RRF: ${trace.rrf_count} candidates (${tm.qdrant_rrf ?? 0} ms)</span>
      ${rerankBadge}
    </div>
    <div style="font-size:11.5px; color:var(--muted); margin-bottom:6px;">
      <strong>Why:</strong> ${escapeHtml(trace.rerank_reason)}
    </div>
    <div style="font-size:11px; color:var(--muted);">Query BM25 Sparse Tokens:</div>
    <div class="token-strip">${sparseChips || '<span style="color:var(--muted)">none</span>'}</div>
    <div class="probe-grid">
      <div class="probe-box">
        <div class="probe-title">Dense Top-5 (Semantic Cosine)</div>
        ${renderProbes(trace.dense_top)}
      </div>
      <div class="probe-box">
        <div class="probe-title">Sparse Top-5 (BM25 / IDF)</div>
        ${renderProbes(trace.sparse_top)}
      </div>
    </div>
    ${
      tableRows
        ? `<table class="rerank-table">
            <thead><tr><th>Final</th><th>RRF (Before)</th><th>Rerank Score</th><th>Decision</th><th>Passage</th></tr></thead>
            <tbody>${tableRows}</tbody>
          </table>`
        : ""
    }
  `;
  return item;
}

async function openSourcePage(source, page = 1) {
  logUiClick(`View clicked: ${source} (Page ${page})`);
  drawerTitle.textContent = source;
  drawerMeta.textContent = `Page ${page}`;
  drawerBody.textContent = "Loading passage...";
  sourceDrawer.classList.remove("hidden");

  try {
    const res = await fetch(
      `/api/document-page?source=${encodeURIComponent(source)}&page=${encodeURIComponent(page)}`
    );
    const data = await res.json();
    drawerBody.textContent = data.content || "No content found.";
  } catch (err) {
    drawerBody.textContent = `Failed to load page: ${err.message}`;
  }
}

function appendUserMessage(text) {
  if (welcomeCard) welcomeCard.style.display = "none";
  const wrapper = document.createElement("div");
  wrapper.className = "msg msg-user";
  wrapper.innerHTML = `<div class="msg-bubble">${escapeHtml(text)}</div>`;
  chatMessages.appendChild(wrapper);
  chatMessages.scrollTop = chatMessages.scrollHeight;
}

function createAssistantTurnUI() {
  const wrapper = document.createElement("div");
  wrapper.className = "msg msg-assistant";

  const bubble = document.createElement("div");
  bubble.className = "msg-bubble";

  const traceBox = document.createElement("details");
  traceBox.className = "trace-box";
  traceBox.innerHTML = `
    <summary>Agent Execution Trace (thinking &amp; MCP tools)</summary>
    <div class="trace-items"></div>
  `;
  const traceItems = traceBox.querySelector(".trace-items");

  const statusLine = document.createElement("div");
  statusLine.className = "typing-indicator";
  statusLine.textContent = "Thinking & checking MCP tools...";

  const answerBody = document.createElement("div");
  answerBody.className = "answer-body";

  bubble.appendChild(traceBox);
  bubble.appendChild(statusLine);
  bubble.appendChild(answerBody);
  wrapper.appendChild(bubble);
  chatMessages.appendChild(wrapper);
  chatMessages.scrollTop = chatMessages.scrollHeight;

  return { traceBox, traceItems, statusLine, answerBody };
}

async function sendMessage(text) {
  const message = text.trim();
  if (!message || isBusy) return;

  logUiClick(`Send clicked: "${message.slice(0, 80)}${message.length > 80 ? "..." : ""}"`);
  isBusy = true;
  sendBtn.disabled = true;
  chatInput.value = "";
  chatInput.style.height = "auto";
  appendUserMessage(message);

  const ui = createAssistantTurnUI();
  let reasoningText = "";
  let reasoningEl = null;
  let answerText = "";

  try {
    const res = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message, history: chatHistory }),
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `HTTP ${res.status}`);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const frames = buffer.split("\n\n");
      buffer = frames.pop() || "";

      for (const frame of frames) {
        const dataLine = frame
          .split("\n")
          .find((l) => l.startsWith("data: "));
        if (!dataLine) continue;

        const evt = JSON.parse(dataLine.slice(6));
        if (evt.type === "reasoning") {
          reasoningText += evt.text;
          if (!reasoningEl) {
            reasoningEl = document.createElement("div");
            reasoningEl.className = "trace-item";
            reasoningEl.innerHTML = `<div class="trace-label">Model Reasoning</div><pre class="trace-pre"></pre>`;
            ui.traceItems.appendChild(reasoningEl);
          }
          reasoningEl.querySelector("pre").textContent = reasoningText;
        } else if (evt.type === "tool_call") {
          ui.traceBox.open = true;
          ui.statusLine.textContent = `Running MCP tool: ${evt.name}...`;
          const item = document.createElement("div");
          item.className = "trace-item";
          item.innerHTML = `
            <div class="trace-label">Step ${evt.step} • MCP Tool: ${escapeHtml(evt.name)}</div>
            <pre class="trace-pre">${escapeHtml(JSON.stringify(evt.args, null, 2))}</pre>
          `;
          ui.traceItems.appendChild(item);
        } else if (evt.type === "rag_trace") {
          ui.traceBox.open = true;
          ui.traceItems.appendChild(renderRagTraceCard(evt.step, evt.trace));
        } else if (evt.type === "tool_result") {
          const item = document.createElement("div");
          item.className = "trace-item";
          item.innerHTML = `
            <div class="trace-label">Tool Output (${escapeHtml(evt.name)})</div>
            <pre class="trace-pre">${escapeHtml(evt.output)}</pre>
          `;
          ui.traceItems.appendChild(item);
        } else if (evt.type === "token") {
          ui.statusLine.textContent = "Streaming answer...";
          answerText += evt.text;
          ui.answerBody.innerHTML = formatMarkdown(answerText);
        } else if (evt.type === "done") {
          const finalAns = answerText || evt.answer || "(No response)";
          ui.answerBody.innerHTML = formatMarkdown(finalAns);
          ui.statusLine.remove();
          chatHistory.push({ role: "user", content: message });
          chatHistory.push({ role: "assistant", content: finalAns });
        } else if (evt.type === "error") {
          throw new Error(evt.message || "Streaming error");
        }
        chatMessages.scrollTop = chatMessages.scrollHeight;
      }
    }
  } catch (err) {
    ui.statusLine.remove();
    ui.answerBody.innerHTML = `<p style="color: var(--red);">Error: ${escapeHtml(err.message)}</p>`;
  } finally {
    isBusy = false;
    sendBtn.disabled = false;
    chatInput.focus();
  }
}

// Event Wiring
dropzone.addEventListener("click", () => fileInput.click());
dropzone.addEventListener("keydown", (e) => {
  if (e.key === "Enter" || e.key === " ") {
    e.preventDefault();
    fileInput.click();
  }
});
dropzone.addEventListener("dragover", (e) => {
  e.preventDefault();
  dropzone.classList.add("dragover");
});
dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
dropzone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropzone.classList.remove("dragover");
  uploadFiles(e.dataTransfer.files);
});
fileInput.addEventListener("change", () => uploadFiles(fileInput.files));

reindexBtn.addEventListener("click", async () => {
  logUiClick(`Re-index Docs clicked (force=${forceReindex.checked})`);
  setUploadStatus("Re-indexing docs folder...", "busy");
  reindexBtn.disabled = true;
  try {
    const res = await fetch("/api/ingest", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ force: forceReindex.checked }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Re-index failed");
    renderDocs(data.total_chunks, data.documents);
    setUploadStatus(`Done! Total chunks: ${data.total_chunks}`, "ok");
    await refreshHealthAndDocs();
  } catch (err) {
    setUploadStatus(`Error: ${err.message}`, "err");
  } finally {
    reindexBtn.disabled = false;
  }
});

docsList.addEventListener("click", (e) => {
  const chunkBtn = e.target.closest("[data-chunks-source]");
  if (chunkBtn) {
    openDocumentChunks(chunkBtn.dataset.chunksSource);
    return;
  }
  const btn = e.target.closest("[data-view-source]");
  if (btn) {
    openSourcePage(btn.dataset.viewSource, 1);
  }
});

chatMessages.addEventListener("click", (e) => {
  const starter = e.target.closest(".starter-btn");
  if (starter) {
    sendMessage(starter.dataset.prompt);
    return;
  }
  const cite = e.target.closest(".citation-pill");
  if (cite) {
    openSourcePage(cite.dataset.source, Number(cite.dataset.page || 1));
  }
});

chatForm.addEventListener("submit", (e) => {
  e.preventDefault();
  sendMessage(chatInput.value);
});

chatInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    sendMessage(chatInput.value);
  }
});

chatInput.addEventListener("input", () => {
  chatInput.style.height = "auto";
  chatInput.style.height = `${Math.min(chatInput.scrollHeight, 140)}px`;
});

newChatBtn.addEventListener("click", () => {
  if (isBusy) return;
  logUiClick("New Chat clicked");
  chatHistory = [];
  chatMessages.innerHTML = "";
  if (welcomeCard) {
    welcomeCard.style.display = "block";
    chatMessages.appendChild(welcomeCard);
  }
});

closeDrawerBtn.addEventListener("click", () => sourceDrawer.classList.add("hidden"));

toggleLogsBtn.addEventListener("click", () => {
  logsPanel.classList.toggle("hidden");
});
collapseLogsBtn.addEventListener("click", () => {
  logsPanel.classList.add("hidden");
});
logFilter.addEventListener("change", renderLogs);
clearLogsBtn.addEventListener("click", async () => {
  logEntries = [];
  seenLogIds.clear();
  renderLogs();
  await fetch("/api/logs/clear", { method: "POST" }).catch(() => {});
});

connectLogStream();
refreshHealthAndDocs();
setInterval(refreshHealthAndDocs, 20000);
