// Okno czatu (k6, D10). Bez frameworka i bez zewnętrznych plików; treść z serwera wstawiana wyłącznie przez textContent.
// Historia tylko w tej karcie przeglądarki (identyfikator rozmowy w sessionStorage); trwała – w chat_log po stronie serwera.
"use strict";

(function () {
  const $ = (id) => document.getElementById(id);
  const POLL_MS = 1000;
  const STATUS_MS = 15000;
  let status = null;
  let current = null;            // {jobId, started, timer, poll, qEl}
  let pendingCloud = null;       // pytanie czekające na potwierdzenie podglądu chmury

  // --- identyfikator rozmowy (karta przeglądarki); crypto.randomUUID wymaga HTTPS, getRandomValues – nie --------------------
  function sessionId() {
    let id = sessionStorage.getItem("aip-chat-session");
    if (!id) {
      const b = new Uint8Array(16);
      crypto.getRandomValues(b);
      id = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
      sessionStorage.setItem("aip-chat-session", id);
    }
    return id;
  }

  async function api(method, path, body) {
    const opts = { method, headers: { "Accept": "application/json" }, credentials: "same-origin" };
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const r = await fetch(path, opts);
    let data = null;
    try { data = await r.json(); } catch (e) { data = null; }
    if (!r.ok) {
      const msg = data && typeof data.detail === "string" ? data.detail : `Błąd serwera (HTTP ${r.status}).`;
      throw new Error(msg);
    }
    return data;
  }

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = String(text);
    return e;
  }

  function scrollDown() {
    const c = $("conversation");
    c.scrollTop = c.scrollHeight;
  }

  // --- nagłówek i stan usługi -----------------------------------------------------------------------------------------------
  async function refreshStatus() {
    try {
      status = await api("GET", "api/status");
    } catch (e) {
      $("model-badge").textContent = "usługa niedostępna";
      $("model-badge").className = "badge err";
      return;
    }
    $("plant").textContent = status.plant;
    document.title = `Czat AI – ${status.plant}`;
    const m = status.model;
    const mb = $("model-badge");
    mb.textContent = m.state === "ready" ? `${m.name}: gotowy` : m.state === "warming" ? "model się uruchamia" : `model: ${m.text}`;
    mb.className = "badge " + (m.state === "ready" ? "ok" : m.state === "warming" ? "warn" : "err");
    const warming = m.state === "warming";
    $("warming").textContent = status.warming_text;
    $("warming").classList.toggle("hidden", !warming);
    setInputEnabled(!warming && !current);
    const cb = $("cloud-badge");
    cb.textContent = status.cloud.enabled ? "chmura: dostępna" : "chmura: wyłączona";
    cb.className = "badge " + (status.cloud.enabled ? "warn" : "");
    $("age-badge").textContent = status.data_age.text;
    const age = status.data_age.seconds;
    $("age-badge").className = "badge " + (age === null ? "err" : age < 60 ? "ok" : age < 3600 ? "warn" : "err");
    $("question").maxLength = status.max_question;
    renderSuggestions();
    renderCloud();
  }

  function renderSuggestions() {
    const box = $("suggestions");
    if (box.childElementCount) return;
    for (const q of status.suggestions) {
      const b = el("button", "chip", q);
      b.type = "button";
      b.addEventListener("click", () => { $("question").value = q; submit(); });
      box.appendChild(b);
    }
  }

  function renderCloud() {
    const c = status.cloud;
    $("cloud-controls").classList.toggle("hidden", !c.enabled);
    if (!c.enabled) { $("cloud-toggle").checked = false; return; }
    const sel = $("cloud-choice");
    if (!sel.childElementCount) {
      for (const ch of c.choices) {
        const o = el("option", null, ch.label);
        o.value = ch.id;
        sel.appendChild(o);
      }
    }
    const tbody = $("quota-rows");
    tbody.replaceChildren();
    for (const r of c.panel.rows) {
      const tr = el("tr");
      for (const v of [r.name, r.today, r.minute, r.reset, r.state_text]) tr.appendChild(el("td", null, v));
      tbody.appendChild(tr);
    }
    $("quota-note").textContent = c.panel.note;
  }

  function setInputEnabled(on) {
    $("ask-btn").disabled = !on;
    $("question").disabled = !on;
    for (const b of $("suggestions").querySelectorAll("button")) b.disabled = !on;
  }

  // --- pytanie --------------------------------------------------------------------------------------------------------------
  async function submit() {
    const q = $("question").value.trim();
    if (!q || current) return;
    const useCloud = !!(status && status.cloud.enabled && $("cloud-toggle").checked);
    if (useCloud) {
      return showPreview(q);
    }
    await start("api/ask", { session_id: sessionId(), question: q, use_cloud: false, cloud_choice: "auto" }, q);
  }

  async function showPreview(q) {
    try {
      const p = await api("POST", "api/cloud/preview", { session_id: sessionId(), question: q, cloud_choice: $("cloud-choice").value });
      pendingCloud = { q: q, id: p.preview_id };   // U5: wysłać można tylko treść z tego podglądu
      $("preview-note").textContent = p.note;
      $("preview-model").textContent = p.model;
      $("preview-payload").textContent = JSON.stringify(p.payload, null, 2);
      $("preview").classList.remove("hidden");
    } catch (e) {
      addQuestion(q);
      addCard({ status: "error", text: e.message, notes: [] });
    }
  }

  async function start(path, body, questionText) {
    const qEl = questionText ? addQuestion(questionText) : null;
    $("question").value = "";
    let job;
    try {
      job = await api("POST", path, body);
    } catch (e) {
      addCard({ status: "error", text: e.message, notes: [] });
      return;
    }
    current = { jobId: job.job_id, started: Date.now(), qEl };
    setInputEnabled(false);
    $("progress-stage").textContent = "";
    $("progress-time").textContent = "0 s";
    $("progress").classList.remove("hidden");
    current.timer = setInterval(() => {
      $("progress-time").textContent = `${Math.floor((Date.now() - current.started) / 1000)} s`;
    }, 250);
    current.poll = setInterval(poll, POLL_MS);
  }

  async function poll() {
    if (!current) return;
    const id = current.jobId;
    let s;
    try {
      s = await api("GET", `api/jobs/${encodeURIComponent(id)}?session_id=${encodeURIComponent(sessionId())}`);
    } catch (e) {
      finish();
      addCard({ status: "error", text: e.message, notes: [] });
      return;
    }
    if (!current || current.jobId !== id) return;
    if (s.state === "running") {
      $("progress-stage").textContent = s.stage;
      return;
    }
    finish();
    if (s.state === "done") addCard(s.card);
  }

  function finish() {
    if (!current) return;
    clearInterval(current.timer);
    clearInterval(current.poll);
    current = null;
    $("progress").classList.add("hidden");
    setInputEnabled(!(status && status.model.state === "warming"));
    $("question").focus();
  }

  async function cancel() {
    if (!current) return;
    const id = current.jobId;
    finish();
    addCard({ status: "cancelled", text: "Przerwano – odpowiedź nie zostanie pokazana. Pytanie nie trafi do wątku rozmowy.",
              notes: [] });
    try { await api("POST", `api/jobs/${encodeURIComponent(id)}/cancel`, { session_id: sessionId() }); } catch (e) { /* bez znaczenia */ }
  }

  // --- karta odpowiedzi (D8) ------------------------------------------------------------------------------------------------
  function addQuestion(text) {
    $("intro").classList.add("hidden");
    const q = el("div", "q", text);
    $("conversation").appendChild(q);
    scrollDown();
    return q;
  }

  function linkTarget() {
    // w ramce Grafany link otwiera pulpit w tym samym oknie Grafany; okno samodzielne – nowa karta
    return window.top !== window.self ? "_top" : "_blank";
  }

  function addCard(c) {
    const card = el("div", "card " + (c.status || "ok"));
    card.appendChild(el("p", "text", c.text));
    if (c.notes && c.notes.length) {
      const ul = el("ul", "notes");
      for (const n of c.notes) ul.appendChild(el("li", null, n));
      card.appendChild(ul);
    }
    if (c.headers && c.headers.length) {
      const wrap = el("div", "tablewrap");
      const t = el("table", "result");
      const head = el("tr");
      for (const h of c.headers) head.appendChild(el("th", null, h));
      const thead = el("thead");
      thead.appendChild(head);
      t.appendChild(thead);
      const tb = el("tbody");
      for (const r of c.rows) {
        const tr = el("tr");
        for (const v of r) tr.appendChild(el("td", null, v));
        tb.appendChild(tr);
      }
      t.appendChild(tb);
      wrap.appendChild(t);
      card.appendChild(wrap);
      if (c.more_rows) card.appendChild(el("div", "more", `… i ${c.more_rows} wierszy więcej w pliku CSV.`));
    }
    const meta = el("div", "meta");
    if (c.period) meta.appendChild(el("span", null, `Zakres: ${c.period}`));
    if (c.confidence) {
      const conf = el("span", c.confidence === "wysoka" ? "conf-high" : "conf-medium", `Pewność: ${c.confidence}`);
      conf.title = c.confidence === "wysoka" ? "Liczby z narzędzia napisanego przez nas" : "Liczby z zapytania SQL modelu, sprawdzonego przez walidator";
      meta.appendChild(conf);
    }
    if (c.source) meta.appendChild(el("span", null, `Źródło: ${c.source}`));
    const tail = [c.model, c.latency_s !== null && c.latency_s !== undefined ? `czas odpowiedzi ${String(c.latency_s).replace(".", ",")} s` : null]
      .filter(Boolean).join(", ");
    if (tail) meta.appendChild(el("span", null, tail));
    if (meta.childElementCount) card.appendChild(meta);
    if (c.query) {
      const d = el("details");
      d.appendChild(el("summary", null, c.query_kind === "sql" ? "Pokaż zapytanie (SQL)" : "Pokaż zapytanie (narzędzie i parametry)"));
      d.appendChild(el("pre", null, c.query));
      card.appendChild(d);
    }
    const actions = el("div", "actions");
    for (const ch of c.choices || []) {
      const b = el("button", "chip", ch.label);
      b.type = "button";
      b.addEventListener("click", () => {
        if (current) return;
        start("api/clarify", { session_id: sessionId(), choice_id: ch.id }, ch.label);
      });
      actions.appendChild(b);
    }
    if (c.csv) {
      const a = el("a", "button", c.csv.kind === "report" ? "Pobierz CSV (raport)" : "Pobierz CSV");
      a.href = c.csv.url;
      a.setAttribute("download", c.csv.filename);
      a.title = `${c.csv.filename} – separator „;”, przecinek dziesiętny; plik ważny ${c.csv.valid_days} dni`;
      actions.appendChild(a);
    }
    for (const l of c.links || []) {
      const a = el("a", "button", `Otwórz w Grafanie: ${l.title}`);
      a.href = l.url;
      a.target = linkTarget();
      a.rel = "noopener noreferrer";
      actions.appendChild(a);
    }
    if (actions.childElementCount) card.appendChild(actions);
    $("conversation").appendChild(card);
    scrollDown();
  }

  // --- zdarzenia ------------------------------------------------------------------------------------------------------------
  document.addEventListener("DOMContentLoaded", () => {
    $("ask-form").addEventListener("submit", (e) => { e.preventDefault(); submit(); });
    $("question").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); }
    });
    $("cancel-btn").addEventListener("click", cancel);
    $("new-btn").addEventListener("click", async () => {
      if (current) return;
      try { await api("POST", "api/new", { session_id: sessionId() }); } catch (e) { /* okno i tak zaczyna od nowa */ }
      $("conversation").replaceChildren($("intro"));
      $("intro").classList.remove("hidden");
    });
    $("preview-cancel").addEventListener("click", () => { pendingCloud = null; $("preview").classList.add("hidden"); });
    $("preview-send").addEventListener("click", () => {
      const p = pendingCloud;
      pendingCloud = null;
      $("preview").classList.add("hidden");
      if (p) start("api/ask", { session_id: sessionId(), question: p.q, use_cloud: true, preview_id: p.id }, p.q);
    });
    refreshStatus();
    setInterval(refreshStatus, STATUS_MS);
  });
})();
