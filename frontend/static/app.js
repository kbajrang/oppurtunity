(() => {
  const $ = (selector) => document.querySelector(selector);
  const form = $("#crawl-form");
  const urlInput = $("#url-input");
  const startButton = $("#start-button");
  const formError = $("#form-error");
  const emptyState = $("#empty-state");
  const runView = $("#run-view");
  const historyList = $("#history-list");
  const resultBody = $("#results-body");
  const PAGE_SIZE = 100;
  let activeRun = null;
  let activeTab = "application_link";
  let allPages = [];
  let visibleLimit = PAGE_SIZE;
  let pollTimer = null;
  let toastTimer = null;

  $("#current-date").textContent = new Intl.DateTimeFormat(undefined, { weekday: "long", month: "long", day: "numeric", year: "numeric" }).format(new Date()).toUpperCase();

  const number = (value) => new Intl.NumberFormat().format(value || 0);
  const dateLabel = (value) => {
    if (!value) return "—";
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? "—" : new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
  };
  const safeUrl = (value) => {
    try {
      const url = new URL(value);
      return ["http:", "https:"].includes(url.protocol) ? url.href : null;
    } catch { return null; }
  };

  function showToast(message) {
    const toast = $("#toast");
    toast.textContent = message;
    toast.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toast.classList.remove("show"), 2800);
  }

  async function api(path, options = {}) {
    const response = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.detail || `Request failed (${response.status})`);
    return body;
  }

  async function fetchAllPages(runId, filters = {}) {
    const results = [];
    const pageLimit = 500;
    for (let offset = 0; ; offset += pageLimit) {
      const params = new URLSearchParams({ ...filters, limit: String(pageLimit), offset: String(offset) });
      const page = await api(`/crawls/${runId}/pages?${params}`);
      results.push(...page);
      if (page.length < pageLimit) return results;
    }
  }

  function setCurrentRun(run) {
    activeRun = run;
    emptyState.hidden = Boolean(run);
    runView.hidden = !run;
    if (!run) return;
    const host = (() => { try { return new URL(run.seed_url).hostname; } catch { return run.seed_url; } })();
    $("#run-domain").textContent = host;
    $("#run-meta").textContent = `Run ${run.id} · Started ${dateLabel(run.started_at)}`;
    const status = $("#run-status");
    status.textContent = run.status === "running" ? "In progress" : run.status;
    status.className = `run-status ${run.status === "running" ? "running" : run.status === "failed" ? "failed" : ""}`;
    const stats = run.stats || {};
    $("#stat-fetched").textContent = number(stats.pages_fetched);
    $("#pages-foot").textContent = `of ${number(stats.pages_discovered)} discovered`;
    $("#stat-apps").textContent = number(stats.application_links);
    $("#stat-docs").textContent = number(stats.documents_discovered);
    $("#stat-failed").textContent = number(stats.pages_failed);
    $("#tab-app-count").textContent = number(stats.application_links);
    $("#tab-doc-count").textContent = number(stats.documents_discovered);
    $("#tab-page-count").textContent = number(stats.pages_fetched);
    $("#tab-fail-count").textContent = number(stats.pages_failed);
    $("#export-button").disabled = !stats.pages_discovered;
  }

  async function loadRun(runId, { refreshHistory = true } = {}) {
    try {
      const run = await api(`/crawls/${runId}`);
      setCurrentRun(run);
      await Promise.all([loadResults(), loadActivity()]);
      if (refreshHistory) await loadHistory();
      if (run.status === "running") startPolling(runId);
      else stopPolling();
    } catch (error) {
      showToast(error.message || "Could not load this run.");
    }
  }

  async function loadResults() {
    if (!activeRun) return;
    const filters = {};
    if (activeTab === "failed") filters.state = "failed";
    else if (activeTab === "html") { filters.state = "fetched"; filters.kind = "html"; }
    else filters.kind = activeTab;
    try {
      allPages = await fetchAllPages(activeRun.id, filters);
      renderResults();
    } catch (error) {
      allPages = [];
      renderResults();
      showToast(error.message || "Could not load discoveries.");
    }
  }

  function renderResults() {
    const query = $("#result-search").value.trim().toLocaleLowerCase();
    const matches = allPages.filter((page) => [page.title, page.url, page.anchor_text, page.error, page.skip_reason]
      .filter(Boolean).join(" ").toLocaleLowerCase().includes(query));
    const rows = matches.slice(0, visibleLimit);
    resultBody.replaceChildren();
    for (const page of rows) {
      const tr = document.createElement("tr");
      const mainCell = document.createElement("td");
      mainCell.className = "page-cell";
      const titleLink = document.createElement("a");
      titleLink.className = "page-title";
      titleLink.textContent = page.title || page.anchor_text || page.url;
      titleLink.href = safeUrl(page.url) || "#";
      titleLink.target = "_blank";
      titleLink.rel = "noopener noreferrer";
      const urlText = document.createElement("span");
      urlText.className = "page-url";
      urlText.textContent = page.url;
      mainCell.append(titleLink, urlText);

      const sourceCell = document.createElement("td");
      sourceCell.className = "found-on";
      sourceCell.textContent = page.discovered_from || "Seed page";
      const statusCell = document.createElement("td");
      const chip = document.createElement("span");
      chip.className = `status-chip ${page.state === "failed" ? "failed" : page.state === "fetched" ? "fetched" : ""}`;
      chip.textContent = page.state === "failed" ? (page.error || "Could not reach") : page.state === "discovered" ? "Found" : page.state === "skipped" ? (page.skip_reason || "Skipped") : page.state;
      statusCell.append(chip);
      const actionCell = document.createElement("td");
      const openLink = document.createElement("a");
      openLink.className = "open-link";
      openLink.href = safeUrl(page.url) || "#";
      openLink.target = "_blank";
      openLink.rel = "noopener noreferrer";
      openLink.textContent = "↗";
      openLink.setAttribute("aria-label", `Open ${page.title || page.url} in a new tab`);
      actionCell.append(openLink);
      tr.append(mainCell, sourceCell, statusCell, actionCell);
      resultBody.append(tr);
    }
    $("#table-empty").hidden = rows.length > 0;
    $("#result-count").textContent = `${number(matches.length)} ${matches.length === 1 ? "result" : "results"}`;
    $("#visible-count").textContent = `Showing ${number(rows.length)} of ${number(matches.length)}`;
    $("#load-more").hidden = rows.length >= matches.length;
  }

  async function loadActivity() {
    if (!activeRun) return;
    try {
      const events = await api(`/crawls/${activeRun.id}/log?limit=100`);
      const activity = $("#activity-list");
      activity.replaceChildren();
      for (const event of events) {
        const row = document.createElement("div");
        row.className = "activity-item";
        const time = document.createElement("span");
        time.className = "activity-time";
        time.textContent = dateLabel(event.ts);
        const label = document.createElement("span");
        label.className = "activity-event";
        label.textContent = event.event.replaceAll("_", " ");
        const detail = document.createElement("span");
        detail.className = "activity-detail";
        detail.textContent = [event.url, event.detail].filter(Boolean).join(" · ") || "—";
        row.append(time, label, detail);
        activity.append(row);
      }
      $("#activity-count").textContent = `${events.length} ${events.length === 1 ? "event" : "events"}`;
    } catch { /* Logs are supplementary; the main run view remains useful without them. */ }
  }

  async function loadHistory() {
    try {
      const runs = await api("/crawls?limit=8");
      historyList.replaceChildren();
      if (!runs.length) {
        const empty = document.createElement("div");
        empty.className = "history-empty";
        empty.textContent = "Your completed research runs will show up here.";
        historyList.append(empty);
        return;
      }
      for (const run of runs) {
        const item = document.createElement("button");
        item.type = "button";
        item.className = "history-item";
        const icon = document.createElement("span");
        icon.className = "history-icon";
        icon.textContent = "↗";
        const info = document.createElement("span");
        info.className = "history-info";
        const domain = document.createElement("span");
        domain.className = "history-domain";
        try { domain.textContent = new URL(run.seed_url).hostname; } catch { domain.textContent = run.seed_url; }
        const meta = document.createElement("span");
        meta.className = "history-meta";
        meta.textContent = `${run.status} · ${dateLabel(run.started_at)}`;
        info.append(domain, meta);
        const count = document.createElement("span");
        count.className = "history-count";
        count.textContent = `${number(run.stats?.application_links)} applications`;
        const arrow = document.createElement("span");
        arrow.className = "history-count";
        arrow.textContent = "→";
        item.append(icon, info, count, arrow);
        item.addEventListener("click", () => { activeTab = "application_link"; selectTab(activeTab); loadRun(run.id); window.scrollTo({ top: 0, behavior: "smooth" }); });
        historyList.append(item);
      }
    } catch {
      historyList.innerHTML = '<div class="history-empty">History will appear when the database is available.</div>';
    }
  }

  function selectTab(kind) {
    activeTab = kind;
    visibleLimit = PAGE_SIZE;
    document.querySelectorAll(".tab").forEach((tab) => {
      const selected = tab.dataset.kind === kind;
      tab.classList.toggle("active", selected);
      tab.setAttribute("aria-selected", String(selected));
    });
    $("#result-search").value = "";
    loadResults();
  }

  function stopPolling() {
    clearTimeout(pollTimer);
    pollTimer = null;
  }

  function startPolling(runId) {
    stopPolling();
    pollTimer = setTimeout(async () => {
      try {
        const run = await api(`/crawls/${runId}`);
        if (activeRun?.id !== runId) return;
        setCurrentRun(run);
        await Promise.all([loadResults(), loadActivity(), loadHistory()]);
        if (run.status === "running") startPolling(runId);
        else showToast(run.status === "completed" ? "Research run complete." : `Run ${run.status}.`);
      } catch { startPolling(runId); }
    }, 2500);
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    formError.hidden = true;
    let url = urlInput.value.trim();
    if (url && !/^[a-z][a-z\d+.-]*:\/\//i.test(url)) url = `https://${url}`;
    if (!safeUrl(url)) {
      formError.textContent = "Enter a valid website address that starts with a domain name or https://.";
      formError.hidden = false;
      urlInput.focus();
      return;
    }
    const payload = { url };
    for (const [field, selector] of [["max_pages", "#max-pages"], ["max_depth", "#max-depth"], ["max_seconds", "#max-seconds"]]) {
      const raw = $(selector).value.trim();
      if (raw) payload[field] = Number(raw);
    }
    startButton.disabled = true;
    startButton.querySelector("span:first-child").textContent = "Starting…";
    try {
      const result = await api("/crawls", { method: "POST", body: JSON.stringify(payload) });
      activeTab = "application_link";
      selectTab(activeTab);
      await loadRun(result.run_id);
      showToast("Scout is mapping the website now.");
      $("#results").scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (error) {
      formError.textContent = error.message || "Could not start the research run.";
      formError.hidden = false;
    } finally {
      startButton.disabled = false;
      startButton.querySelector("span:first-child").textContent = "Start scouting";
    }
  });

  $("#advanced-toggle").addEventListener("click", (event) => {
    const expanded = event.currentTarget.getAttribute("aria-expanded") === "true";
    event.currentTarget.setAttribute("aria-expanded", String(!expanded));
    $("#advanced-fields").hidden = expanded;
    event.currentTarget.querySelector("span:first-child").textContent = expanded ? "＋" : "−";
  });
  urlInput.addEventListener("input", () => $(".url-field").classList.toggle("has-value", Boolean(urlInput.value)));
  $("#clear-url").addEventListener("click", () => { urlInput.value = ""; urlInput.focus(); $(".url-field").classList.remove("has-value"); });
  document.querySelectorAll(".tab").forEach((tab) => tab.addEventListener("click", () => selectTab(tab.dataset.kind)));
  $("#result-search").addEventListener("input", () => { visibleLimit = PAGE_SIZE; renderResults(); });
  $("#load-more").addEventListener("click", () => { visibleLimit += PAGE_SIZE; renderResults(); });
  $("#refresh-button").addEventListener("click", async () => { await loadHistory(); if (activeRun) await loadRun(activeRun.id, { refreshHistory: false }); else showToast("Research overview refreshed."); });
  $("#export-button").addEventListener("click", async () => {
    if (!activeRun) return;
    try {
      const pages = await fetchAllPages(activeRun.id);
      const columns = ["url", "kind", "state", "skip_reason", "depth", "title", "http_status", "discovered_from", "anchor_text"];
      const quote = (value) => `"${String(value ?? "").replaceAll('"', '""')}"`;
      const csv = [columns.join(","), ...pages.map((page) => columns.map((key) => quote(page[key])).join(","))].join("\r\n");
      const link = document.createElement("a");
      link.href = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
      link.download = `scout-run-${activeRun.id}-urls.csv`;
      link.click();
      URL.revokeObjectURL(link.href);
    } catch (error) { showToast(error.message || "Export could not be created."); }
  });

  loadHistory().then(async () => {
    const selected = new URLSearchParams(window.location.search).get("run");
    const runs = await api("/crawls?limit=1").catch(() => []);
    const runId = selected && /^\d+$/.test(selected) ? Number(selected) : runs[0]?.id;
    if (runId) loadRun(runId);
  });
})();
