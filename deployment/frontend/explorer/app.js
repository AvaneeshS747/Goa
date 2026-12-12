const APP_CONFIG = window.__GOA_CONFIG__ || {};
const API_BASE_URL = (APP_CONFIG.API_BASE_URL || "").replace(/\/+$/, "");
const PAGE_SIZE = 100;

const state = {
  apiKey: sessionStorage.getItem("goa_explorer_api_key") || "",
  collection: null,
  cursor: null,
  cursorHistory: [],
  nextCursor: null,
  page: 1,
  recordsLoading: false,
  selectionToken: 0,
  recordsToken: 0,
  search: "",
  filters: {},
};

const el = (id) => document.getElementById(id);

function init() {
  el("apiKeyInput").value = state.apiKey;

  el("connectBtn").addEventListener("click", () => {
    state.apiKey = el("apiKeyInput").value.trim();
    sessionStorage.setItem("goa_explorer_api_key", state.apiKey);
    loadDatabases();
  });

  el("apiKeyInput").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      el("connectBtn").click();
    }
  });

  el("prevPageBtn").addEventListener("click", goToPreviousPage);
  el("nextPageBtn").addEventListener("click", goToNextPage);
  el("applyFiltersBtn").addEventListener("click", applyFilters);
  el("clearFiltersBtn").addEventListener("click", clearFilters);
  el("searchInput").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      applyFilters();
    }
  });

  if (state.apiKey) {
    loadDatabases();
  }
}

async function apiFetch(path) {
  const headers = {};
  if (state.apiKey) {
    headers["X-API-Key"] = state.apiKey;
  }
  const url = path.startsWith("http://") || path.startsWith("https://") ? path : `${API_BASE_URL}${path}`;
  const response = await fetch(url, { headers });
  const text = await response.text();
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    data = { raw: text };
  }
  return { status: response.status, ok: response.ok, data };
}

async function safeFetch(path) {
  try {
    return await apiFetch(path);
  } catch (error) {
    return {
      status: 0,
      ok: false,
      data: { detail: `Unable to reach the API: ${error}` },
    };
  }
}

function showBanner(message) {
  const banner = el("authNotice");
  if (!message) {
    banner.classList.add("hidden");
    return;
  }
  banner.textContent = message;
  banner.classList.remove("hidden");
}

function resetFiltersUI() {
  state.search = "";
  state.filters = {};
  el("searchInput").value = "";
  el("searchInput").disabled = true;
  el("searchInput").placeholder = "Search records...";
  el("filtersContainer").innerHTML = "";
  el("filterHint").textContent = "";
}

function resetDetail() {
  state.selectionToken += 1;
  state.recordsToken += 1;
  state.collection = null;
  state.cursor = null;
  state.cursorHistory = [];
  state.nextCursor = null;
  state.page = 1;
  state.recordsLoading = false;
  el("collectionDetail").classList.add("hidden");
  el("collectionEmpty").classList.remove("hidden");
  document.querySelectorAll(".col-item").forEach((button) => button.classList.remove("active"));
  el("recordsHead").innerHTML = "";
  el("recordsBody").innerHTML = "";
  el("recordsMeta").textContent = "";
  el("prevPageBtn").disabled = true;
  el("nextPageBtn").disabled = true;
  resetFiltersUI();
}

async function loadDatabases() {
  showBanner("");
  resetDetail();

  if (!state.apiKey) {
    el("dbTree").innerHTML = '<p class="empty-hint">Enter your API key and click Connect to load databases.</p>';
    showBanner("Enter a valid X-API-Key to inspect database records.");
    return;
  }

  el("dbTree").innerHTML = '<p class="empty-hint">Loading databases...</p>';
  const response = await safeFetch("/api/databases");

  if (!response.ok) {
    const detail = response.data && response.data.detail ? response.data.detail : "Check X-API-Key";
    showBanner(`Authentication or server error (${response.status}): ${detail}`);
    el("dbTree").innerHTML = '<p class="empty-hint">No databases loaded.</p>';
    return;
  }

  renderDbTree(response.data.databases || []);
}

function renderDbTree(databases) {
  const container = el("dbTree");
  container.innerHTML = "";

  if (!databases.length) {
    container.innerHTML = '<p class="empty-hint">No databases found.</p>';
    return;
  }

  databases.forEach((database) => {
    const group = document.createElement("div");
    group.className = "db-group";

    const title = document.createElement("div");
    title.className = "db-title";

    const name = document.createElement("span");
    name.textContent = database.database;

    const count = document.createElement("span");
    count.textContent = `${database.collection_count} cols`;

    title.append(name, count);
    group.appendChild(title);

    database.collections.forEach((collection) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "col-item";
      button.dataset.db = database.database;
      button.dataset.col = collection.name;

      const label = document.createElement("span");
      label.textContent = collection.name + (collection.pii_protected ? " (PII)" : "");

      const docCount = document.createElement("span");
      docCount.className = "col-count";
      docCount.textContent = (collection.estimated_count || 0).toLocaleString();

      button.append(label, docCount);
      button.addEventListener("click", () => selectCollection(database.database, collection.name, button));
      group.appendChild(button);
    });

    container.appendChild(group);
  });
}

async function selectCollection(dbName, colName, button) {
  const token = ++state.selectionToken;
  state.recordsToken += 1;
  state.collection = { dbName, colName };
  state.cursor = null;
  state.cursorHistory = [];
  state.nextCursor = null;
  state.page = 1;
  state.recordsLoading = false;
  resetFiltersUI();
  el("filterHint").textContent = "Loading filters...";

  document.querySelectorAll(".col-item").forEach((item) => item.classList.remove("active"));
  button.classList.add("active");

  el("collectionEmpty").classList.add("hidden");
  el("collectionDetail").classList.remove("hidden");
  el("recordsHead").innerHTML = "";
  el("recordsBody").innerHTML = "";
  el("recordsMeta").textContent = "";
  el("piiNotice").classList.add("hidden");
  el("prevPageBtn").disabled = true;
  el("nextPageBtn").disabled = true;

  const filtersResponse = await safeFetch(
    `/api/databases/${encodeURIComponent(dbName)}/collections/${encodeURIComponent(colName)}/filters`
  );

  if (token !== state.selectionToken) {
    return;
  }

  if (filtersResponse.ok) {
    renderFilters(filtersResponse.data);
  } else {
    el("filterHint").textContent = "Filters unavailable for this collection.";
    el("searchInput").disabled = true;
  }

  await loadRecords();
}

function renderFilters(metadata) {
  const container = el("filtersContainer");
  const searchInput = el("searchInput");
  const hint = el("filterHint");
  const search = metadata.search || {};
  const filters = metadata.filters || [];

  container.innerHTML = "";
  searchInput.disabled = !search.enabled;
  searchInput.placeholder = search.placeholder || "Search records...";

  filters.forEach((definition) => {
    container.appendChild(buildFilterControl(definition));
  });

  if (!filters.length) {
    hint.textContent = search.enabled
      ? "Search available; no categorical filters for this collection."
      : "No search or filters available for this collection.";
    return;
  }

  const searchMode = search.enabled
    ? (search.mode === "text" ? "full-text search" : "field search")
    : "search unavailable";
  hint.textContent = `${filters.length} filters · ${searchMode}`;
}

function buildFilterControl(definition) {
  const label = document.createElement("label");
  label.className = "filter-field";
  label.title = definition.field;

  const text = document.createElement("span");
  text.textContent = definition.label;
  label.appendChild(text);

  let control;
  if (definition.type === "select") {
    control = document.createElement("select");
    const allOption = document.createElement("option");
    allOption.value = "";
    allOption.textContent = "All";
    control.appendChild(allOption);
    (definition.options || []).forEach((option) => {
      const optionEl = document.createElement("option");
      optionEl.value = option.value;
      optionEl.textContent = option.label;
      control.appendChild(optionEl);
    });
  } else {
    control = document.createElement("input");
    control.type = definition.type === "number" ? "number" : "text";
    if (definition.type === "number") {
      control.step = "any";
    }
    control.placeholder = definition.placeholder || (definition.type === "number" ? "Exact value" : "Contains...");
  }
  control.dataset.filterField = definition.field;
  label.appendChild(control);
  return label;
}

function getSelectedFilters() {
  const filters = {};
  document.querySelectorAll("#filtersContainer [data-filter-field]").forEach((control) => {
    const value = (control.value || "").trim();
    if (value !== "") {
      filters[control.dataset.filterField] = value;
    }
  });
  return filters;
}

function reloadFromFirstPage() {
  state.cursor = null;
  state.cursorHistory = [];
  state.nextCursor = null;
  state.page = 1;
  loadRecords();
}

function applyFilters() {
  state.search = el("searchInput").value.trim();
  state.filters = getSelectedFilters();
  reloadFromFirstPage();
}

function clearFilters() {
  el("searchInput").value = "";
  document.querySelectorAll("#filtersContainer [data-filter-field]").forEach((control) => {
    control.value = "";
  });
  state.search = "";
  state.filters = {};
  reloadFromFirstPage();
}

function updatePager() {
  el("prevPageBtn").disabled = state.recordsLoading || state.cursorHistory.length === 0;
  el("nextPageBtn").disabled = state.recordsLoading || !state.nextCursor;
}

function goToPreviousPage() {
  if (state.recordsLoading || !state.cursorHistory.length) {
    return;
  }
  state.cursor = state.cursorHistory.pop();
  state.page = Math.max(1, state.page - 1);
  loadRecords();
}

function goToNextPage() {
  if (state.recordsLoading || !state.nextCursor) {
    return;
  }
  state.cursorHistory.push(state.cursor);
  state.cursor = state.nextCursor;
  state.page += 1;
  loadRecords();
}

async function loadRecords() {
  if (!state.collection) {
    return;
  }

  const token = ++state.recordsToken;
  const { dbName, colName } = state.collection;
  const hasActiveFilters = Boolean(state.search) || Object.keys(state.filters).length > 0;
  state.recordsLoading = true;
  state.nextCursor = null;
  updatePager();
  el("recordsHead").innerHTML = "";
  showTableMessage("recordsBody", 1, "Loading records...");
  el("recordsMeta").textContent = hasActiveFilters ? "Loading filtered records..." : "Loading records...";

  const params = new URLSearchParams();
  params.set("limit", String(PAGE_SIZE));
  if (state.cursor) {
    params.set("cursor", state.cursor);
  }
  if (state.search) {
    params.set("q", state.search);
  }
  Object.entries(state.filters).forEach(([field, value]) => {
    params.set(`f_${field}`, value);
  });

  const path = `/api/databases/${encodeURIComponent(dbName)}/collections/${encodeURIComponent(colName)}/records?${params.toString()}`;
  const response = await safeFetch(path);

  if (token !== state.recordsToken) {
    return;
  }

  state.recordsLoading = false;

  if (!response.ok) {
    el("recordsHead").innerHTML = "";
    showTableMessage("recordsBody", 1, `Could not load records (${response.status}).`);
    el("recordsMeta").textContent = response.data && response.data.detail ? response.data.detail : "Request failed.";
    updatePager();
    return;
  }

  const payload = response.data;
  state.nextCursor = payload.next_cursor || null;
  el("piiNotice").classList.toggle("hidden", !payload.pii_redacted);
  renderRecordsTable(payload.data || []);

  const total = Number(payload.total_count || 0).toLocaleString();
  const perPage = payload.limit || PAGE_SIZE;
  const sortLabel = payload.sort && payload.sort.label ? ` · sorted by ${payload.sort.label}` : "";
  el("recordsMeta").textContent = `Page ${state.page} · ${perPage} per page · ${total} ${hasActiveFilters ? "matching" : "total"} records${sortLabel}`;
  updatePager();
}

function showTableMessage(bodyId, columnCount, message) {
  const body = el(bodyId);
  body.innerHTML = "";
  const row = document.createElement("tr");
  const cell = document.createElement("td");
  cell.colSpan = columnCount;
  cell.className = "empty-cell";
  cell.textContent = message;
  row.appendChild(cell);
  body.appendChild(row);
}

function formatValue(value) {
  if (value === null || value === undefined) {
    return "—";
  }
  if (typeof value === "object") {
    return JSON.stringify(value);
  }
  return String(value);
}

function flattenRecord(record, prefix = "", output = {}) {
  Object.entries(record || {}).forEach(([key, value]) => {
    const path = prefix ? `${prefix}.${key}` : key;
    if (value !== null && typeof value === "object" && !Array.isArray(value)) {
      flattenRecord(value, path, output);
    } else {
      output[path] = value;
    }
  });
  return output;
}

function renderRecordsTable(documents) {
  const head = el("recordsHead");
  const body = el("recordsBody");
  head.innerHTML = "";
  body.innerHTML = "";

  if (!documents.length) {
    const headerRow = document.createElement("tr");
    const headerCell = document.createElement("th");
    headerCell.textContent = "Records";
    headerRow.appendChild(headerCell);
    head.appendChild(headerRow);
    showTableMessage("recordsBody", 1, "No records returned for this page.");
    return;
  }

  const records = documents.map((record) => flattenRecord(record));
  const columns = [];
  const seen = new Set();
  records.forEach((record) => {
    Object.keys(record).forEach((key) => {
      if (!seen.has(key)) {
        seen.add(key);
        columns.push(key);
      }
    });
  });

  if (!columns.length) {
    const headerRow = document.createElement("tr");
    const headerCell = document.createElement("th");
    headerCell.textContent = "Records";
    headerRow.appendChild(headerCell);
    head.appendChild(headerRow);
    showTableMessage("recordsBody", 1, "Records have no fields.");
    return;
  }

  const headerRow = document.createElement("tr");
  columns.forEach((column) => {
    const headerCell = document.createElement("th");
    headerCell.textContent = column;
    headerRow.appendChild(headerCell);
  });
  head.appendChild(headerRow);

  records.forEach((record) => {
    const row = document.createElement("tr");
    columns.forEach((column) => {
      const value = record[column];
      const cell = document.createElement("td");
      cell.textContent = formatValue(value);
      if (value !== null && typeof value === "object") {
        cell.classList.add("cell-json");
      }
      row.appendChild(cell);
    });
    body.appendChild(row);
  });
}

init();
