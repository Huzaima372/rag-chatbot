/* MediRAG frontend — no build step, no dependencies. */
(() => {
  "use strict";

  // ------------------------------------------------------------------ config
  const CFG = window.APP_CONFIG || {};
  const API = String(CFG.API_BASE_URL || "").trim().replace(/\/+$/, "");
  const ICON_BOT = '<svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>';

  // ------------------------------------------------------------------ helpers
  const $ = (sel, root = document) => root.querySelector(sel);
  const el = (tag, cls, html) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (html != null) n.innerHTML = html;
    return n;
  };
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const store = {
    get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* storage unavailable */ } },
    del(k) { try { localStorage.removeItem(k); } catch { /* ignore */ } },
  };
  const uid = () => (crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2)).replace(/[^A-Za-z0-9-]/g, "");
  const fmtSize = (b) => (b < 1024 ? b + " B" : b < 1048576 ? (b / 1024).toFixed(0) + " KB" : (b / 1048576).toFixed(1) + " MB");
  const extOf = (name) => (name.includes(".") ? name.split(".").pop().toLowerCase() : "file");

  // ------------------------------------------------------------------ state
  const state = {
    sessionId: store.get("medirag-session", null) || uid(),
    docs: [],
    disabled: new Set(store.get("medirag-disabled", [])),
    messages: [],
    busy: false,
    controller: null,
    health: null,
    online: false,
  };
  store.set("medirag-session", state.sessionId);
  state.messages = store.get("medirag-msgs-" + state.sessionId, []);

  // ------------------------------------------------------------------ elements
  const E = {
    sidebar: $("#sidebar"), backdrop: $("#backdrop"),
    openSidebar: $("#openSidebar"), closeSidebar: $("#closeSidebar"),
    newChat: $("#newChatBtn"), newChatTop: $("#newChatBtnTop"),
    dropzone: $("#dropzone"), fileInput: $("#fileInput"), uploadHint: $("#uploadHint"),
    docList: $("#docList"), docEmpty: $("#docEmpty"),
    useFiles: $("#useFiles"), useKb: $("#useKb"), kbSwitch: $("#kbSwitch"), kbLabel: $("#kbLabel"),
    status: $("#status"), themeBtn: $("#themeBtn"),
    chat: $("#chat"), welcome: $("#welcome"), suggestions: $("#suggestions"), messages: $("#messages"),
    composer: $("#composer"), input: $("#input"), sendBtn: $("#sendBtn"), attachBtn: $("#attachBtn"),
    scopeLabel: $("#scopeLabel"), dropOverlay: $("#dropOverlay"), toasts: $("#toasts"),
  };

  // ------------------------------------------------------------------ toasts
  function toast(msg, kind = "") {
    const t = el("div", "toast" + (kind ? " toast--" + kind : ""));
    t.textContent = msg;
    E.toasts.appendChild(t);
    setTimeout(() => { t.style.opacity = "0"; t.style.transition = "opacity .3s"; }, 4200);
    setTimeout(() => t.remove(), 4600);
  }

  // ------------------------------------------------------------------ api
  async function api(path, opts = {}) {
    const res = await fetch(API + path, opts);
    let data = null;
    try { data = await res.json(); } catch { /* non-JSON */ }
    if (!res.ok) {
      const detail = data && (data.detail || (data.errors && data.errors.map((e) => `${e.name}: ${e.error}`).join("\n")));
      const err = new Error(typeof detail === "string" ? detail : `Request failed (${res.status})`);
      err.data = data;
      throw err;
    }
    return data;
  }

  // ------------------------------------------------------------------ status / health
  function setStatus(kind, text) {
    E.status.classList.toggle("is-ok", kind === "ok");
    E.status.classList.toggle("is-err", kind === "err");
    $(".status__text", E.status).textContent = text;
    E.status.title = text;
  }

  async function checkHealth(attempt = 0) {
    if (!API && location.protocol === "file:") {
      setStatus("err", "Set API_BASE_URL in config.js");
      return;
    }
    if (attempt === 0) setStatus("", "Connecting to server…");
    try {
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), 15000);
      const h = await api("/api/health", { signal: ctrl.signal });
      clearTimeout(timer);
      state.health = h;
      state.online = true;
      setStatus("ok", h.llm_ready ? `Online · ${h.llm_model.split("/").pop()}` : "Online · no HF_TOKEN (basic mode)");
      E.uploadHint.textContent = `PDF, Word, Excel, PowerPoint, CSV, TXT… up to ${h.max_upload_mb} MB`;
      if (!h.kb_available) {
        E.useKb.checked = false;
        E.kbSwitch.classList.add("is-disabled");
        E.kbLabel.textContent = "Knowledge base (not installed)";
      } else {
        E.kbLabel.textContent = h.kb_name || "Built-in knowledge base";
      }
      loadDocs();
      updateScope();
    } catch (e) {
      state.online = false;
      if (attempt < 24) {
        setStatus("", attempt < 2 ? "Connecting to server…" : "Waking up server (free hosting can take ~1 min)…");
        setTimeout(() => checkHealth(attempt + 1), 5000);
      } else {
        setStatus("err", "Server unreachable — check API_BASE_URL");
      }
    }
  }

  // ------------------------------------------------------------------ documents
  async function loadDocs() {
    try {
      const data = await api(`/api/documents?session_id=${encodeURIComponent(state.sessionId)}`);
      state.docs = data.documents || [];
      renderDocs();
    } catch { /* ignore */ }
  }

  function docItem(d) {
    const ext = extOf(d.name);
    const li = el("li", "doc" + (state.disabled.has(d.id) ? " is-off" : ""));
    li.innerHTML = `
      <span class="doc__icon" data-ext="${esc(ext)}">${esc(ext.slice(0, 4))}</span>
      <div class="doc__body">
        <div class="doc__name" title="${esc(d.name)}">${esc(d.name)}</div>
        <div class="doc__meta">${fmtSize(d.size)} · ${d.pages} ${d.pages === 1 ? "section" : "pages"} · ${d.chunks} ${d.chunks === 1 ? "chunk" : "chunks"}</div>
      </div>
      <div class="doc__actions">
        <input type="checkbox" class="doc__toggle" title="Use this file when answering" aria-label="Use ${esc(d.name)}" ${state.disabled.has(d.id) ? "" : "checked"} />
        <button class="icon-btn" title="Remove file" aria-label="Remove ${esc(d.name)}"><svg viewBox="0 0 24 24"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 002 2h6a2 2 0 002-2l1-12M9 7V4h6v3"/></svg></button>
      </div>`;
    $(".doc__toggle", li).addEventListener("change", (ev) => {
      if (ev.target.checked) state.disabled.delete(d.id); else state.disabled.add(d.id);
      store.set("medirag-disabled", [...state.disabled]);
      li.classList.toggle("is-off", !ev.target.checked);
      updateScope();
    });
    $(".icon-btn", li).addEventListener("click", () => removeDoc(d));
    return li;
  }

  function renderDocs() {
    E.docList.querySelectorAll(".doc:not(.is-pending)").forEach((n) => n.remove());
    const frag = document.createDocumentFragment();
    state.docs.forEach((d) => frag.appendChild(docItem(d)));
    E.docList.prepend(frag);
    E.docEmpty.hidden = state.docs.length > 0 || !!E.docList.querySelector(".is-pending");
    renderSuggestions();
    updateScope();
  }

  async function removeDoc(d) {
    try {
      const data = await api(`/api/documents/${encodeURIComponent(d.id)}?session_id=${encodeURIComponent(state.sessionId)}`, { method: "DELETE" });
      state.docs = data.documents;
      state.disabled.delete(d.id);
      store.set("medirag-disabled", [...state.disabled]);
      renderDocs();
      toast(`Removed ${d.name}`);
    } catch (e) {
      toast(e.message, "error");
    }
  }

  function uploadFiles(fileList) {
    const files = [...fileList].filter(Boolean);
    if (!files.length) return;
    if (!state.online) { toast("The server isn't connected yet — please wait a moment.", "error"); return; }

    const maxMb = state.health ? state.health.max_upload_mb : 20;
    const ok = [];
    for (const f of files) {
      if (f.size > maxMb * 1048576) toast(`${f.name} is larger than ${maxMb} MB`, "error");
      else ok.push(f);
    }
    if (!ok.length) return;

    const pending = el("li", "doc is-pending");
    const label = ok.length === 1 ? ok[0].name : `${ok.length} files`;
    pending.innerHTML = `
      <span class="doc__icon">${ICON_BOT.replace('d="M12 5v14M5 12h14"', 'd="M12 16V4M7 9l5-5 5 5"')}</span>
      <div class="doc__body">
        <div class="doc__name">${esc(label)}</div>
        <div class="doc__meta">Uploading…</div>
        <div class="progress"><span></span></div>
      </div><span></span>`;
    E.docList.appendChild(pending);
    E.docEmpty.hidden = true;
    const bar = $(".progress span", pending), meta = $(".doc__meta", pending), prog = $(".progress", pending);

    const fd = new FormData();
    fd.append("session_id", state.sessionId);
    ok.forEach((f) => fd.append("files", f, f.name));

    const xhr = new XMLHttpRequest();
    xhr.open("POST", API + "/api/upload");
    xhr.upload.onprogress = (e) => {
      if (!e.lengthComputable) return;
      const p = Math.round((e.loaded / e.total) * 100);
      bar.style.width = p + "%";
      if (p >= 100) { meta.textContent = "Reading & indexing…"; prog.classList.add("is-indeterminate"); }
    };
    xhr.onerror = () => { pending.remove(); toast("Upload failed — network error.", "error"); renderDocs(); };
    xhr.onload = () => {
      pending.remove();
      let data = {};
      try { data = JSON.parse(xhr.responseText); } catch { /* ignore */ }
      if (data.documents) state.docs = data.documents;
      (data.errors || []).forEach((er) => toast(`${er.name}: ${er.error}`, "error"));
      if (!data.added && !(data.errors || []).length) toast(data.detail || `Upload failed (${xhr.status})`, "error");
      if (data.added && data.added.length) {
        toast(data.added.length === 1 ? `Ready: ${data.added[0].name}` : `${data.added.length} files ready`, "ok");
        // focus the answers on the user's own files once they upload something
        if (state.docs.length === data.added.length && E.useKb.checked && state.health?.kb_available) {
          E.useKb.checked = false;
          E.useFiles.checked = true;
          toast("Now answering from your files. Turn the knowledge base back on any time.");
        }
        closeSidebar();
      }
      renderDocs();
    };
    xhr.send(fd);
  }

  // ------------------------------------------------------------------ scope & suggestions
  function activeDocs() { return state.docs.filter((d) => !state.disabled.has(d.id)); }

  function updateScope() {
    const parts = [];
    const act = activeDocs();
    if (E.useFiles.checked && act.length) parts.push(act.length === 1 ? act[0].name : `${act.length} files`);
    if (E.useKb.checked && state.health?.kb_available) parts.push(state.health.kb_name || "knowledge base");
    E.scopeLabel.textContent = parts.length ? "Searching: " + parts.join(" + ") : "Upload a file to get started";
    E.input.placeholder = act.length && E.useFiles.checked ? "Ask about your files…" : "Ask a question…";
  }

  function renderSuggestions() {
    const hasDocs = state.docs.length > 0;
    const items = hasDocs
      ? [
          ["Summarise", "Give me a clear summary of the uploaded document"],
          ["Key findings", "What are the key findings or main points?"],
          ["Explain terms", "Explain the medical or technical terms used, in simple words"],
          ["Action items", "List any recommendations, warnings or next steps mentioned"],
        ]
      : [
          ["Upload a report", "Attach a lab report, prescription or paper to chat with it", "upload"],
          ["Summarise a paper", "Upload a research PDF and get a cited summary", "upload"],
          ["Ask the knowledge base", "What is a pandas DataFrame and how is it created?"],
          ["Compare documents", "Upload several files and ask how they differ", "upload"],
        ];
    E.suggestions.innerHTML = "";
    items.forEach(([title, text, action]) => {
      const b = el("button", "suggestion");
      b.type = "button";
      b.innerHTML = `<strong>${esc(title)}</strong><span>${esc(text)}</span>`;
      b.addEventListener("click", () => {
        if (action === "upload") E.fileInput.click();
        else { E.input.value = text; autosize(); send(); }
      });
      E.suggestions.appendChild(b);
    });
  }

  // ------------------------------------------------------------------ markdown
  function inline(s) {
    // s is already HTML-escaped
    s = s.replace(/`([^`]+)`/g, (_, c) => `<code>${c}</code>`);
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, t, u) => `<a href="${u}" target="_blank" rel="noopener noreferrer">${t}</a>`);
    s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>").replace(/__([^_]+)__/g, "<strong>$1</strong>");
    s = s.replace(/(^|[^*])\*([^*\s][^*]*?)\*(?!\*)/g, "$1<em>$2</em>").replace(/(^|\W)_([^_\s][^_]*?)_(?=\W|$)/g, "$1<em>$2</em>");
    s = s.replace(/\[(\d{1,2}(?:\s*,\s*\d{1,2})*)\]/g, (_, nums) =>
      nums.split(",").map((n) => `<button type="button" class="cite" data-n="${n.trim()}">${n.trim()}</button>`).join(""));
    return s;
  }

  function markdown(src) {
    const codeBlocks = [];
    let text = String(src).replace(/```[\w-]*\n?([\s\S]*?)(```|$)/g, (_, code) => {
      codeBlocks.push(`<pre><code>${esc(code.replace(/\n$/, ""))}</code></pre>`);
      return `\u0000${codeBlocks.length - 1}\u0000`;
    });
    text = esc(text);
    const lines = text.split("\n");
    const out = [];
    let para = [], list = null, quote = [];
    const flushPara = () => { if (para.length) { out.push(`<p>${inline(para.join("<br>"))}</p>`); para = []; } };
    const flushList = () => { if (list) { out.push(`<${list.type}>${list.items.map((i) => `<li>${inline(i)}</li>`).join("")}</${list.type}>`); list = null; } };
    const flushQuote = () => { if (quote.length) { out.push(`<blockquote><p>${inline(quote.join("<br>"))}</p></blockquote>`); quote = []; } };
    const flushAll = () => { flushPara(); flushList(); flushQuote(); };

    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      const t = line.trim();
      let m;
      if (/^\u0000\d+\u0000$/.test(t)) { flushAll(); out.push(t); continue; }
      if (!t) { flushAll(); continue; }
      if ((m = t.match(/^(#{1,4})\s+(.*)$/))) { flushAll(); const lv = Math.min(m[1].length + 1, 4); out.push(`<h${lv}>${inline(m[2])}</h${lv}>`); continue; }
      if (/^(-{3,}|\*{3,})$/.test(t)) { flushAll(); out.push("<hr>"); continue; }
      if ((m = t.match(/^&gt;\s?(.*)$/))) { flushPara(); flushList(); quote.push(m[1]); continue; }
      if (t.startsWith("|") && t.endsWith("|") && lines[i + 1] && /^\|?[\s:|-]+\|?$/.test(lines[i + 1].trim())) {
        flushAll();
        const row = (r) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
        const head = row(t); i += 1;
        const body = [];
        while (lines[i + 1] && lines[i + 1].trim().startsWith("|")) { i += 1; body.push(row(lines[i])); }
        out.push(`<table><thead><tr>${head.map((h) => `<th>${inline(h)}</th>`).join("")}</tr></thead><tbody>${body.map((r) => `<tr>${r.map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`).join("")}</tbody></table>`);
        continue;
      }
      if ((m = t.match(/^[-*•]\s+(.*)$/)) || (m = t.match(/^\d+[.)]\s+(.*)$/))) {
        flushPara(); flushQuote();
        const type = /^\d/.test(t) ? "ol" : "ul";
        if (!list || list.type !== type) { flushList(); list = { type, items: [] }; }
        list.items.push(m[1]);
        continue;
      }
      if (list && /^\s{2,}/.test(line)) { list.items[list.items.length - 1] += " " + t; continue; }
      flushList(); flushQuote();
      para.push(t);
    }
    flushAll();
    return out.join("").replace(/\u0000(\d+)\u0000/g, (_, n) => codeBlocks[+n]);
  }

  // ------------------------------------------------------------------ chat rendering
  const nearBottom = () => E.chat.scrollHeight - E.chat.scrollTop - E.chat.clientHeight < 140;
  const scrollDown = (force) => { if (force || nearBottom()) E.chat.scrollTop = E.chat.scrollHeight; };

  function showWelcome() {
    E.welcome.hidden = state.messages.length > 0;
  }

  function userMessage(text) {
    const m = el("div", "msg msg--user");
    const body = el("div", "msg__body");
    const bubble = el("div", "bubble");
    bubble.textContent = text;
    body.appendChild(bubble);
    m.appendChild(body);
    E.messages.appendChild(m);
    return m;
  }

  function assistantMessage() {
    const m = el("div", "msg msg--bot");
    m.innerHTML = `<div class="msg__avatar" aria-hidden="true">${ICON_BOT}</div><div class="msg__body"><div class="answer"><div class="typing"><span></span><span></span><span></span></div></div></div>`;
    E.messages.appendChild(m);
    return m;
  }

  function renderSources(msgEl, sources) {
    const body = $(".msg__body", msgEl);
    $(".msg__tools", body)?.remove();
    $(".sources", body)?.remove();
    const tools = el("div", "msg__tools");
    const list = el("div", "sources");
    list.hidden = true;

    if (sources && sources.length) {
      const btn = el("button", "chip", `<svg viewBox="0 0 24 24"><path d="M4 5h16M4 12h16M4 19h10"/></svg>${sources.length} source${sources.length > 1 ? "s" : ""}`);
      btn.type = "button";
      btn.setAttribute("aria-expanded", "false");
      btn.addEventListener("click", () => {
        list.hidden = !list.hidden;
        btn.setAttribute("aria-expanded", String(!list.hidden));
      });
      tools.appendChild(btn);

      sources.forEach((s) => {
        const card = el("div", "source");
        card.dataset.n = s.n;
        const where = s.kind === "kb" ? `${s.file}${s.page ? ", p. " + s.page : ""}` : `${s.page ? "Page " + s.page + " · " : ""}`;
        card.innerHTML = `
          <div class="source__head">
            <span class="source__n">${s.n}</span>
            <span class="source__name" title="${esc(s.kind === "kb" ? s.file : s.source)}">${esc(s.kind === "kb" ? s.file : s.source)}</span>
            <span class="source__meta">${esc(s.kind === "kb" ? (s.page ? "p. " + s.page + " · " : "") : where)}${Math.round(s.score * 100)}% match</span>
          </div>
          <div class="source__text">${esc(s.text)}</div>`;
        if (s.text.length > 260) {
          const more = el("button", "source__more", "Show more");
          more.type = "button";
          more.addEventListener("click", () => {
            card.classList.toggle("is-open");
            more.textContent = card.classList.contains("is-open") ? "Show less" : "Show more";
          });
          card.appendChild(more);
        }
        list.appendChild(card);
      });
    }

    const copy = el("button", "chip", `<svg viewBox="0 0 24 24"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 012-2h9"/></svg>Copy`);
    copy.type = "button";
    copy.addEventListener("click", async () => {
      const txt = msgEl._raw || $(".answer", msgEl).innerText;
      try { await navigator.clipboard.writeText(txt); toast("Copied to clipboard", "ok"); }
      catch { toast("Couldn't copy", "error"); }
    });
    tools.appendChild(copy);

    body.appendChild(tools);
    body.appendChild(list);

    // clicking a citation opens the sources and highlights the passage
    $(".answer", body).addEventListener("click", (ev) => {
      const c = ev.target.closest(".cite");
      if (!c) return;
      list.hidden = false;
      tools.querySelector("[aria-expanded]")?.setAttribute("aria-expanded", "true");
      const card = list.querySelector(`.source[data-n="${c.dataset.n}"]`);
      if (card) {
        card.scrollIntoView({ behavior: "smooth", block: "nearest" });
        card.classList.add("is-flash");
        setTimeout(() => card.classList.remove("is-flash"), 1400);
      }
    });
  }

  function renderHistory() {
    E.messages.innerHTML = "";
    state.messages.forEach((m) => {
      if (m.role === "user") userMessage(m.content);
      else {
        const a = assistantMessage();
        a._raw = m.content;
        $(".answer", a).innerHTML = markdown(m.content);
        renderSources(a, m.sources || []);
      }
    });
    showWelcome();
    requestAnimationFrame(() => scrollDown(true));
  }

  function saveHistory() {
    store.set("medirag-msgs-" + state.sessionId, state.messages.slice(-40));
  }

  // ------------------------------------------------------------------ send
  function setBusy(b) {
    state.busy = b;
    E.sendBtn.classList.toggle("is-busy", b);
    E.sendBtn.setAttribute("aria-label", b ? "Stop generating" : "Send");
    updateSendState();
  }
  function updateSendState() {
    E.sendBtn.disabled = !state.busy && !E.input.value.trim();
  }

  async function send() {
    const text = E.input.value.trim();
    if (!text || state.busy) return;
    if (!state.online) { toast("Still connecting to the server — try again in a moment.", "error"); return; }

    const useFiles = E.useFiles.checked && state.docs.length > 0;
    const useKb = E.useKb.checked && !!state.health?.kb_available;
    if (!useFiles && !useKb) {
      toast(state.docs.length ? "Turn on at least one source in the panel." : "Upload a file first (or enable the knowledge base).", "error");
      if (!state.docs.length) E.fileInput.click();
      return;
    }

    const history = state.messages.slice(-6).map(({ role, content }) => ({ role, content: content.slice(0, 7000) }));
    state.messages.push({ role: "user", content: text });
    E.input.value = "";
    autosize();
    showWelcome();
    userMessage(text);
    const msgEl = assistantMessage();
    const answerEl = $(".answer", msgEl);
    scrollDown(true);
    setBusy(true);

    const act = activeDocs().map((d) => d.id);
    const payload = {
      session_id: state.sessionId,
      message: text,
      history,
      use_files: useFiles,
      use_kb: useKb,
      doc_ids: act.length && act.length < state.docs.length ? act : null,
      stream: true,
    };

    let raw = "", sources = [], pendingFrame = false;
    const paint = () => {
      pendingFrame = false;
      answerEl.innerHTML = markdown(raw);
      answerEl.classList.add("cursor");
      scrollDown();
    };

    state.controller = new AbortController();
    try {
      const res = await fetch(API + "/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal: state.controller.signal,
      });
      if (!res.ok || !res.body) {
        let msg = `Request failed (${res.status})`;
        try { const d = await res.json(); msg = typeof d.detail === "string" ? d.detail : msg; } catch { /* ignore */ }
        throw new Error(msg);
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        let idx;
        while ((idx = buf.indexOf("\n\n")) >= 0) {
          const chunk = buf.slice(0, idx); buf = buf.slice(idx + 2);
          const line = chunk.split("\n").find((l) => l.startsWith("data:"));
          if (!line) continue;
          let ev; try { ev = JSON.parse(line.slice(5)); } catch { continue; }
          if (ev.type === "sources") sources = ev.sources || [];
          else if (ev.type === "token") { raw += ev.text; if (!pendingFrame) { pendingFrame = true; requestAnimationFrame(paint); } }
          else if (ev.type === "error") throw new Error(ev.message);
        }
      }
    } catch (e) {
      if (e.name === "AbortError") raw += raw ? "\n\n_(stopped)_" : "_(stopped)_";
      else {
        msgEl.classList.add("msg--error");
        raw = raw || `Sorry, something went wrong: ${e.message || e}`;
      }
    } finally {
      state.controller = null;
      answerEl.classList.remove("cursor");
      answerEl.innerHTML = markdown(raw || "_No answer was returned._");
      msgEl._raw = raw;
      renderSources(msgEl, sources);
      state.messages.push({ role: "assistant", content: raw, sources });
      saveHistory();
      setBusy(false);
      scrollDown();
      if (window.matchMedia("(min-width: 961px)").matches) E.input.focus();
    }
  }

  // ------------------------------------------------------------------ composer
  function autosize() {
    E.input.style.height = "auto";
    E.input.style.height = Math.min(E.input.scrollHeight, 200) + "px";
    updateSendState();
  }
  E.input.addEventListener("input", autosize);
  E.input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing && window.matchMedia("(hover: hover)").matches) {
      e.preventDefault();
      send();
    }
  });
  E.composer.addEventListener("submit", (e) => {
    e.preventDefault();
    if (state.busy) state.controller?.abort();
    else send();
  });
  E.attachBtn.addEventListener("click", () => E.fileInput.click());

  // ------------------------------------------------------------------ upload wiring
  E.fileInput.addEventListener("change", () => { uploadFiles(E.fileInput.files); E.fileInput.value = ""; });
  E.dropzone.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); E.fileInput.click(); } });

  let dragDepth = 0;
  const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
  window.addEventListener("dragenter", (e) => { if (!hasFiles(e)) return; e.preventDefault(); dragDepth++; E.dropOverlay.hidden = false; E.dropzone.classList.add("is-over"); });
  window.addEventListener("dragover", (e) => { if (hasFiles(e)) e.preventDefault(); });
  window.addEventListener("dragleave", (e) => { if (!hasFiles(e)) return; dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) { E.dropOverlay.hidden = true; E.dropzone.classList.remove("is-over"); } });
  window.addEventListener("drop", (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    dragDepth = 0; E.dropOverlay.hidden = true; E.dropzone.classList.remove("is-over");
    uploadFiles(e.dataTransfer.files);
  });
  // paste files straight into the chat box
  E.input.addEventListener("paste", (e) => {
    const files = [...(e.clipboardData?.files || [])];
    if (files.length) { e.preventDefault(); uploadFiles(files); }
  });

  // ------------------------------------------------------------------ sidebar (mobile drawer)
  function openSidebar() { E.sidebar.classList.add("is-open"); E.backdrop.hidden = false; }
  function closeSidebar() { E.sidebar.classList.remove("is-open"); E.backdrop.hidden = true; }
  E.openSidebar.addEventListener("click", openSidebar);
  E.closeSidebar.addEventListener("click", closeSidebar);
  E.backdrop.addEventListener("click", closeSidebar);
  window.addEventListener("keydown", (e) => { if (e.key === "Escape") closeSidebar(); });

  // ------------------------------------------------------------------ toggles
  E.useFiles.addEventListener("change", updateScope);
  E.useKb.addEventListener("change", updateScope);

  // ------------------------------------------------------------------ new chat
  async function newChat() {
    if (state.busy) state.controller?.abort();
    const keepFiles = state.docs.length > 0 && confirmKeepFiles();
    if (!keepFiles) {
      api(`/api/session/${encodeURIComponent(state.sessionId)}`, { method: "DELETE" }).catch(() => {});
      store.del("medirag-msgs-" + state.sessionId);
      state.sessionId = uid();
      store.set("medirag-session", state.sessionId);
      state.docs = [];
      state.disabled.clear();
      store.set("medirag-disabled", []);
      if (state.health?.kb_available) E.useKb.checked = true;
      renderDocs();
    } else {
      store.del("medirag-msgs-" + state.sessionId);
    }
    state.messages = [];
    renderHistory();
    closeSidebar();
    E.input.focus();
  }
  // Keep uploaded files for the new conversation unless the user opts out.
  function confirmKeepFiles() {
    return window.confirm("Keep your uploaded files for the new chat?\n\nOK = keep files · Cancel = start completely fresh");
  }
  E.newChat.addEventListener("click", newChat);
  E.newChatTop.addEventListener("click", newChat);

  // ------------------------------------------------------------------ theme
  E.themeBtn.addEventListener("click", () => {
    const cur = document.documentElement.dataset.theme ||
      (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    const next = cur === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("medirag-theme", next); } catch { /* ignore */ }
  });

  // ------------------------------------------------------------------ boot
  renderSuggestions();
  renderHistory();
  renderDocs();
  updateScope();
  autosize();
  checkHealth();
})();
