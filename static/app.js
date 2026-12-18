const STATUS_LABELS = {
  increased: "Подорожал",
  decreased: "Подешевел",
  added: "Новый",
  removed: "Исчез",
  stock_changed: "Остаток",
  unchanged: "Без изменений",
};

const el = (id) => document.getElementById(id);

let comparisons = [];
let activeId = null;
let itemsReqSeq = 0;
let searchTimer = null;

function setMsg(node, text) {
  node.textContent = text;
  node.hidden = !text;
}

async function readError(resp) {
  try {
    const data = await resp.json();
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail)) {
      return data.detail.map((d) => d.msg || JSON.stringify(d)).join("; ");
    }
  } catch (_) {
    // ignore invalid json
  }
  return `Ошибка HTTP ${resp.status}`;
}

function fmtPrice(val) {
  if (val === null || val === undefined) return "—";
  return val.toLocaleString("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function fmtDelta(val) {
  if (val === null || val === undefined) return "—";
  const sign = val > 0 ? "+" : "";
  return `${sign}${fmtPrice(val)}`;
}

function fmtPct(val) {
  if (val === null || val === undefined) return "—";
  const sign = val > 0 ? "+" : "";
  return `${sign}${val.toFixed(2)}%`;
}

function fmtStock(oldVal, newVal) {
  if (oldVal === null && newVal === null) return "—";
  return `${oldVal ?? "—"} → ${newVal ?? "—"}`;
}

function fmtDate(iso) {
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  return dt.toLocaleString("ru-RU", { dateStyle: "short", timeStyle: "short" });
}

function buildFilterParams() {
  const params = new URLSearchParams();
  const status = el("filter-status").value;
  const search = el("filter-search").value.trim();
  if (status) params.set("status", status);
  if (search) params.set("search", search);
  if (el("filter-changed").checked) params.set("only_changed", "true");
  if (el("filter-alerts").checked) params.set("only_alerts", "true");
  params.set("sort_by", el("filter-sort").value);
  params.set("order", el("filter-order").value);
  return params;
}

function renderHistory() {
  const list = el("history-list");
  list.replaceChildren();
  el("history-empty").hidden = comparisons.length > 0;

  for (const comp of comparisons) {
    const li = document.createElement("li");
    li.className = "history-item" + (comp.id === activeId ? " active" : "");

    const info = document.createElement("div");
    const title = document.createElement("div");
    title.className = "history-name";
    title.textContent = `#${comp.id} ${comp.supplier_name}`;

    const sub = document.createElement("div");
    sub.className = "muted small";
    sub.textContent = `${fmtDate(comp.created_at)} · ${comp.total_items} поз.`;
    if (comp.alerts_count > 0) {
      sub.textContent += ` · !${comp.alerts_count}`;
    }

    info.append(title, sub);

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "btn-del";
    delBtn.title = "Удалить сверку";
    delBtn.textContent = "×";
    delBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      handleDelete(comp);
    });

    li.append(info, delBtn);
    li.addEventListener("click", () => selectComparison(comp.id));
    list.append(li);
  }
}

function renderDetailHeader(comp) {
  el("detail-title").textContent = `#${comp.id} ${comp.supplier_name}`;
  el("detail-meta").textContent =
    `${comp.old_filename} → ${comp.new_filename} · ` +
    `порог +${comp.alert_threshold_pct}% · ${fmtDate(comp.created_at)}`;
  const noteNode = el("detail-note");
  noteNode.textContent = comp.summary_note || "";
  noteNode.hidden = !comp.summary_note;

  const stats = [
    ["Всего", comp.total_items, false],
    ["Подорожали", comp.increased_count, false],
    ["Подешевели", comp.decreased_count, false],
    ["Новые", comp.added_count, false],
    ["Исчезли", comp.removed_count, false],
    ["Остаток", comp.stock_changed_count, false],
    ["Алерты", comp.alerts_count, comp.alerts_count > 0],
    ["Проверено", `${comp.reviewed_count}/${comp.total_items}`, false],
  ];

  const grid = el("stats-grid");
  grid.replaceChildren();
  for (const [label, value, isAlert] of stats) {
    const box = document.createElement("div");
    box.className = "stat" + (isAlert ? " alert" : "");
    const v = document.createElement("div");
    v.className = "stat-val";
    v.textContent = String(value);
    const l = document.createElement("div");
    l.className = "stat-lbl";
    l.textContent = label;
    box.append(v, l);
    grid.append(box);
  }
}

function makeCell(text, cls = "") {
  const td = document.createElement("td");
  if (cls) td.className = cls;
  td.textContent = text;
  return td;
}

function renderItems(items) {
  const tbody = el("items-tbody");
  tbody.replaceChildren();
  el("items-empty").hidden = items.length > 0;

  for (const item of items) {
    const tr = document.createElement("tr");
    if (item.is_alert) tr.className = "row-alert";

    const stTd = document.createElement("td");
    const badge = document.createElement("span");
    badge.className = `badge st-${item.status}`;
    badge.textContent = STATUS_LABELS[item.status] || item.status;
    stTd.append(badge);
    if (item.is_alert) {
      const a = document.createElement("span");
      a.className = "badge st-alert";
      a.textContent = "!";
      stTd.append(a);
    }

    const revTd = document.createElement("td");
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = item.reviewed;
    cb.addEventListener("change", () => patchReviewed(item.id, cb));
    revTd.append(cb);

    const comTd = document.createElement("td");
    const inp = document.createElement("input");
    inp.type = "text";
    inp.className = "comment-input";
    inp.maxLength = 500;
    inp.value = item.comment;
    inp.dataset.saved = item.comment;
    inp.addEventListener("blur", () => patchComment(item.id, inp));
    inp.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        inp.blur();
      }
    });
    comTd.append(inp);

    tr.append(
      makeCell(item.sku),
      makeCell(item.name),
      makeCell(fmtPrice(item.old_price), "num"),
      makeCell(fmtPrice(item.new_price), "num"),
      makeCell(fmtDelta(item.delta_abs), "num"),
      makeCell(fmtPct(item.delta_pct), "num"),
      makeCell(fmtStock(item.old_stock, item.new_stock), "num"),
      stTd,
      revTd,
      comTd,
    );
    tbody.append(tr);
  }
}

async function loadComparisons() {
  const resp = await fetch("/api/comparisons");
  if (!resp.ok) throw new Error(await readError(resp));
  comparisons = await resp.json();
  renderHistory();
  if (activeId !== null) {
    const active = comparisons.find((c) => c.id === activeId);
    if (active) renderDetailHeader(active);
  }
}

async function loadItems() {
  if (activeId === null) return;
  const seq = ++itemsReqSeq;
  setMsg(el("detail-error"), "");
  const params = buildFilterParams();
  const resp = await fetch(`/api/comparisons/${activeId}/items?${params}`);
  if (seq !== itemsReqSeq) return;
  if (!resp.ok) {
    setMsg(el("detail-error"), await readError(resp));
    return;
  }
  const items = await resp.json();
  renderItems(items);
}

async function selectComparison(id) {
  activeId = id;
  renderHistory();
  const comp = comparisons.find((c) => c.id === id);
  if (!comp) {
    el("detail-section").hidden = true;
    el("detail-empty").hidden = false;
    return;
  }
  el("detail-empty").hidden = true;
  el("detail-section").hidden = false;
  renderDetailHeader(comp);
  await loadItems();
}

async function patchReviewed(itemId, cb) {
  setMsg(el("detail-error"), "");
  cb.disabled = true;
  try {
    const resp = await fetch(`/api/items/${itemId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reviewed: cb.checked }),
    });
    if (!resp.ok) throw new Error(await readError(resp));
    await loadComparisons();
  } catch (err) {
    cb.checked = !cb.checked;
    setMsg(el("detail-error"), err.message);
  } finally {
    cb.disabled = false;
  }
}

async function patchComment(itemId, inp) {
  const next = inp.value.trim();
  const prev = inp.dataset.saved || "";
  if (next === prev) return;
  setMsg(el("detail-error"), "");
  try {
    const resp = await fetch(`/api/items/${itemId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ comment: next }),
    });
    if (!resp.ok) throw new Error(await readError(resp));
    inp.value = next;
    inp.dataset.saved = next;
    inp.classList.add("saved");
    setTimeout(() => inp.classList.remove("saved"), 800);
  } catch (err) {
    inp.value = prev;
    setMsg(el("detail-error"), err.message);
  }
}

async function handleDelete(comp) {
  if (!window.confirm(`Удалить сверку #${comp.id} (${comp.supplier_name})?`)) return;
  try {
    const resp = await fetch(`/api/comparisons/${comp.id}`, { method: "DELETE" });
    if (!resp.ok) throw new Error(await readError(resp));
    if (activeId === comp.id) activeId = null;
    await loadComparisons();
    if (activeId === null && comparisons.length > 0) {
      await selectComparison(comparisons[0].id);
    } else if (comparisons.length === 0) {
      el("detail-section").hidden = true;
      el("detail-empty").hidden = false;
    }
  } catch (err) {
    setMsg(el("detail-error"), err.message);
  }
}

async function handleUpload(ev) {
  ev.preventDefault();
  setMsg(el("form-error"), "");
  setMsg(el("form-success"), "");

  const oldFile = el("old-file").files[0];
  const newFile = el("new-file").files[0];
  if (!oldFile || !newFile) {
    setMsg(el("form-error"), "Выберите оба CSV-файла.");
    return;
  }

  const fd = new FormData();
  fd.append("supplier_name", el("supplier-name").value.trim());
  fd.append("old_file", oldFile);
  fd.append("new_file", newFile);
  const threshold = el("alert-threshold").value.trim();
  if (threshold !== "") fd.append("alert_threshold_pct", threshold);
  fd.append("summary_note", el("summary-note").value.trim());

  const btn = el("submit-btn");
  btn.disabled = true;
  try {
    const resp = await fetch("/api/comparisons", { method: "POST", body: fd });
    if (!resp.ok) throw new Error(await readError(resp));
    const created = await resp.json();
    el("old-file").value = "";
    el("new-file").value = "";
    el("summary-note").value = "";
    setMsg(el("form-success"), `Сверка #${created.id} сохранена (${created.total_items} поз.).`);
    await loadComparisons();
    await selectComparison(created.id);
  } catch (err) {
    setMsg(el("form-error"), err.message);
  } finally {
    btn.disabled = false;
  }
}

async function init() {
  el("upload-form").addEventListener("submit", handleUpload);
  el("filter-status").addEventListener("change", loadItems);
  el("filter-changed").addEventListener("change", loadItems);
  el("filter-alerts").addEventListener("change", loadItems);
  el("filter-sort").addEventListener("change", loadItems);
  el("filter-order").addEventListener("change", loadItems);
  el("filter-search").addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(loadItems, 250);
  });
  el("export-btn").addEventListener("click", () => {
    if (activeId === null) return;
    window.location.href = `/api/comparisons/${activeId}/export?${buildFilterParams()}`;
  });

  try {
    const cfgResp = await fetch("/api/config");
    if (cfgResp.ok) {
      const cfg = await cfgResp.json();
      el("alert-threshold").value = String(cfg.default_alert_threshold_pct);
    }
    await loadComparisons();
    if (comparisons.length > 0) {
      await selectComparison(comparisons[0].id);
    }
  } catch (err) {
    setMsg(el("form-error"), err.message);
  }
}

init();
