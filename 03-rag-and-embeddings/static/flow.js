"use strict";

(() => {
  const SVG_NS = "http://www.w3.org/2000/svg";
  const WIDTH = 2060;
  const HEIGHT = 1430;
  const NODE_W = 226;
  const NODE_H = 108;
  const colors = {
    local: { accent: "#70e6be", dim: "#173b34", tag: "#8be5c6" },
    protocol: { accent: "#70a9ff", dim: "#192d48", tag: "#a5c5ff" },
    remote: { accent: "#c39bff", dim: "#322448", tag: "#d0b4ff" },
  };

  const nodes = [
    { id: "ingest-docs", flow: "ingestion", lane: "local", x: 90, y: 190, icon: "▤", title: "Docs folder", subtitle: ".pdf  ·  .md  ·  .txt", tag: "LOCAL INPUT", path: "DOCS_DIR (defaults to ./docs)", symbol: "ingest.py :: ingest_directory", hardware: "Local PC · Windows · CPU / Disk · no Docker", specs: ["PDF · Markdown · Text", "recursive scan", "UTF-8 text files"], input: { directory: "DOCS_DIR", extensions: [".pdf", ".md", ".txt"] }, output: { files: ["sample_architecture.md"], count: 1 } },
    { id: "ingest-parser", flow: "ingestion", lane: "local", x: 350, y: 190, icon: "¶", title: "PyMuPDF parser", subtitle: "page-aware extraction", tag: "PARSE", path: "ingest.py", symbol: "extract_pages(path)", hardware: "Local PC · Windows · CPU", specs: ["PyMuPDF", "PDF pages retained", "text formats → page 1"], input: { path: "docs/guide.pdf", extension: ".pdf" }, output: { pages: [{ page: 1, text: "Extracted page text…" }] } },
    { id: "ingest-chunker", flow: "ingestion", lane: "local", x: 610, y: 190, icon: "▥", title: "Overlap chunker", subtitle: "boundary-aware splits", tag: "CHUNK", path: "ingest.py", symbol: "chunk_text(text, chunk_size=1200, overlap=200)", hardware: "Local PC · Windows · CPU", specs: ["1,200 chars / chunk", "200 chars overlap", "paragraph / sentence preference"], input: { text: "page text…", chunk_size: 1200, overlap: 200 }, output: { chunks: [{ chunk_index: 0, chars: 1200 }, { chunk_index: 1, chars: 420 }] } },
    { id: "ingest-dedup", flow: "ingestion", lane: "local", x: 610, y: 370, icon: "#", title: "SHA-256 deduplicator", subtitle: "skip unchanged documents", tag: "DEDUP", path: "ingest.py", symbol: "file_sha256(path) · is_hash_indexed(client, collection, doc_hash)", hardware: "Local PC · Windows · CPU / local Qdrant", specs: ["SHA-256 per file", "Qdrant hash lookup", "stable UUID5 chunk IDs"], input: { file: "docs/guide.pdf" }, output: { doc_hash: "4e…9a", indexed_before: false, action: "index" } },
    { id: "ingest-embed", flow: "ingestion", lane: "remote", x: 1450, y: 370, icon: "◎", title: "Dense embed", subtitle: "POST /embed", tag: "GPU INFERENCE", path: "rag_core.py", symbol: "ModalClient.embed(texts, is_query=False)", hardware: "Remote GPU · Google Colab T4 or Modal L4 · FP16", specs: ["Qwen3-Embedding-0.6B", "1,024 dimensions", "remote request per batch"], input: { texts: ["chunk text…"], is_query: false, dimensions: 1024 }, output: { embeddings: [[0.018, -0.024, "…", 0.006]], dimensions: 1024 } },
    { id: "ingest-sparse", flow: "ingestion", lane: "local", x: 350, y: 540, icon: "≋", title: "Sparse BM25 vectorizer", subtitle: "deterministic token hashing", tag: "LOCAL VECTOR", path: "rag_core.py", symbol: "compute_sparse_vector(text)", hardware: "Local PC · Windows · CPU", specs: ["65,536 buckets", "BLAKE2b token hashing", "sublinear TF · Qdrant IDF"], input: { text: "chunk text…" }, output: { indices: [482, 1082, 9011], values: [1, 1.693, 1] } },
    { id: "ingest-store", flow: "ingestion", lane: "local", x: 650, y: 650, icon: "◉", title: "Qdrant · Hybrid Store", subtitle: "local embedded collection", tag: "LOCAL DISK", path: "rag_core.py · ingest.py", symbol: "ensure_hybrid_collection(client, settings) · ingest_directory()", hardware: "Local PC · Windows · CPU / Disk · embedded Qdrant, no Docker", specs: ["collection: prod_rag_docs", "dense: 1,024 · Cosine", "sparse: IDF modifier"], input: { id: "UUID5", vector: { dense: "[1024 floats]", sparse: "{indices, values}" }, payload: { source: "guide.pdf", page: 1, chunk_index: 0, doc_hash: "…" } }, output: { operation: "upsert", collection: "prod_rag_docs", point_count: 1 } },
    { id: "query-user", flow: "query", lane: "local", x: 90, y: 930, icon: "⌕", title: "User query", subtitle: "question enters the agent", tag: "INPUT", path: "agent.py", symbol: "main() · history.append({ role: 'user' })", hardware: "Local PC · Windows · CPU", specs: ["interactive CLI input", "chat history retained", "factual queries require retrieval"], input: { role: "user", content: "What does the sample say about storage?" }, output: { messages: ["system", "user"], next: "agent loop" } },
    { id: "query-agent", flow: "query", lane: "local", x: 350, y: 930, icon: "⟳", title: "Agent loop", subtitle: "tool-calling orchestration", tag: "AGENT.PY", path: "agent.py", symbol: "run_agent_turn(session, modal_client, llm_model, openai_tools, history)", hardware: "Local PC · Windows · CPU · MCP stdio child process", specs: ["max 5 tool-call iterations", "tool_choice: auto", "citation-grounded system prompt"], input: { model: "qwen3:8b", messages: ["system", "user"], tool_choice: "auto" }, output: { next: "chat completion", max_iterations: 5 } },
    { id: "query-chat", flow: "query", lane: "remote", x: 1450, y: 930, icon: "✳", title: "LLM · SSE stream", subtitle: "POST /v1/chat/completions", tag: "REMOTE GPU", path: "rag_core.py · modal_server.py", symbol: "ModalClient.chat_completions_stream() · chat_completions()", hardware: "Remote GPU · Google Colab T4 or Modal L4 · Ollama", specs: ["qwen3:8b", "OpenAI-compatible tool calls", "SSE deltas reassembled locally"], input: { model: "qwen3:8b", stream: true, messages: ["system", "user"], tools: ["rag_search", "get_document_page", "list_indexed_documents"] }, output: { choices: [{ message: { role: "assistant", tool_calls: [{ function: { name: "rag_search", arguments: "{\"query\":\"storage\"}" } }] } }] } },
    { id: "query-mcp-client", flow: "query", lane: "protocol", x: 1000, y: 930, icon: "⇄", title: "MCP ClientSession", subtitle: "stdio · typed tool call", tag: "PROTOCOL BOUNDARY", path: "agent.py", symbol: "ClientSession.call_tool(name, arguments)", hardware: "Local PC · Windows · Python stdio pipe · no network listener", specs: ["mcp 2.x ClientSession", "JSON tool arguments", "tool result returned to agent"], input: { name: "rag_search", arguments: { query: "storage", top_k: 5 } }, output: { content: [{ type: "text", text: "[Source: … | Page: 1 | Score: 0.842]…" }] } },
    { id: "query-mcp-server", flow: "query", lane: "protocol", x: 1000, y: 1120, icon: "⌘", title: "MCP Server", subtitle: "rag_search · page · list", tag: "STDIO SERVER", path: "mcp_server.py", symbol: "rag_search(query, top_k=5, source_filter=None) · get_document_page() · list_indexed_documents()", hardware: "Local PC · Windows · CPU · local Python process", specs: ["MCPServer('prod-rag-mcp')", "stdio transport", "Qdrant embedded + remote GPU calls"], input: { tool: "rag_search", query: "storage", top_k: 5 }, output: { candidates: 20, reranked: 5, result: "source + page + score + text" } },
    { id: "query-retrieve", flow: "query", lane: "local", x: 650, y: 1120, icon: "⫶", title: "Dual prefetch + RRF", subtitle: "Qdrant hybrid retrieval", tag: "LOCAL QDRANT", path: "mcp_server.py · rag_core.py", symbol: "rag_search() · compute_sparse_vector() · models.Fusion.RRF", hardware: "Local PC · Windows · CPU / Disk · embedded Qdrant", specs: ["Top 20 dense candidates", "Top 20 sparse candidates", "Qdrant Reciprocal Rank Fusion · IDF"], input: { dense: "embed(query) → 1,024 dims", sparse: "compute_sparse_vector(query)", prefetch_limit: "max(top_k × 4, 20) = 20 at top_k=5" }, output: { fused_points: 20, order: "Qdrant Fusion.RRF", payloads: ["source", "page", "text"] } },
    { id: "query-rerank", flow: "query", lane: "remote", x: 1450, y: 1120, icon: "⇅", title: "Neural reranker", subtitle: "POST /rerank · top 5", tag: "GPU INFERENCE", path: "rag_core.py · modal_server.py", symbol: "ModalClient.rerank(query, documents, top_k=5)", hardware: "Remote GPU · Google Colab T4 or Modal L4 · FP16", specs: ["Qwen3-Reranker-0.6B", "20 fused candidates in", "top 5 relevance scores out"], input: { query: "storage", documents: ["fused passage 1…", "fused passage 2…"], top_k: 5 }, output: { results: [{ index: 0, score: 0.842 }, { index: 1, score: 0.671 }] } },
    { id: "query-answer", flow: "query", lane: "local", x: 350, y: 1290, icon: "✓", title: "Grounded answer", subtitle: "source + page citations", tag: "FINAL RESPONSE", path: "agent.py", symbol: "run_agent_turn() returns assistant message · SYSTEM_PROMPT", hardware: "Local PC · Windows · rendered in CLI", specs: ["evidence from MCP tool result", "inline [source, Page X] citations", "states when evidence is missing"], input: { tool_result: "[Source: sample_architecture.md | Page: 1]…", next: "LLM follow-up turn" }, output: { answer: "The store uses embedded Qdrant [sample_architecture.md, Page 1]." } },
  ];

  const edges = [
    { id: "e-docs-parser", from: "ingest-docs", to: "ingest-parser", label: "files" },
    { id: "e-parser-chunks", from: "ingest-parser", to: "ingest-chunker", label: "page text" },
    { id: "e-chunks-dedup", from: "ingest-chunker", to: "ingest-dedup", label: "overlapping chunks" },
    { id: "e-dedup-embed", from: "ingest-dedup", to: "ingest-embed", label: "batch text" },
    { id: "e-dedup-sparse", from: "ingest-dedup", to: "ingest-sparse", label: "same chunk text" },
    { id: "e-embed-store", from: "ingest-embed", to: "ingest-store", label: "dense vectors" },
    { id: "e-sparse-store", from: "ingest-sparse", to: "ingest-store", label: "sparse vectors" },
    { id: "e-user-agent", from: "query-user", to: "query-agent", label: "question" },
    { id: "e-agent-chat", from: "query-agent", to: "query-chat", label: "messages + tools" },
    { id: "e-chat-client", from: "query-chat", to: "query-mcp-client", label: "tool call · JSON" },
    { id: "e-client-server", from: "query-mcp-client", to: "query-mcp-server", label: "stdio request" },
    { id: "e-server-retrieve", from: "query-mcp-server", to: "query-retrieve", label: "rag_search" },
    { id: "e-retrieve-rerank", from: "query-retrieve", to: "query-rerank", label: "20 fused passages" },
    { id: "e-rerank-client", from: "query-rerank", to: "query-mcp-client", label: "top 5 · tool result", dashed: true },
    { id: "e-client-agent", from: "query-mcp-client", to: "query-agent", label: "tool response", dashed: true },
    { id: "e-chat-answer", from: "query-chat", to: "query-answer", label: "grounded answer", route: "bottom" },
  ];

  const flows = {
    ingestion: ["ingest-docs", "ingest-parser", "ingest-chunker", "ingest-dedup", "ingest-embed", "ingest-sparse", "ingest-store"],
    query: ["query-user", "query-agent", "query-chat", "query-mcp-client", "query-mcp-server", "query-retrieve", "query-rerank", "query-mcp-client", "query-agent", "query-chat", "query-answer"],
  };
  const nodeById = new Map(nodes.map((node) => [node.id, node]));
  const edgeByPair = new Map(edges.map((edge) => [`${edge.from}>${edge.to}`, edge]));
  const el = (id) => document.getElementById(id);
  const svg = el("flowSvg");
  const scene = el("scene");
  const laneLayer = el("lanes");
  const sectionLayer = el("sectionLabels");
  const edgeLayer = el("edges");
  const nodeLayer = el("nodes");
  const packetLayer = el("packets");
  let selectedNode = null;
  let currentFlow = "all";
  let zoom = 1;
  let tx = 0;
  let ty = 0;
  let drag = null;
  let currentStep = -1;
  let timer = null;
  let traceEvents = null;
  let traceMode = false;
  let lastPayload = { status: "idle", mode: "architecture" };

  function svgEl(tag, attrs = {}) {
    const element = document.createElementNS(SVG_NS, tag);
    for (const [key, value] of Object.entries(attrs)) element.setAttribute(key, String(value));
    return element;
  }

  function addText(parent, x, y, text, className) {
    const item = svgEl("text", { x, y, class: className });
    item.textContent = text;
    parent.appendChild(item);
    return item;
  }

  function renderLanes() {
    const laneInfo = [
      { id: "local", x: 44, y: 71, w: 850, h: 1306, title: "LOCAL PC", subtitle: "WINDOWS · CPU / DISK · NO DOCKER", icon: "⌂" },
      { id: "protocol", x: 914, y: 71, w: 405, h: 1306, title: "MCP PROTOCOL BOUNDARY", subtitle: "STDIO · LOCAL PROCESS HANDOFF", icon: "⇄" },
      { id: "remote", x: 1339, y: 71, w: 676, h: 1306, title: "REMOTE GPU SERVER", subtitle: "GOOGLE COLAB T4  /  MODAL L4", icon: "✳" },
    ];
    for (const lane of laneInfo) {
      const group = svgEl("g");
      group.appendChild(svgEl("rect", { x: lane.x, y: lane.y, width: lane.w, height: lane.h, rx: 12, class: `lane-bg ${lane.id}-lane` }));
      addText(group, lane.x + 19, lane.y + 27, lane.icon, "lane-icon");
      addText(group, lane.x + 48, lane.y + 24, lane.title, `lane-heading ${lane.id}-heading`);
      addText(group, lane.x + 48, lane.y + 43, lane.subtitle, "lane-subheading");
      laneLayer.appendChild(group);
    }

    const sections = [
      { y: 125, number: "01", label: "DOCUMENT INGESTION", x: 75, w: 1900 },
      { y: 850, number: "02", label: "AGENTIC QUERY & MCP", x: 75, w: 1900 },
    ];
    for (const section of sections) {
      addText(sectionLayer, section.x, section.y, section.number, "section-number");
      addText(sectionLayer, section.x + 28, section.y, section.label, "section-label");
      sectionLayer.appendChild(svgEl("line", { x1: section.x + 210, y1: section.y - 4, x2: section.x + section.w, y2: section.y - 4, class: "section-rule" }));
    }
  }

  function edgePath(edge) {
    const a = nodeById.get(edge.from);
    const b = nodeById.get(edge.to);
    if (edge.route === "bottom") {
      const startX = a.x + NODE_W / 2;
      const startY = a.y + NODE_H;
      const endX = b.x + NODE_W / 2;
      const endY = b.y + NODE_H;
      const routeX = 1980;
      const routeY = 1409;
      return {
        d: `M ${startX} ${startY} C ${routeX - 40} ${startY + 8}, ${routeX} ${startY + 50}, ${routeX} ${routeY - 55} C ${routeX} ${routeY + 8}, ${endX + 260} ${routeY + 8}, ${endX} ${endY}`,
        labelX: 1080,
        labelY: routeY - 8,
      };
    }
    const ax = a.x + NODE_W / 2;
    const ay = a.y + NODE_H / 2;
    const bx = b.x + NODE_W / 2;
    const by = b.y + NODE_H / 2;
    const dx = bx - ax;
    const dy = by - ay;
    let sx, sy, ex, ey, c1x, c1y, c2x, c2y;
    if (Math.abs(dx) >= Math.abs(dy)) {
      const direction = Math.sign(dx) || 1;
      sx = ax + direction * NODE_W / 2;
      sy = ay;
      ex = bx - direction * NODE_W / 2;
      ey = by;
      const curve = Math.max(50, Math.abs(ex - sx) * .44);
      c1x = sx + direction * curve;
      c1y = sy + (dy > 0 ? 20 : -20);
      c2x = ex - direction * curve;
      c2y = ey + (dy > 0 ? -20 : 20);
    } else {
      const direction = Math.sign(dy) || 1;
      sx = ax;
      sy = ay + direction * NODE_H / 2;
      ex = bx;
      ey = by - direction * NODE_H / 2;
      const curve = Math.max(42, Math.abs(ey - sy) * .42);
      c1x = sx + (dx > 0 ? 20 : -20);
      c1y = sy + direction * curve;
      c2x = ex + (dx > 0 ? -20 : 20);
      c2y = ey - direction * curve;
    }
    return { d: `M ${sx} ${sy} C ${c1x} ${c1y}, ${c2x} ${c2y}, ${ex} ${ey}`, labelX: (sx + ex) / 2, labelY: (sy + ey) / 2 - 9 };
  }

  function renderEdges() {
    for (const edge of edges) {
      const group = svgEl("g", { id: `group-${edge.id}`, class: "edge-group" });
      const pathData = edgePath(edge);
      group.appendChild(svgEl("path", { id: edge.id, d: pathData.d, class: `edge-path${edge.dashed ? " edge-dashed" : ""}` }));
      if (edge.label) addText(group, pathData.labelX, pathData.labelY, edge.label, "edge-label");
      edgeLayer.appendChild(group);
    }
  }

  function renderNodes() {
    nodes.forEach((node, index) => {
      const theme = colors[node.lane];
      const group = svgEl("g", {
        id: `node-${node.id}`,
        class: "node-group",
        role: "button",
        tabindex: "0",
        "aria-label": `${node.title}, ${node.subtitle}`,
        "data-node": node.id,
      });
      const title = svgEl("title");
      title.textContent = `${node.title} · ${node.path}`;
      group.appendChild(title);
      group.appendChild(svgEl("rect", { x: node.x, y: node.y, width: NODE_W, height: NODE_H, rx: 9, class: "node-card" }));
      group.appendChild(svgEl("rect", { x: node.x + 14, y: node.y + 15, width: 29, height: 29, fill: theme.dim, stroke: theme.accent, "stroke-opacity": ".48", class: "node-icon-box" }));
      const icon = addText(group, node.x + 28.5, node.y + 29.5, node.icon, "node-icon");
      icon.setAttribute("fill", theme.accent);
      addText(group, node.x + 53, node.y + 27, node.title, "node-title");
      addText(group, node.x + 53, node.y + 44, node.subtitle, "node-subtitle");
      addText(group, node.x + 15, node.y + 76, node.tag, "node-tag").setAttribute("fill", theme.tag);
      addText(group, node.x + 15, node.y + 94, `STAGE ${String(index + 1).padStart(2, "0")}`, "node-status");
      group.appendChild(svgEl("line", { x1: node.x + 15, y1: node.y + NODE_H - 3, x2: node.x + NODE_W - 15, y2: node.y + NODE_H - 3, stroke: theme.accent, class: "node-underline" }));
      group.addEventListener("click", () => selectNode(node.id));
      group.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          selectNode(node.id);
        }
      });
      nodeLayer.appendChild(group);
    });
  }

  function markRelated(nodeId) {
    const related = new Set([nodeId]);
    edgeLayer.querySelectorAll(".edge-group").forEach((group) => group.classList.remove("highlight"));
    nodeLayer.querySelectorAll(".node-group").forEach((group) => group.classList.remove("dimmed"));
    edgeLayer.querySelectorAll(".edge-group").forEach((group) => {
      const edge = edges.find((item) => item.id === group.querySelector("path").id);
      if (edge && (edge.from === nodeId || edge.to === nodeId)) {
        group.classList.add("highlight");
        related.add(edge.from);
        related.add(edge.to);
      }
    });
    nodeLayer.querySelectorAll(".node-group").forEach((group) => {
      const id = group.dataset.node;
      group.classList.toggle("selected", id === nodeId);
      group.classList.toggle("dimmed", !related.has(id));
    });
  }

  function safeJson(value) {
    return JSON.stringify(value, null, 2);
  }

  function selectNode(nodeId) {
    const node = nodeById.get(nodeId);
    if (!node) return;
    selectedNode = nodeId;
    markRelated(nodeId);
    el("inspectorIndex").textContent = `${node.lane.toUpperCase()} · ${String(nodes.indexOf(node) + 1).padStart(2, "0")} / ${nodes.length}`;
    const theme = colors[node.lane];
    el("inspectorContent").innerHTML = "";
    const detail = document.createElement("article");
    detail.className = "node-detail";
    const titleRow = document.createElement("div");
    titleRow.className = "detail-title-row";
    const icon = document.createElement("span");
    icon.className = "detail-icon";
    icon.style.color = theme.accent;
    icon.textContent = node.icon;
    const title = document.createElement("h2");
    title.className = "detail-title";
    title.textContent = node.title;
    titleRow.append(icon, title);
    detail.appendChild(titleRow);
    const subtitle = document.createElement("p");
    subtitle.className = "detail-subtitle";
    subtitle.textContent = node.subtitle;
    detail.appendChild(subtitle);
    addDetailSection(detail, "IMPLEMENTATION", `${node.path}\n${node.symbol}`, true);
    addDetailSection(detail, "HARDWARE PLACEMENT", node.hardware);
    const specs = document.createElement("div");
    specs.className = "detail-section";
    const specLabel = document.createElement("span");
    specLabel.className = "detail-label";
    specLabel.textContent = "MODEL / PARAMETERS";
    specs.appendChild(specLabel);
    const pills = document.createElement("div");
    pills.className = "spec-pills";
    node.specs.forEach((spec) => {
      const pill = document.createElement("span");
      pill.textContent = spec;
      pills.appendChild(pill);
    });
    specs.appendChild(pills);
    detail.appendChild(specs);
    addJsonSection(detail, "SAMPLE INPUT", node.input);
    addJsonSection(detail, "SAMPLE OUTPUT", node.output);
    if (node.id === "ingest-sparse" || node.id === "ingest-embed") {
      const note = document.createElement("div");
      note.className = "detail-note";
      note.textContent = "These vector representations are independent branches in the architecture. Current ingest.py computes the remote dense embedding and then the local sparse vector sequentially for each batch; they are not dispatched concurrently.";
      detail.appendChild(note);
    }
    el("inspectorContent").appendChild(detail);
  }

  function addDetailSection(parent, label, value, codeStyle = false) {
    const section = document.createElement("div");
    section.className = "detail-section";
    const heading = document.createElement("span");
    heading.className = "detail-label";
    heading.textContent = label;
    const content = document.createElement("div");
    content.className = "detail-value";
    if (codeStyle) {
      const code = document.createElement("code");
      code.textContent = value;
      content.appendChild(code);
    } else {
      content.textContent = value;
    }
    section.append(heading, content);
    parent.appendChild(section);
  }

  function addJsonSection(parent, label, data) {
    const section = document.createElement("div");
    section.className = "detail-section";
    const heading = document.createElement("span");
    heading.className = "detail-label";
    heading.textContent = label;
    const pre = document.createElement("pre");
    pre.className = "json-box";
    pre.textContent = safeJson(data);
    section.append(heading, pre);
    parent.appendChild(section);
  }

  function setTransform() {
    scene.setAttribute("transform", `translate(${tx} ${ty}) scale(${zoom})`);
    el("zoomReadout").textContent = `${Math.round(zoom * 100)}%`;
  }

  function svgPoint(event) {
    const point = svg.createSVGPoint();
    point.x = event.clientX;
    point.y = event.clientY;
    return point.matrixTransform(svg.getScreenCTM().inverse());
  }

  function zoomAt(nextZoom, x = WIDTH / 2, y = HEIGHT / 2) {
    nextZoom = Math.min(2.4, Math.max(.45, nextZoom));
    const factor = nextZoom / zoom;
    tx = x - (x - tx) * factor;
    ty = y - (y - ty) * factor;
    zoom = nextZoom;
    setTransform();
  }

  function setFlow(flow) {
    currentFlow = flow;
    stopPlayback();
    traceMode = false;
    traceEvents = null;
    currentStep = -1;
    packetLayer.replaceChildren();
    nodeLayer.querySelectorAll(".node-group").forEach((group) => {
      group.classList.remove("active", "trace-node");
      group.classList.toggle("dimmed", flow !== "all" && nodeById.get(group.dataset.node).flow !== flow);
      if (flow === "all" && !selectedNode) group.classList.remove("dimmed");
    });
    edgeLayer.querySelectorAll(".edge-group").forEach((group) => {
      group.classList.remove("active", "trace-edge", "highlight");
      const edge = edges.find((item) => item.id === group.querySelector("path").id);
      const flowNodes = flow === "all" ? null : new Set(flows[flow]);
      const visible = !flowNodes || (flowNodes.has(edge.from) && flowNodes.has(edge.to));
      group.classList.toggle("dimmed", !visible);
    });
    if (selectedNode) markRelated(selectedNode);
    document.querySelectorAll(".flow-tab").forEach((button) => {
      const active = button.dataset.flow === flow;
      button.classList.toggle("active", active);
      button.setAttribute("aria-selected", String(active));
    });
    el("simSubtitle").textContent = flow === "all"
      ? "Step through the production request lifecycle"
      : flow === "ingestion" ? "Follow a document from disk into the hybrid index" : "Follow a query through agent, MCP retrieval and citations";
    el("narration").textContent = "Choose a flow tab, then press Play or Step to follow the data.";
    lastPayload = { status: "idle", mode: flow === "all" ? "architecture" : flow };
    updatePayload();
    updateStepDisplay(-1, (flows[flow === "all" ? "query" : flow] || []).length);
    el("traceState").classList.remove("replaying");
    el("traceState").innerHTML = "<i></i> SIMULATION";
    hideTraceError();
  }

  function activeSequence() {
    if (traceMode && traceEvents) return traceEvents;
    const key = currentFlow === "ingestion" ? "ingestion" : "query";
    return flows[key].map((nodeId, index) => ({ nodeId, index, input: nodeById.get(nodeId).input, output: nodeById.get(nodeId).output }));
  }

  function eventNode(event) {
    return event.nodeId || event.node_id || event.node || event.stage || event.step || event.tool_name || event.tool || event.name || event.url || "";
  }

  function animateEdge(fromId, toId, trace = false) {
    const edge = edgeByPair.get(`${fromId}>${toId}`);
    if (!edge) return;
    const group = el(`group-${edge.id}`);
    if (!group) return;
    group.classList.add(trace ? "trace-edge" : "active");
    const circle = svgEl("circle", { r: 6, class: `packet${trace ? " trace-packet" : ""}` });
    const motion = svgEl("animateMotion", { dur: `${Math.min(1.3, Math.max(.34, 1 / Number(el("speedSelect").value)))}s`, fill: "freeze", rotate: "auto" });
    const mpath = svgEl("mpath");
    mpath.setAttributeNS("http://www.w3.org/1999/xlink", "href", `#${edge.id}`);
    motion.appendChild(mpath);
    circle.appendChild(motion);
    packetLayer.replaceChildren(circle);
    if (typeof motion.beginElement === "function") motion.beginElement();
    setTimeout(() => {
      if (circle.isConnected) circle.remove();
      group.classList.remove("active", "trace-edge");
    }, 1400);
  }

  function showStep(index) {
    const sequence = activeSequence();
    if (!sequence.length) return;
    const bounded = Math.min(sequence.length - 1, Math.max(0, index));
    const event = sequence[bounded];
    const nodeId = event.nodeId || resolveNode(eventNode(event));
    if (!nodeId) return;
    const prev = bounded > 0 ? sequence[bounded - 1].nodeId || resolveNode(eventNode(sequence[bounded - 1])) : null;
    edgeLayer.querySelectorAll(".edge-group").forEach((group) => group.classList.remove("active", "trace-edge"));
    nodeLayer.querySelectorAll(".node-group").forEach((group) => group.classList.remove("active", "trace-node"));
    if (prev && prev !== nodeId) animateEdge(prev, nodeId, traceMode);
    const activeNode = el(`node-${nodeId}`);
    activeNode.classList.add(traceMode ? "trace-node" : "active");
    if (selectedNode) activeNode.classList.add("selected");
    if (traceMode && !selectedNode) {
      nodeLayer.querySelectorAll(".node-group").forEach((group) => group.classList.toggle("dimmed", group.dataset.node !== nodeId));
    }
    currentStep = bounded;
    const data = event.raw || event;
    lastPayload = {
      node: nodeId,
      ...(event.duration_ms !== undefined ? { duration_ms: event.duration_ms } : {}),
      ...(event.timestamp !== undefined ? { timestamp: event.timestamp } : {}),
      input: event.input !== undefined ? event.input : nodeById.get(nodeId).input,
      output: event.output !== undefined ? event.output : nodeById.get(nodeId).output,
      ...pickTraceFields(data),
    };
    const duration = event.duration_ms !== undefined ? ` · ${event.duration_ms} ms` : "";
    const score = findScore(data);
    el("narration").textContent = `${nodeById.get(nodeId).title}${duration}${score !== null ? ` · rerank score ${score}` : ""}. ${event.note || event.message || narrationFor(nodeId)}`;
    updatePayload();
    updateStepDisplay(bounded, sequence.length);
    if (!traceMode && !selectedNode) selectNode(nodeId);
    else if (traceMode && !selectedNode) {
      el("inspectorIndex").textContent = `TRACE EVENT · ${bounded + 1} / ${sequence.length}`;
    }
  }

  function pickTraceFields(data) {
    const useful = {};
    for (const key of ["query", "tool", "tool_name", "score", "scores", "rerank_scores", "timing_ms", "duration", "status", "source", "page", "url"]) {
      if (data && Object.hasOwn(data, key)) useful[key] = data[key];
    }
    return useful;
  }

  function findScore(value) {
    if (!value || typeof value !== "object") return null;
    for (const key of ["score", "rerank_score"]) if (typeof value[key] === "number") return value[key];
    if (Array.isArray(value.results)) {
      const scores = value.results.map((item) => item && item.score).filter((score) => typeof score === "number");
      if (scores.length) return scores.map((score) => score.toFixed(3)).join(", ");
    }
    return null;
  }

  function narrationFor(nodeId) {
    const copy = {
      "ingest-docs": "Supported files are discovered under the configured docs directory.",
      "ingest-parser": "Text is extracted page-by-page so source citations keep their page number.",
      "ingest-chunker": "Text is split into 1,200-character chunks with 200 characters of overlap.",
      "ingest-dedup": "A SHA-256 hash prevents re-indexing unchanged source documents.",
      "ingest-embed": "Chunk text crosses to the GPU endpoint for a 1,024-dimensional dense embedding.",
      "ingest-sparse": "Token weights are hashed locally into the 65,536-bucket sparse vector.",
      "ingest-store": "Dense and sparse vectors plus source metadata are upserted into local Qdrant.",
      "query-user": "A user question is appended to the agent conversation history.",
      "query-agent": "The local loop sends history and available MCP tool schemas to the model.",
      "query-chat": "The remote qwen3:8b stream returns a tool call or the final answer.",
      "query-mcp-client": "The Python agent transports the tool request and result over stdio.",
      "query-mcp-server": "The MCP server dispatches the selected retrieval tool.",
      "query-retrieve": "Qdrant fuses dense and sparse prefetch results with Reciprocal Rank Fusion.",
      "query-rerank": "The GPU reranker scores fused passages and returns the top five.",
      "query-answer": "The model answers from retrieved evidence and cites the source page.",
    };
    return copy[nodeId] || "Data moves to the next stage.";
  }

  function updatePayload() {
    el("payloadPreview").textContent = safeJson(lastPayload);
  }

  function updateStepDisplay(step, total) {
    const done = step < 0 ? 0 : step + 1;
    const pct = total > 1 ? (Math.max(0, done - 1) / (total - 1)) * 100 : done ? 100 : 0;
    el("trackFill").style.width = `${pct}%`;
    el("stepMarker").style.left = `${pct}%`;
    el("stepCount").textContent = `${traceMode ? "TRACE" : "STEP"} · ${done} / ${total}`;
  }

  function stepForward() {
    const sequence = activeSequence();
    if (!sequence.length) return;
    if (currentStep >= sequence.length - 1) {
      stopPlayback();
      return;
    }
    showStep(currentStep + 1);
    if (currentStep >= sequence.length - 1) stopPlayback();
  }

  function startPlayback() {
    if (timer) return;
    const sequence = activeSequence();
    if (!sequence.length) return;
    if (currentStep >= sequence.length - 1) currentStep = -1;
    stepForward();
    timer = setInterval(stepForward, 1550 / Number(el("speedSelect").value));
    el("playGlyph").textContent = "Ⅱ";
    el("playLabel").textContent = "Pause";
  }

  function stopPlayback() {
    if (timer) clearInterval(timer);
    timer = null;
    el("playGlyph").textContent = "▶";
    el("playLabel").textContent = "Play";
  }

  function resetSimulation() {
    stopPlayback();
    traceMode = false;
    traceEvents = null;
    currentStep = -1;
    packetLayer.replaceChildren();
    nodeLayer.querySelectorAll(".node-group").forEach((group) => group.classList.remove("active", "trace-node"));
    edgeLayer.querySelectorAll(".edge-group").forEach((group) => group.classList.remove("active", "trace-edge"));
    if (selectedNode) markRelated(selectedNode);
    el("narration").textContent = "Choose a flow tab, then press Play or Step to follow the data.";
    lastPayload = { status: "idle", mode: currentFlow === "all" ? "architecture" : currentFlow };
    updatePayload();
    updateStepDisplay(-1, (flows[currentFlow === "all" ? "query" : currentFlow] || []).length);
    el("traceState").classList.remove("replaying");
    el("traceState").innerHTML = "<i></i> SIMULATION";
  }

  function resolveNode(label) {
    if (!label) return null;
    const value = String(label).toLowerCase();
    if (nodeById.has(value)) return value;
    const mappings = [
      [/extract_pages|parser|parse_pdf|parse_document/, "ingest-parser"],
      [/chunk/, "ingest-chunker"],
      [/sha.?256|dedup|hash/, "ingest-dedup"],
      [/embed/, "ingest-embed"],
      [/sparse|bm25|vectoriz/, "ingest-sparse"],
      [/upsert|index_document|ingest|qdrant_write/, "ingest-store"],
      [/user_query|incoming_query|question|^query$/, "query-user"],
      [/agent|run_agent_turn|orchestrat/, "query-agent"],
      [/chat|completion|qwen3:8b|llm/, "query-chat"],
      [/mcp.*client|client.*mcp|clientsession|stdio.*request/, "query-mcp-client"],
      [/rag_search|prefetch|fusion|rrf|qdrant.*search|retriev|search/, "query-retrieve"],
      [/mcp.*server|server.*mcp|list_indexed_documents|get_document_page/, "query-mcp-server"],
      [/rerank|qwen3-rerank/, "query-rerank"],
      [/answer|citation|grounded/, "query-answer"],
    ];
    const found = mappings.find(([regex]) => regex.test(value));
    return found ? found[1] : null;
  }

  function normalizeTrace(input) {
    const source = Array.isArray(input) ? input : input && (input.events || input.trace || input.steps);
    if (!Array.isArray(source) || source.length === 0) throw new Error("Trace must be a non-empty array, or an object with an events, trace, or steps array.");
    if (source.length > 1000) throw new Error("Trace is too large. Replay up to 1,000 events at a time.");
    return source.map((event, index) => {
      if (!event || typeof event !== "object" || Array.isArray(event)) throw new Error(`Event ${index + 1} must be a JSON object.`);
      const nodeId = resolveNode(eventNode(event));
      if (!nodeId) throw new Error(`Event ${index + 1}: cannot map stage "${String(eventNode(event)).slice(0, 80)}" to a visualizer node. Use a node id or a stage/tool name such as "rag_search" or "rerank".`);
      return {
        nodeId,
        index,
        raw: event,
        ...(event.duration_ms !== undefined ? { duration_ms: event.duration_ms } : {}),
        ...(event.timestamp !== undefined ? { timestamp: event.timestamp } : {}),
        ...(event.input !== undefined ? { input: event.input } : {}),
        ...(event.output !== undefined ? { output: event.output } : {}),
        ...(event.note ? { note: String(event.note).slice(0, 300) } : {}),
        ...(event.message ? { message: String(event.message).slice(0, 300) } : {}),
      };
    });
  }

  function hideTraceError() {
    const output = el("traceError");
    output.hidden = true;
    output.textContent = "";
  }

  function replayTrace() {
    hideTraceError();
    let parsed;
    try {
      if (el("traceInput").value.length > 2_000_000) throw new Error("Trace is too large. Paste a JSON trace smaller than 2 MB.");
      parsed = JSON.parse(el("traceInput").value);
      traceEvents = normalizeTrace(parsed);
    } catch (error) {
      const output = el("traceError");
      output.textContent = error.message;
      output.hidden = false;
      return;
    }
    stopPlayback();
    traceMode = true;
    currentStep = -1;
    selectedNode = null;
    nodeLayer.querySelectorAll(".node-group").forEach((group) => {
      group.classList.remove("selected", "dimmed", "active", "trace-node");
    });
    edgeLayer.querySelectorAll(".edge-group").forEach((group) => group.classList.remove("highlight", "dimmed", "active", "trace-edge"));
    packetLayer.replaceChildren();
    el("inspectorIndex").textContent = "TRACE REPLAY";
    el("inspectorContent").innerHTML = '<div class="inspector-empty"><div class="empty-crosshair"><span></span><i></i><b></b></div><strong>Trace loaded.</strong><p>Step through the event sequence to inspect real timing and payload details.</p></div>';
    el("traceState").classList.add("replaying");
    el("traceState").innerHTML = "<i></i> TRACE REPLAY";
    el("simSubtitle").textContent = `${traceEvents.length} trace events · timings and captured fields`;
    startPlayback();
  }

  function loadExampleTrace() {
    const example = {
      trace_id: "local-demo",
      events: [
        { node: "query-user", timestamp: "00:00:00.000", input: { role: "user", content: "What does the sample say about storage?" } },
        { node: "query-agent", duration_ms: 2, input: { tool_choice: "auto" }, output: { next: "chat completion" } },
        { node: "query-chat", duration_ms: 438, output: { tool_call: "rag_search", query: "storage" } },
        { node: "query-mcp-client", duration_ms: 1, tool: "rag_search", query: "storage" },
        { node: "query-mcp-server", duration_ms: 3, tool: "rag_search" },
        { node: "query-retrieve", duration_ms: 41, query: "storage", dense_candidates: 20, sparse_candidates: 20, fusion: "RRF" },
        { node: "query-rerank", duration_ms: 162, rerank_scores: [{ index: 0, score: 0.842 }, { index: 1, score: 0.671 }] },
        { node: "query-mcp-client", duration_ms: 1, tool_result: "5 grounded passages" },
        { node: "query-agent", duration_ms: 1, output: { next: "final model turn" } },
        { node: "query-chat", duration_ms: 347, output: { role: "assistant", content: "Grounded answer with citation." } },
        { node: "query-answer", duration_ms: 1, output: { citation: "[sample_architecture.md, Page 1]" } },
      ],
    };
    el("traceInput").value = safeJson(example);
    replayTrace();
  }

  function clearSelection() {
    selectedNode = null;
    nodeLayer.querySelectorAll(".node-group").forEach((group) => {
      group.classList.remove("selected");
      const node = nodeById.get(group.dataset.node);
      group.classList.toggle("dimmed", currentFlow !== "all" && node.flow !== currentFlow);
    });
    edgeLayer.querySelectorAll(".edge-group").forEach((group) => {
      group.classList.remove("highlight");
      const edge = edges.find((item) => item.id === group.querySelector("path").id);
      const visible = currentFlow === "all" || (nodeById.get(edge.from).flow === currentFlow && nodeById.get(edge.to).flow === currentFlow);
      group.classList.toggle("dimmed", !visible);
    });
    el("inspectorIndex").textContent = "SELECT A NODE";
    el("inspectorContent").innerHTML = '<div class="inspector-empty"><div class="empty-crosshair"><span></span><i></i><b></b></div><strong>Trace the system.</strong><p>Select any node to inspect its implementation, hardware placement, model specs and sample payload.</p><div class="empty-shortcut"><span>TIP</span> Click a node on the canvas</div></div>';
  }

  function bindEvents() {
    document.querySelectorAll(".flow-tab").forEach((button) => button.addEventListener("click", () => setFlow(button.dataset.flow)));
    el("zoomIn").addEventListener("click", () => zoomAt(zoom * 1.18));
    el("zoomOut").addEventListener("click", () => zoomAt(zoom / 1.18));
    el("fitView").addEventListener("click", () => { zoom = 1; tx = 0; ty = 0; setTransform(); });
    el("resetView").addEventListener("click", () => {
      zoom = 1; tx = 0; ty = 0; setTransform();
      setFlow("all");
      clearSelection();
    });
    svg.addEventListener("wheel", (event) => {
      event.preventDefault();
      const point = svgPoint(event);
      zoomAt(zoom * (event.deltaY < 0 ? 1.1 : 1 / 1.1), point.x, point.y);
    }, { passive: false });
    svg.addEventListener("pointerdown", (event) => {
      if (event.target.closest && event.target.closest(".node-group")) return;
      drag = { point: svgPoint(event), tx, ty, pointerId: event.pointerId };
      svg.setPointerCapture(event.pointerId);
    });
    svg.addEventListener("pointermove", (event) => {
      if (!drag || drag.pointerId !== event.pointerId) return;
      const point = svgPoint(event);
      tx = drag.tx + point.x - drag.point.x;
      ty = drag.ty + point.y - drag.point.y;
      setTransform();
    });
    const endDrag = (event) => {
      if (drag && drag.pointerId === event.pointerId) drag = null;
    };
    svg.addEventListener("pointerup", endDrag);
    svg.addEventListener("pointercancel", endDrag);
    el("playBtn").addEventListener("click", () => timer ? stopPlayback() : startPlayback());
    el("stepBtn").addEventListener("click", () => { stopPlayback(); stepForward(); });
    el("resetSim").addEventListener("click", resetSimulation);
    el("speedSelect").addEventListener("change", () => {
      if (timer) { stopPlayback(); startPlayback(); }
    });
    el("replayTrace").addEventListener("click", replayTrace);
    el("loadExample").addEventListener("click", loadExampleTrace);
    el("closeInspector").addEventListener("click", clearSelection);
    el("copyPayload").addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(safeJson(lastPayload));
        el("copyPayload").textContent = "COPIED";
        setTimeout(() => { el("copyPayload").textContent = "COPY"; }, 1000);
      } catch {
        el("copyPayload").textContent = "UNAVAILABLE";
        setTimeout(() => { el("copyPayload").textContent = "COPY"; }, 1200);
      }
    });
  }

  function init() {
    renderLanes();
    renderEdges();
    renderNodes();
    bindEvents();
    setTransform();
    setFlow("all");
  }

  init();
})();
