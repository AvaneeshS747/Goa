const DATA_URL = "/home/assets/data.json";
const SVG_NS = "http://www.w3.org/2000/svg";

const state = {
  data: null,
  selectedAc: null,
  acTab: "history",
  viewerParty: "BJP",
  whatIfDeltas: {},
  swing: 0,
  alliance: "none",
  hiddenVoteParties: new Set(),
};

const $ = (id) => document.getElementById(id);
const fmtInt = (value) => Number(value || 0).toLocaleString("en-US");
const fmtCompact = (value) =>
  new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(Number(value || 0));
const fmtPct = (value, digits = 1) =>
  value === null || value === undefined ? "—" : `${Number(value).toFixed(digits)}%`;
const fmtNumber = (value, digits = 1) =>
  value === null || value === undefined ? "—" : Number(value).toFixed(digits);
const esc = (value) =>
  String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");

let tooltipEl = null;
let reduceMotion = false;

function svgEl(tag, attrs = {}) {
  const element = document.createElementNS(SVG_NS, tag);
  Object.entries(attrs).forEach(([key, value]) => {
    if (value !== null && value !== undefined) element.setAttribute(key, String(value));
  });
  return element;
}

function svgText(parent, x, y, text, className, anchor = "start") {
  const node = svgEl("text", { x, y, class: className, "text-anchor": anchor });
  node.textContent = text;
  parent.appendChild(node);
  return node;
}

function partyInfo(party) {
  const meta = state.data?.party_meta?.[party] || {};
  return {
    party,
    label: meta.label || party || "OTH",
    full: meta.full || party || "Other",
    color: meta.color || "#b8afa1",
  };
}

function partyColor(party) {
  return partyInfo(party).color;
}

function partyLabel(party) {
  return partyInfo(party).label;
}

function hexToRgb(hex) {
  const clean = hex.replace("#", "");
  const value = clean.length === 3
    ? clean.split("").map((char) => char + char).join("")
    : clean;
  return {
    r: parseInt(value.slice(0, 2), 16),
    g: parseInt(value.slice(2, 4), 16),
    b: parseInt(value.slice(4, 6), 16),
  };
}

function rgba(hex, alpha) {
  const { r, g, b } = hexToRgb(hex);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

function mixColor(from, to, t) {
  const a = hexToRgb(from);
  const b = hexToRgb(to);
  const clamp = Math.max(0, Math.min(1, t));
  const channel = (x, y) => Math.round(x + (y - x) * clamp).toString(16).padStart(2, "0");
  return `#${channel(a.r, b.r)}${channel(a.g, b.g)}${channel(a.b, b.b)}`;
}

function tooltipHtml(html) {
  return `<span>${html}</span>`;
}

function showTooltip(target, event) {
  if (!tooltipEl) return;
  tooltipEl.innerHTML = target.getAttribute("data-tip") || "";
  tooltipEl.classList.add("is-visible");
  moveTooltip(event);
}

function moveTooltip(event) {
  if (!tooltipEl) return;
  const x = event?.clientX ?? 0;
  const y = event?.clientY ?? 0;
  const pad = 16;
  const rect = tooltipEl.getBoundingClientRect();
  const left = Math.min(window.innerWidth - rect.width - pad, Math.max(pad, x + 14));
  const top = Math.min(window.innerHeight - rect.height - pad, Math.max(pad, y + 14));
  tooltipEl.style.left = `${left}px`;
  tooltipEl.style.top = `${top}px`;
}

function showInfoPopover(btn) {
  if (!tooltipEl) return;
  const text = btn.getAttribute("data-info") || "";
  document.querySelectorAll(".info-btn[aria-expanded='true']").forEach((other) => {
    if (other !== btn) other.setAttribute("aria-expanded", "false");
  });
  tooltipEl.innerHTML = tooltipHtml(esc(text));
  tooltipEl.classList.add("is-visible", "is-info");
  const rect = btn.getBoundingClientRect();
  const tipRect = tooltipEl.getBoundingClientRect();
  const pad = 12;
  const left = Math.min(window.innerWidth - tipRect.width - pad, Math.max(pad, rect.right - tipRect.width));
  const top = rect.bottom + 8 + tipRect.height > window.innerHeight - pad
    ? Math.max(pad, rect.top - tipRect.height - 8)
    : rect.bottom + 8;
  tooltipEl.style.left = `${left}px`;
  tooltipEl.style.top = `${top}px`;
}

function hideTooltip() {
  tooltipEl?.classList.remove("is-visible", "is-info");
  document.querySelectorAll(".info-btn[aria-expanded='true']").forEach((btn) => {
    btn.setAttribute("aria-expanded", "false");
  });
}

function activateInfoButtons(root = document) {
  root.querySelectorAll(".info-btn[data-info]").forEach((btn) => {
    if (btn.dataset.infoReady === "1") return;
    btn.dataset.infoReady = "1";
    btn.setAttribute("aria-expanded", "false");
    btn.addEventListener("pointerenter", (event) => {
      if (event.pointerType === "mouse") showInfoPopover(btn);
    });
    btn.addEventListener("pointerleave", (event) => {
      if (event.pointerType === "mouse" && btn.getAttribute("aria-expanded") !== "true") {
        hideTooltip();
      }
    });
    btn.addEventListener("focus", () => showInfoPopover(btn));
    btn.addEventListener("blur", () => {
      if (btn.getAttribute("aria-expanded") !== "true") hideTooltip();
    });
    btn.addEventListener("click", (event) => {
      event.stopPropagation();
      const isOpen = btn.getAttribute("aria-expanded") === "true";
      if (isOpen) {
        hideTooltip();
      } else {
        showInfoPopover(btn);
        btn.setAttribute("aria-expanded", "true");
      }
    });
  });
}

function activateTooltips(root = document) {
  root.querySelectorAll("[data-tip]").forEach((node) => {
    if (node.dataset.tooltipReady === "1") return;
    node.dataset.tooltipReady = "1";
    const show = (event) => showTooltip(node, event);
    node.addEventListener("pointerenter", show);
    node.addEventListener("pointermove", (event) => {
      if (tooltipEl?.classList.contains("is-visible")) moveTooltip(event);
    });
    node.addEventListener("pointerleave", hideTooltip);
    node.addEventListener("focus", show);
    node.addEventListener("blur", hideTooltip);
    if (node.matches("rect, circle, path, g, div, button, span, td")) {
      node.setAttribute("tabindex", node.getAttribute("tabindex") || "0");
    }
  });
}

function animateCount(element, target, formatter = fmtInt) {
  if (!element) return;
  if (reduceMotion) {
    element.textContent = formatter(target);
    return;
  }
  const start = performance.now();
  const duration = 1100;
  const tick = (now) => {
    const progress = Math.min(1, (now - start) / duration);
    const eased = 1 - Math.pow(1 - progress, 3);
    element.textContent = formatter(Math.round(target * eased));
    if (progress < 1) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

function observeReveals() {
  const nodes = document.querySelectorAll(".reveal");
  if (!("IntersectionObserver" in window)) {
    nodes.forEach((node) => node.classList.add("is-visible"));
    return;
  }
  const observer = new IntersectionObserver(
    (entries, current) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        entry.target.classList.add("is-visible");
        current.unobserve(entry.target);
      });
    },
    { threshold: 0.08, rootMargin: "0px 0px -40px 0px" }
  );
  nodes.forEach((node) => observer.observe(node));
}

function setupSectionObserver() {
  const links = Array.from(document.querySelectorAll("#siteNav a"));
  const sections = links
    .map((link) => document.querySelector(link.getAttribute("href")))
    .filter(Boolean);
  if (!("IntersectionObserver" in window) || !sections.length) return;
  const observer = new IntersectionObserver(
    (entries) => {
      const visible = entries
        .filter((entry) => entry.isIntersecting)
        .sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
      if (!visible) return;
      links.forEach((link) => {
        link.classList.toggle("active", link.getAttribute("href") === `#${visible.target.id}`);
      });
    },
    { threshold: [0.15, 0.35, 0.6], rootMargin: "-20% 0px -60% 0px" }
  );
  sections.forEach((section) => observer.observe(section));
}

function renderAll() {
  reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  renderHero();
  renderElectorate();
  renderHistory();
  renderConstituencies();
  renderForecast();
  renderMethod();
  setupSectionObserver();
  observeReveals();
}

function renderHero() {
  const { headline, meta, constituencies } = state.data;
  animateCount($("heroElectors"), headline.total_electors);
  $("heroUpdated").textContent = `Updated ${meta.last_updated_label} · aggregate data only.`;

  const mosaic = $("heroMosaic");
  mosaic.replaceChildren();
  [...constituencies]
    .sort((a, b) => a.ac_no - b.ac_no)
    .forEach((ac) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "mosaic-tile";
      button.dataset.ac = String(ac.ac_no);
      button.style.setProperty("--party", partyColor(ac.winner_party_2022));
      button.textContent = String(ac.ac_no).padStart(2, "0");
      button.setAttribute(
        "aria-label",
        `AC ${ac.ac_no}, ${ac.ac_name}, 2022 winner ${partyLabel(ac.winner_party_2022)}`
      );
      button.setAttribute(
        "data-tip",
        tooltipHtml(
          `<b>${esc(ac.ac_name)}</b><br><span class="tooltip-muted">AC ${ac.ac_no} · ${esc(ac.district || "Goa")}</span><br><span class="tooltip-party"><i style="--dot:${partyColor(ac.winner_party_2022)}"></i>${esc(partyLabel(ac.winner_party_2022))} won 2022</span>`
        )
      );
      mosaic.appendChild(button);
    });

  const seatCounts = new Map();
  constituencies.forEach((ac) => {
    const party = ac.winner_party_2022;
    seatCounts.set(party, (seatCounts.get(party) || 0) + 1);
  });
  const legend = $("mosaicLegend");
  legend.innerHTML = [...seatCounts.entries()]
    .sort((a, b) => b[1] - a[1])
    .map(
      ([party, count]) =>
        `<span><i style="--dot:${partyColor(party)}"></i>${esc(partyLabel(party))} ${count}</span>`
    )
    .join("");

  const kpis = [
    [fmtInt(headline.total_electors), "Registered electors", "2026 final roll"],
    [fmtInt(headline.polling_parts), "Polling parts", "across 40 constituencies"],
    [String(headline.assembly_constituencies), "Assembly seats", "2 parliamentary seats"],
    [fmtPct(headline.turnout_2022_pct), "Turnout · 2022", "state-wide average"],
    [String(headline.seats_2022.BJP || 0), "BJP seats · 2022", `INC ${headline.seats_2022.INC || 0} · others ${40 - (headline.seats_2022.BJP || 0) - (headline.seats_2022.INC || 0)}`],
    [fmtPct(headline.closest_2022.margin_pct, 2), "Closest margin · 2022", `${headline.closest_2022.ac_name} · ${fmtInt(headline.closest_2022.margin_votes)} votes`],
    [fmtNumber(headline.electors_per_booth, 0), "Electors per part", "average, 2026 roll"],
    [fmtInt(headline.households), "Household groups", "aggregate count"],
  ];
  $("kpiStrip").innerHTML = kpis
    .map(
      ([value, label, sub]) => `
      <div class="kpi">
        <span class="kpi-value">${esc(value)}</span>
        <span class="kpi-label">${esc(label)}<br><span style="font-weight:500;letter-spacing:0;text-transform:none">${esc(sub)}</span></span>
      </div>`
    )
    .join("");
}

function renderElectorate() {
  const { electorate, meta } = state.data;
  const total = Object.values(electorate.gender).reduce((sum, value) => sum + value, 0);
  const female = electorate.gender.Female || 0;
  const male = electorate.gender.Male || 0;
  $("femaleSharePill").textContent = `Female ${fmtPct((female / total) * 100)}`;

  renderGenderDonut(electorate.gender, total);
  renderDistrictBars(electorate.districts);
  renderAgePyramid(electorate.age_pyramid);
  renderYouthGrid(electorate.youth_by_ac, electorate.youth_range);
  $("youthPill").textContent = `${fmtPct(electorate.state_youth_share_pct)} aged 18–25`;

  const youngest = [...electorate.youth_by_ac].sort((a, b) => b.youth_share_pct - a.youth_share_pct)[0];
  const oldest = [...electorate.youth_by_ac].sort((a, b) => a.youth_share_pct - b.youth_share_pct)[0];
  const largest = [...state.data.constituencies].sort((a, b) => b.electors - a.electors)[0];
  $("electorateInsight").innerHTML = `
    <p class="insight-kicker">A closer look</p>
    <h3>${esc(youngest.ac_name)} has the youngest electorate.</h3>
    <p class="insight-body">${fmtPct(youngest.youth_share_pct)} of its electors are aged 18–25, compared with ${fmtPct(oldest.youth_share_pct)} in ${esc(oldest.ac_name)}. ${esc(largest.ac_name)} is the largest seat (${fmtInt(largest.electors)} electors), and women outnumber men by ${fmtInt(female - male)} statewide.</p>
    <a class="text-link" href="#constituencies">Explore constituencies <span aria-hidden="true">→</span></a>
  `;
  $("heroUpdated").setAttribute("title", meta.generated_at);
}

function renderGenderDonut(gender, total) {
  const order = [
    ["Female", "#b74b35"],
    ["Male", "#2f7f8f"],
    ["Unknown", "#cabda8"],
    ["Third gender", "#c39a4b"],
  ];
  const radius = 84;
  const stroke = 26;
  const circumference = 2 * Math.PI * radius;
  const svg = svgEl("svg", { viewBox: "0 0 240 240", role: "img", "aria-label": "Gender split of the 2026 electoral roll" });
  const background = svgEl("circle", {
    cx: 120,
    cy: 120,
    r: radius,
    fill: "none",
    stroke: "rgba(201,188,169,.28)",
    "stroke-width": stroke,
  });
  svg.appendChild(background);

  let offset = 0;
  order.forEach(([label, color]) => {
    const value = Number(gender[label] || 0);
    if (!value) return;
    const length = (value / total) * circumference;
    const gap = Math.min(2.5, length * 0.08);
    const circle = svgEl("circle", {
      cx: 120,
      cy: 120,
      r: radius,
      fill: "none",
      stroke: color,
      "stroke-width": stroke,
      "stroke-dasharray": `${Math.max(0.1, length - gap)} ${circumference}`,
      "stroke-dashoffset": -offset,
      transform: "rotate(-90 120 120)",
      "stroke-linecap": "butt",
    });
    circle.setAttribute(
      "data-tip",
      tooltipHtml(
        `<b>${esc(label)}</b><br>${fmtInt(value)} electors · ${fmtPct((value / total) * 100)}`
      )
    );
    svg.appendChild(circle);
    offset += length;
  });

  const centerValue = svgText(svg, 120, 116, fmtCompact(total), "donut-center-value", "middle");
  centerValue.setAttribute("dominant-baseline", "middle");
  const centerLabel = svgText(svg, 120, 134, "electors", "donut-center-label", "middle");
  centerLabel.setAttribute("dominant-baseline", "middle");

  const wrap = $("genderDonut");
  wrap.replaceChildren(svg);
  activateTooltips(wrap);

  $("genderLegend").innerHTML = order
    .filter(([label]) => Number(gender[label] || 0) > 0)
    .map(
      ([label, color]) => `
        <div class="legend-row">
          <span class="legend-name"><i style="--dot:${color}"></i>${esc(label)}</span>
          <span class="legend-value">${fmtInt(gender[label])} <small>${fmtPct((gender[label] / total) * 100)}</small></span>
        </div>`
    )
    .join("");
}

function renderDistrictBars(districts) {
  const max = Math.max(...districts.map((item) => item.total), 1);
  $("districtBars").innerHTML = districts
    .map(
      (item) => `
        <div class="district-row">
          <span class="district-name">${esc(item.name)}</span>
          <span class="district-track"><span class="district-fill" style="width:${(item.total / max) * 100}%"></span></span>
          <span class="district-count">${fmtCompact(item.total)}</span>
        </div>`
    )
    .join("");
}

function renderAgePyramid(rows) {
  const visible = rows.filter((row) => row.band !== "Unknown");
  const max = Math.max(...visible.flatMap((row) => [row.male, row.female]), 1);
  $("agePyramid").innerHTML = visible
    .map(
      (row) => `
        <div class="pyramid-row">
          <div class="pyramid-side male">
            <span class="pyramid-bar" style="width:${(row.male / max) * 100}%" data-tip="${esc(
              `<b>${esc(row.band)} · Male</b><br>${fmtInt(row.male)} electors`
            )}"></span>
          </div>
          <span class="pyramid-label">${esc(row.band)}</span>
          <div class="pyramid-side female">
            <span class="pyramid-bar" style="width:${(row.female / max) * 100}%" data-tip="${esc(
              `<b>${esc(row.band)} · Female</b><br>${fmtInt(row.female)} electors`
            )}"></span>
          </div>
        </div>`
    )
    .join("");
  activateTooltips($("agePyramid"));
}

function renderYouthGrid(acRows, range) {
  const min = range.min ?? 0;
  const max = range.max ?? 1;
  const sorted = [...acRows].sort((a, b) => b.youth_share_pct - a.youth_share_pct);
  const grid = $("youthGrid");
  grid.innerHTML = sorted
    .map((ac) => {
      const t = (ac.youth_share_pct - min) / Math.max(0.01, max - min);
      const color = mixColor("#ece2cf", "#a63f2d", t);
      const ink = t > 0.54 ? "#fff8ed" : "#4f4739";
      return `<button type="button" class="youth-tile" data-ac="${ac.ac_no}" style="--tile:${color};--tile-ink:${ink}" aria-label="AC ${ac.ac_no}, ${esc(ac.ac_name)}, youth share ${fmtPct(ac.youth_share_pct)}" data-tip="${esc(
        `<b>${esc(ac.ac_name)}</b><br><span class="tooltip-muted">AC ${ac.ac_no}</span><br>18–25 share: <b>${fmtPct(ac.youth_share_pct)}</b><br>${fmtInt(ac.electors)} electors`
      )}">${String(ac.ac_no).padStart(2, "0")}</button>`;
    })
    .join("");
  activateTooltips(grid);
}

function renderHistory() {
  renderSeatChart();
  renderVoteShareChart();
  renderTurnoutHeatmap();
  renderClosestContests();
}

function renderSeatChart() {
  const data = state.data.assembly.years;
  const W = 760;
  const H = 360;
  const m = { top: 24, right: 14, bottom: 54, left: 44 };
  const plotW = W - m.left - m.right;
  const plotH = H - m.top - m.bottom;
  const maxY = 40;
  const y = (value) => m.top + plotH - (value / maxY) * plotH;
  const barW = Math.min(82, (plotW / data.length) * 0.48);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Assembly seats by party and election year" });

  [0, 10, 20, 30, 40].forEach((tick) => {
    svg.appendChild(svgEl("line", { x1: m.left, x2: W - m.right, y1: y(tick), y2: y(tick), class: "svg-grid" }));
    svgText(svg, m.left - 10, y(tick) + 3, String(tick), "svg-axis", "end");
  });
  svg.appendChild(svgEl("line", { x1: m.left, x2: W - m.right, y1: y(0), y2: y(0), class: "svg-axis-line" }));
  svg.appendChild(svgEl("line", { x1: m.left, x2: W - m.right, y1: y(21), y2: y(21), class: "svg-threshold" }));
  svgText(svg, W - m.right, y(21) - 6, "majority 21", "svg-threshold-label", "end");

  data.forEach((yearData, index) => {
    const cx = m.left + (index + 0.5) * (plotW / data.length);
    const x = cx - barW / 2;
    const merged = {};
    state.data.chart_parties.forEach((party) => {
      merged[party] = yearData.seats[party] || 0;
    });
    Object.entries(yearData.seats).forEach(([party, value]) => {
      if (!state.data.chart_parties.includes(party)) merged.OTH += value;
    });

    let cumulative = 0;
    state.data.chart_parties.forEach((party) => {
      const value = merged[party] || 0;
      if (!value) return;
      const y0 = y(cumulative);
      const y1 = y(cumulative + value);
      const height = Math.max(1.5, y0 - y1 - 1);
      const rect = svgEl("rect", {
        x,
        y: y1 + 0.5,
        width: barW,
        height,
        rx: 2,
        fill: partyColor(party),
        class: "svg-bar",
      });
      const isPreDelim = yearData.year === 2002 || yearData.year === 2007;
      rect.setAttribute(
        "data-tip",
        tooltipHtml(
          `<b>${yearData.year}${isPreDelim ? "*" : ""}</b><br><span class="tooltip-party"><i style="--dot:${partyColor(party)}"></i>${esc(partyLabel(party))}</span>${fmtInt(value)} seat${value === 1 ? "" : "s"}`
        )
      );
      svg.appendChild(rect);
      if (height > 16 && value >= 2) {
        const label = svgText(svg, x + barW / 2, y1 + height / 2 + 3.5, String(value), "svg-axis-strong", "middle");
        label.setAttribute("fill", "#fff9ef");
        label.setAttribute("font-size", "10");
      }
      cumulative += value;
    });

    svgText(svg, x + barW / 2, y(0) + 20, String(yearData.year), "svg-axis-strong", "middle");
    svgText(svg, x + barW / 2, y(0) + 34, yearData.year === 2002 || yearData.year === 2007 ? "pre-delimitation" : "general", "svg-axis", "middle");
  });

  const wrap = $("seatChart");
  wrap.replaceChildren(svg);
  activateTooltips(wrap);
  renderPartyLegend($("seatLegend"), state.data.chart_parties);
}

function renderPartyLegend(container, parties) {
  container.innerHTML = parties
    .map(
      (party) =>
        `<span data-party="${party}"><i style="--dot:${partyColor(party)}"></i>${esc(partyLabel(party))}</span>`
    )
    .join("");
}

function renderVoteShareChart() {
  const rows = state.data.assembly.years;
  const parties = state.data.chart_parties;
  const W = 700;
  const H = 340;
  const m = { top: 22, right: 14, bottom: 46, left: 42 };
  const plotW = W - m.left - m.right;
  const plotH = H - m.top - m.bottom;
  const maxY = 40;
  const x = (index) => m.left + (index / Math.max(1, rows.length - 1)) * plotW;
  const y = (value) => m.top + plotH - (value / maxY) * plotH;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Party vote shares across assembly elections" });

  [0, 10, 20, 30, 40].forEach((tick) => {
    svg.appendChild(svgEl("line", { x1: m.left, x2: W - m.right, y1: y(tick), y2: y(tick), class: "svg-grid" }));
    svgText(svg, m.left - 9, y(tick) + 3, `${tick}%`, "svg-axis", "end");
  });
  svg.appendChild(svgEl("line", { x1: m.left, x2: W - m.right, y1: y(0), y2: y(0), class: "svg-axis-line" }));

  rows.forEach((row, index) => {
    svgText(svg, x(index), y(0) + 22, String(row.year), "svg-axis-strong", "middle");
  });

  parties.forEach((party) => {
    const group = svgEl("g", { "data-series": party });
    const points = rows.map((row, index) => ({
      x: x(index),
      y: y(row.vote_shares[party] || 0),
      value: row.vote_shares[party] || 0,
      year: row.year,
    }));
    const path = points.map((point, index) => `${index === 0 ? "M" : "L"}${point.x.toFixed(2)},${point.y.toFixed(2)}`).join(" ");
    group.appendChild(
      svgEl("path", {
        d: path,
        fill: "none",
        stroke: partyColor(party),
        "stroke-width": 2.1,
        "stroke-linecap": "round",
        "stroke-linejoin": "round",
        opacity: party === "OTH" ? 0.55 : 0.92,
      })
    );
    points.forEach((point) => {
      const circle = svgEl("circle", {
        cx: point.x,
        cy: point.y,
        r: 3.4,
        fill: partyColor(party),
        stroke: "#fffcf6",
        "stroke-width": 1.5,
        class: "svg-point",
      });
      circle.setAttribute(
        "data-tip",
        tooltipHtml(
          `<b>${point.year}</b><br><span class="tooltip-party"><i style="--dot:${partyColor(party)}"></i>${esc(partyLabel(party))}</span>${fmtPct(point.value, 2)} vote share`
        )
      );
      group.appendChild(circle);
    });
    svg.appendChild(group);
  });

  const wrap = $("voteShareChart");
  wrap.replaceChildren(svg);
  activateTooltips(wrap);

  const legend = $("voteShareLegend");
  renderPartyLegend(legend, parties);
  legend.querySelectorAll("[data-party]").forEach((item) => {
    if (state.hiddenVoteParties.has(item.dataset.party)) item.classList.add("is-muted");
    item.addEventListener("click", () => {
      const party = item.dataset.party;
      if (state.hiddenVoteParties.has(party)) {
        state.hiddenVoteParties.delete(party);
        item.classList.remove("is-muted");
      } else {
        state.hiddenVoteParties.add(party);
        item.classList.add("is-muted");
      }
      const group = wrap.querySelector(`[data-series="${party}"]`);
      if (group) group.style.display = state.hiddenVoteParties.has(party) ? "none" : "";
    });
    const group = wrap.querySelector(`[data-series="${item.dataset.party}"]`);
    if (group && state.hiddenVoteParties.has(item.dataset.party)) group.style.display = "none";
  });
}

function renderTurnoutHeatmap() {
  const { turnout_years: years, turnout_by_ac: rows } = state.data.assembly;
  const values = rows.flatMap((row) => row.values).filter((value) => value !== null && value !== undefined);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const template = `64px repeat(${rows.length}, minmax(18px, 1fr))`;
  const cells = [];

  cells.push(`<div class="heatmap-corner"></div>`);
  rows.forEach((row) => {
    cells.push(`<div class="heatmap-ac-label">${row.ac_no}</div>`);
  });

  years.forEach((year, yearIndex) => {
    cells.push(`<div class="heatmap-year">${year}</div>`);
    rows.forEach((row) => {
      const value = row.values[yearIndex];
      if (value === null || value === undefined) {
        const reason = year < 2008 ? "created in 2008 delimitation" : "no result";
        cells.push(`<div class="heatmap-cell" style="--cell:rgba(201,188,169,.22)" data-tip="${esc(
          `<b>${esc(row.ac_name)}</b><br>${year}: ${reason}`
        )}"></div>`);
        return;
      }
      const t = (value - min) / Math.max(0.01, max - min);
      const color = mixColor("#e9e1d3", "#b74b35", t);
      cells.push(
        `<div class="heatmap-cell" style="--cell:${color}" data-tip="${esc(
          `<b>${esc(row.ac_name)}</b><br><span class="tooltip-muted">AC ${row.ac_no} · ${year}</span><br>Turnout: <b>${fmtPct(value, 2)}</b>`
        )}"></div>`
      );
    });
  });

  const wrap = $("turnoutHeatmap");
  wrap.innerHTML = `<div class="heatmap-grid" style="grid-template-columns:${template}">${cells.join("")}</div>`;
  activateTooltips(wrap);
}

function renderClosestContests() {
  const rows = state.data.assembly.closest_contests;
  const maxMargin = Math.max(...rows.map((row) => Number(row.margin_pct || 0)), 0.1);
  $("closestList").innerHTML = rows
    .map((row, index) => {
      const color = partyColor(row.winner_party);
      return `
        <div class="closest-row" role="button" tabindex="0" data-ac="${row.ac_no}" aria-label="Open ${esc(row.ac_name)} constituency profile">
          <span class="closest-rank">${String(index + 1).padStart(2, "0")}</span>
          <div class="closest-main">
            <div class="closest-ac"><i style="--dot:${color}"></i>${esc(row.ac_name)}</div>
            <div class="closest-party">${esc(partyLabel(row.winner_party))} won · ${esc(row.runner_up_party || "—")} second · ${fmtPct(row.turnout_pct)} turnout</div>
            <div class="margin-track"><div class="margin-fill" style="width:${(Number(row.margin_pct || 0) / maxMargin) * 100}%"></div></div>
          </div>
          <div class="closest-margin">
            <strong>${fmtPct(row.margin_pct, 2)}</strong>
            <span>${fmtInt(row.margin_votes)} votes</span>
          </div>
        </div>`;
    })
    .join("");
}

function renderConstituencies() {
  const picker = $("acResults");
  const input = $("acSearchInput");
  const renderPicker = (query = "") => {
    const q = query.trim().toLowerCase();
    const filtered = state.data.constituencies
      .filter((ac) => !q || String(ac.ac_no).includes(q) || ac.ac_name.toLowerCase().includes(q))
      .sort((a, b) => a.ac_no - b.ac_no);
    picker.innerHTML = filtered.length
      ? filtered
          .map(
            (ac) => `
              <button type="button" class="ac-chip ${state.selectedAc === ac.ac_no ? "is-active" : ""}" data-ac="${ac.ac_no}" aria-pressed="${state.selectedAc === ac.ac_no}">
                <span class="ac-chip-number">${String(ac.ac_no).padStart(2, "0")}</span>
                <span class="ac-chip-name">${esc(ac.ac_name)}</span>
                <span class="ac-chip-party" style="--dot:${partyColor(ac.winner_party_2022)}"></span>
              </button>`
          )
          .join("")
      : `<p class="chart-note">No constituencies match “${esc(query)}”.</p>`;
  };
  input.addEventListener("input", () => renderPicker(input.value));
  renderPicker();
  const initial = state.data.constituencies.find((ac) => ac.ac_no === 1) || state.data.constituencies[0];
  if (initial) {
    state.selectedAc = initial.ac_no;
    renderPicker();
    renderAcProfile(initial);
  }
}

function selectAc(acNo, scroll = false, tab = null) {
  const ac = state.data.constituencies.find((item) => item.ac_no === Number(acNo));
  if (!ac) return;
  state.selectedAc = ac.ac_no;
  if (tab) state.acTab = tab;
  document.querySelectorAll(".ac-chip").forEach((chip) => {
    chip.classList.toggle("is-active", Number(chip.dataset.ac) === ac.ac_no);
    chip.setAttribute("aria-pressed", String(Number(chip.dataset.ac) === ac.ac_no));
  });
  renderAcProfile(ac);
  if (scroll) {
    document.getElementById("constituencies").scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "start" });
  }
}

function getPredAc(acNo) {
  return (state.data?.forecast?.acs || []).find((item) => item.ac_no === Number(acNo)) || null;
}

function recomputeAcWhatIf(predAc, deltas) {
  const cands = predAc.candidates || {};
  const parties = Object.keys(cands);
  if (!parties.length) return null;
  const adjusted = {};
  let total = 0;
  parties.forEach((p) => {
    const base = Number(cands[p].share_p50 || 0);
    const d = Number(deltas[p] || 0);
    const val = Math.max(0.2, base + d);
    adjusted[p] = val;
    total += val;
  });
  const shares = {};
  parties.forEach((p) => {
    shares[p] = total > 0 ? (adjusted[p] / total) * 100 : 0;
  });
  const sorted = Object.entries(shares).sort((a, b) => b[1] - a[1]);
  const leader = sorted[0]?.[0] || "BJP";
  const runner = sorted[1]?.[0] || "INC";
  const marginPts = (shares[leader] || 0) - (shares[runner] || 0);
  // Logistic approximation calibrated to ~6.5 pt SD for instant interactive win probability
  const expScores = {};
  let expSum = 0;
  parties.forEach((p) => {
    const sc = Math.exp((shares[p] - shares[leader]) / 5.5);
    expScores[p] = sc;
    expSum += sc;
  });
  const probs = {};
  parties.forEach((p) => {
    probs[p] = expSum > 0 ? expScores[p] / expSum : 0;
  });
  return { shares, probs, leader, runner, marginPts };
}

function renderAcProfile(ac) {
  const predAc = getPredAc(ac.ac_no);
  const activeParty = state.acTab === "prediction" && predAc ? predAc.favorite : ac.winner_party_2022;
  const color = partyColor(activeParty);
  const stats = [
    ["Electors", fmtInt(ac.electors), "2026 roll"],
    ["Polling parts", fmtInt(ac.booths), "in this AC"],
    ["Turnout · 2022", fmtPct(ac.turnout_pct_2022), "assembly election"],
    ["Margin · 2022", fmtInt(ac.margin_votes_2022), `${fmtPct(ac.margin_pct_2022, 2)} of votes`],
  ];
  const tabsHtml = predAc
    ? `
      <div class="profile-tabs" role="tablist" aria-label="Constituency view mode">
        <button type="button" class="profile-tab ${state.acTab === "history" ? "is-active" : ""}" data-ac-tab="history">Electorate &amp; History</button>
        <button type="button" class="profile-tab ${state.acTab === "prediction" ? "is-active" : ""}" data-ac-tab="prediction">2027 Prediction Infosheet</button>
      </div>`
    : "";

  const topHtml = `
    <div class="profile-top" style="--profile-party:${color};--winner-party:${color}">
      <div class="profile-heading">
        <div>
          <p class="card-kicker">AC ${String(ac.ac_no).padStart(2, "0")} · ${esc(ac.district || "Goa")} · ${esc(ac.reservation || "—")}</p>
          <h3>${esc(ac.ac_name)}</h3>
          <p class="profile-sub">${ac.pc_name ? `${esc(ac.pc_name)} parliamentary constituency` : "Assembly constituency"} · ${fmtInt(ac.electors)} electors</p>
        </div>
        <div class="profile-winner">
          <span class="profile-winner-dot"></span>
          <div>
            <strong>${esc(state.acTab === "prediction" && predAc ? `${partyLabel(predAc.favorite)} (${fmtPct(predAc.favorite_prob * 100, 0)})` : ac.winner_2022 || "—")}</strong>
            <span>${state.acTab === "prediction" && predAc ? `2027 ML favourite · ${esc(predAc.competitiveness)}` : `${esc(partyLabel(ac.winner_party_2022))} · 2022 winner`}</span>
          </div>
        </div>
      </div>
      <div class="profile-stats">
        ${stats.map(([label, value, sub]) => `<div class="profile-stat"><span>${label}</span><strong>${value}</strong><small>${sub}</small></div>`).join("")}
      </div>
      ${tabsHtml}
    </div>`;

  if (state.acTab === "prediction" && predAc) {
    $("acProfile").innerHTML = topHtml + `<div id="acPredContainer"></div>`;
    renderAcPredictionTab(ac, predAc);
  } else {
    const historyRows = (ac.history || [])
      .map(
        (row) => `
          <tr>
            <td class="year-cell">${row.year}${row.subtype === "bye" ? '<span class="bye-tag">bye</span>' : ""}${row.pre_delimitation ? '<span class="bye-tag">pre-delim</span>' : ""}</td>
            <td>
              <span class="winner-cell" title="${esc(row.winner || "—")}">
                <i style="--dot:${partyColor(row.winner_party)}"></i>
                <span class="winner-name">${esc(row.winner || "—")}</span>
              </span>
              <span class="muted-cell">${esc(partyLabel(row.winner_party))}${row.runner_up_party ? ` · ${esc(partyLabel(row.runner_up_party))} second` : ""}</span>
            </td>
            <td class="margin-cell">${row.margin_pct !== null && row.margin_pct !== undefined ? fmtPct(row.margin_pct, 2) : "—"}</td>
            <td class="muted-cell">${fmtPct(row.turnout_pct)}</td>
          </tr>`
      )
      .join("");
    const gender = ac.gender;
    const genderTotal = Math.max(1, Object.values(gender).reduce((sum, value) => sum + value, 0));
    const ageBars = Object.entries(ac.age_brackets)
      .filter(([label]) => label !== "unknown")
      .map(([label, value]) => {
        const maxAge = Math.max(...Object.entries(ac.age_brackets).filter(([key]) => key !== "unknown").map(([, count]) => count), 1);
        return `
          <div class="age-bar-row">
            <span>${esc(label)}</span>
            <span class="age-bar-track"><span class="age-bar-fill" style="width:${(value / maxAge) * 100}%"></span></span>
            <span class="age-bar-value">${fmtCompact(value)}</span>
          </div>`;
      })
      .join("");

    $("acProfile").innerHTML = topHtml + `
      <div class="profile-body">
        <section class="profile-panel">
          <div class="panel-head-inline">
            <h4>Recent elections</h4>
            <button type="button" class="info-btn" aria-label="About constituency elections table" data-info="General and bye-election results (2002–2022) for this constituency. 2002 and 2007 are matched by constituency name using pre-delimitation boundaries.">?</button>
          </div>
          <table class="profile-table">
            <thead><tr><th>Year</th><th>Winner</th><th>Margin</th><th>Turnout</th></tr></thead>
            <tbody>${historyRows || `<tr><td colspan="4" class="muted-cell">No recent results.</td></tr>`}</tbody>
          </table>
        </section>
        <section class="profile-panel">
          <div class="panel-head-inline">
            <h4>Who lives here</h4>
            <button type="button" class="info-btn" aria-label="About constituency demographics" data-info="Gender and age breakdown from the 2026 Final SIR roll, plus party vote shares in 2012, 2017, and 2022.">?</button>
          </div>
          <div class="profile-demo">
            <div class="demo-block">
              <h5>Gender</h5>
              <div class="demo-bar">
                <span style="--segment:#b74b35;width:${(gender.female / genderTotal) * 100}%"></span>
                <span style="--segment:#2f7f8f;width:${(gender.male / genderTotal) * 100}%"></span>
                <span style="--segment:#cabda8;width:${(gender.unknown / genderTotal) * 100}%"></span>
                <span style="--segment:#c39a4b;width:${(gender.third / genderTotal) * 100}%"></span>
              </div>
              <div class="demo-legend">
                <span><i style="--dot:#b74b35"></i>Female ${fmtPct((gender.female / genderTotal) * 100)}</span>
                <span><i style="--dot:#2f7f8f"></i>Male ${fmtPct((gender.male / genderTotal) * 100)}</span>
                <span><i style="--dot:#cabda8"></i>Unknown ${fmtPct((gender.unknown / genderTotal) * 100)}</span>
              </div>
            </div>
            <div class="demo-block">
              <h5>Age bands</h5>
              <div class="age-bars">${ageBars}</div>
            </div>
            <div class="demo-block">
              <div class="demo-head-inline">
                <h5>Party vote-share history</h5>
                <button type="button" class="info-btn" aria-label="About party vote-share history" data-info="Vote-share trend for the top parties in this constituency across general elections from 2002 to 2022 (seats created in 2008 start at 2012).">?</button>
              </div>
              <div class="profile-chart" id="acPartyChart"></div>
              <div class="party-legend" id="acPartyLegend"></div>
            </div>
          </div>
        </section>
      </div>
    `;
    renderAcPartyChart(ac);
  }

  $("acProfile").querySelectorAll("[data-ac-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.acTab = btn.dataset.acTab;
      renderAcProfile(ac);
    });
  });
  activateInfoButtons($("acProfile"));
}

function renderAcPredictionTab(ac, predAc) {
  const container = $("acPredContainer");
  if (!container) return;
  const acDeltas = state.whatIfDeltas[ac.ac_no] || {};
  const hasDeltas = Object.values(acDeltas).some((v) => Math.abs(Number(v)) > 0.01);
  const simLive = hasDeltas ? recomputeAcWhatIf(predAc, acDeltas) : null;

  const lensParties = ["BJP", "INC", "MGP", "AAP", "GFP", "RGP", "SHS", "IND"];
  const vp = lensParties.includes(state.viewerParty) ? state.viewerParty : "BJP";
  const lens = (predAc.party_lenses || {})[vp] || Object.values(predAc.party_lenses || {})[0];
  const cands = predAc.candidates || {};

  const favParty = simLive ? simLive.leader : predAc.favorite;
  const favProb = simLive ? simLive.probs[favParty] : predAc.favorite_prob;
  const marginPts = simLive ? simLive.marginPts : predAc.proj_margin_pct;
  const estPolled = predAc.est_votes_polled || 20000;
  const marginVotes = Math.round((estPolled * marginPts) / 100);

  const mlaStatus =
    predAc.seat_status === "VACANT_EXPIRED"
      ? "Vacant (By-poll / Open Seat)"
      : `${predAc.current_mla || "—"} (${partyLabel(predAc.current_party)})`;

  const sortedCands = Object.values(cands).sort((a, b) => {
    const sa = simLive ? simLive.shares[a.party] : a.share_p50;
    const sb = simLive ? simLive.shares[b.party] : b.share_p50;
    return sb - sa;
  });

  const slateRowsHtml = sortedCands
    .map((c) => {
      const sh = simLive ? simLive.shares[c.party] : c.share_p50;
      const pr = simLive ? simLive.probs[c.party] : c.win_prob;
      const dec = c.decomposition || {};
      const pPts = Number(dec.party_loyalty_pts || 0);
      const lPts = Number(dec.local_connections_pts || 0);
      return `
        <tr>
          <td>
            <span class="winner-cell">
              <i style="--dot:${partyColor(c.party)}"></i>
              <strong>${esc(partyLabel(c.party))}</strong>
            </span>
            <span class="muted-cell">${esc(c.candidate_name)}</span>
            <div class="decomp-mini">
              <span>${esc(c.role)}</span>
            </div>
          </td>
          <td>
            <strong>${fmtPct(sh, 1)}</strong>
            <div class="decomp-mini"><span>P10–P90: ${fmtNumber(c.share_p10, 0)}–${fmtNumber(c.share_p90, 0)}%</span></div>
          </td>
          <td><strong>${fmtPct(pr * 100, 0)}</strong></td>
          <td>
            <div class="decomp-mini">
              <span class="${pPts >= 0 ? "decomp-pos" : "decomp-neg"}">Party ${pPts >= 0 ? "+" : ""}${fmtNumber(pPts, 1)}</span>
              <span class="${lPts >= 0 ? "decomp-pos" : "decomp-neg"}">Local ${lPts >= 0 ? "+" : ""}${fmtNumber(lPts, 1)}</span>
            </div>
            <div class="decomp-mini"><span>2024 LS: ${fmtPct(dec.ls_2024_share_pct, 1)} · 2025 ZP: ${fmtPct(dec.zp_2025_share_pct, 1)}</span></div>
          </td>
        </tr>`;
    })
    .join("");

  // Dynamic Flip Conditions if What-If sliders are active
  let flipItems = lens?.flip_conditions || [];
  let viewerWinProb = lens?.win_prob || 0;
  let viewerShare = lens?.share_range_pct?.[1] || 0;
  if (simLive) {
    viewerWinProb = simLive.probs[vp] || 0;
    viewerShare = simLive.shares[vp] || 0;
    const isLead = simLive.leader === vp;
    if (isLead) {
      const rShare = simLive.shares[simLive.runner] || 0;
      const m = viewerShare - rShare;
      flipItems = [
        `[What-If Active] ${partyLabel(vp)} now leads ${partyLabel(simLive.runner)} by ${fmtNumber(m, 1)} pts (~${fmtInt(Math.round((estPolled * m) / 100))} votes).`,
        `Vulnerability Threshold: A ${fmtNumber(m / 2 + 0.3, 1)}% net swing toward ${partyLabel(simLive.runner)} flips the seat.`,
      ];
    } else {
      const lShare = simLive.shares[simLive.leader] || 0;
      const gap = lShare - viewerShare;
      const need = gap / 2 + 0.5;
      flipItems = [
        `[What-If Active] ${partyLabel(vp)} trails ${partyLabel(simLive.leader)} by ${fmtNumber(gap, 1)} pts (~${fmtInt(Math.round((estPolled * gap) / 100))} votes).`,
        `Direct Path: Shifting ${fmtNumber(need, 1)}% of polled votes (~${fmtInt(Math.round((estPolled * need) / 100))} voters) from ${partyLabel(simLive.leader)} to ${partyLabel(vp)} flips the lead.`,
      ];
    }
  }

  const tb = lens?.target_booths || {};
  const sliderParties = ["BJP", "INC", "IND", "AAP", "RGP", "SHS"].concat(
    ["MGP", "GFP"].filter((p) => (cands[p]?.share_p50 || 0) >= 2.0)
  );

  container.innerHTML = `
    <div class="pred-infosheet">
      <div class="pred-banner">
        <div class="pred-metric">
          <span>2027 Projected Winner <button type="button" class="info-btn" aria-label="About 2027 Projected Winner" data-info="The party most likely to win this seat across 10,000 Monte Carlo simulations, its win probability (%), and projected vote-share margin in percentage points and estimated votes.">?</button></span>
          <strong style="color:${partyColor(favParty)}">${esc(partyLabel(favParty))} · ${fmtPct(favProb * 100, 0)}</strong>
          <small>Margin ~${fmtNumber(marginPts, 1)} pts (~${fmtInt(marginVotes)} votes)</small>
        </div>
        <div class="pred-metric">
          <span>Sitting MLA (2026 Official) <button type="button" class="info-btn" aria-label="About Sitting MLA" data-info="Official 2026 Goa Vidhan Sabha member and current party affiliation, including post-2022 party switches/mergers or vacant seats.">?</button></span>
          <strong>${esc(mlaStatus)}</strong>
          <small>${predAc.seat_status === "VACANT_EXPIRED" ? "Open seat dynamics" : "Includes post-2022 party status"}</small>
        </div>
        <div class="pred-metric">
          <span>2027 Draft Roll &amp; Turnout <button type="button" class="info-btn" aria-label="About 2027 Draft Roll and Turnout" data-info="Total electors in the 2027 Draft Electoral Roll for this AC, plus estimated 2027 voter turnout (%) and projected polled votes.">?</button></span>
          <strong>${fmtInt(predAc.electors_2027_draft)}</strong>
          <small>Est. turnout ${fmtPct(predAc.est_turnout_pct, 1)} (~${fmtInt(estPolled)} votes)</small>
        </div>
        <div class="pred-metric">
          <span>Primary Seat Driver <button type="button" class="info-btn" aria-label="About Primary Seat Driver" data-info="Whether this seat is driven more by Party Loyalty (MP/national wave) or Local Connections (MLA/personal vote), along with its competitiveness tier and region.">?</button></span>
          <strong>${esc(predAc.driver_type)}</strong>
          <small>${esc(predAc.competitiveness)} seat · ${esc(predAc.region)}</small>
        </div>
      </div>

      <div class="lens-bar" role="group" aria-label="Select party lens">
        <span class="lens-label">Pick your party lens: <button type="button" class="info-btn" aria-label="About party lens" data-info="Switches the strategic view below (flip conditions, campaign recommendations, and target booths) to the selected party's perspective.">?</button></span>
        ${lensParties
          .map(
            (p) => `
              <button type="button" class="lens-pill ${vp === p ? "is-active" : ""}" data-lens-party="${p}" style="--dot:${partyColor(p)}">
                <i></i>${esc(partyLabel(p))}
              </button>`
          )
          .join("")}
      </div>

      <div class="pred-grid">
        <section class="pred-card">
          <h4>6+ Candidate Slate &amp; Party-vs-Local Decomposition</h4>
          <table class="slate-table">
            <thead>
              <tr>
                <th>Party &amp; Candidate</th>
                <th>Proj. Share <button type="button" class="info-btn" aria-label="About Projected Share and P10-P90" data-info="Median (P50) projected vote share. P10–P90 is the 80% confidence range (10th to 90th percentile) across 10,000 simulated elections.">?</button></th>
                <th>Win % <button type="button" class="info-btn" aria-label="About Win Percentage" data-info="Percentage of 10,000 simulated elections where this candidate finishes 1st.">?</button></th>
                <th>Party (MP) vs Local (MLA) <button type="button" class="info-btn" aria-label="About Party vs Local decomposition" data-info="Party (+/- pts): party loyalty baseline from MP/statewide strength. Local (+/- pts): candidate's personal/MLA ground advantage or drag. 2024 LS: party vote share in this AC segment in the 2024 Lok Sabha election. 2025 ZP: party vote share in the 2025 Zilla Panchayat election.">?</button></th>
              </tr>
            </thead>
            <tbody>${slateRowsHtml}</tbody>
          </table>
        </section>

        <section class="pred-card">
          <h4>${esc(partyLabel(vp))} Lens · Win Chance ${fmtPct(viewerWinProb * 100, 1)} (${fmtPct(viewerShare, 1)} share) <button type="button" class="info-btn" aria-label="About Party Lens and Flip Conditions" data-info="Shows the selected party's win probability, projected share, and the exact vote-share swing or vote count needed to flip (or hold) the seat.">?</button></h4>
          <ul class="flip-list">
            ${flipItems.map((txt) => `<li class="flip-item">${esc(txt)}</li>`).join("")}
          </ul>
          <h4 style="margin-top:16px;">Actionable Campaign Recommendations <button type="button" class="info-btn" aria-label="About Campaign Recommendations" data-info="Data-driven strategic actions derived from historical Form 20 booths, MP-vs-MLA vote gaps, and 2026–2027 Draft Roll youth/growth trends.">?</button></h4>
          <ul class="rec-list">
            ${(lens?.recommendations || [])
              .map(
                (r) => `
                  <li class="rec-item">
                    <strong><span>${esc(r.lever)}</span><span class="rec-badge">${esc(r.priority)}</span></strong>
                    <span>${esc(r.detail)}</span>
                  </li>`
              )
              .join("") || `<li class="rec-item">No high-priority alerts for this party here.</li>`}
          </ul>
        </section>
      </div>

      <section class="pred-card">
        <h4>Priority Target Polling Stations (Aggregate Booth Strategy · No PII) <button type="button" class="info-btn" aria-label="About Priority Target Polling Stations" data-info="Booth-level targeting using aggregate Form 20 results and 2027 Draft Roll counts only. No individual voter data (PII) is used.">?</button></h4>
        <div class="booth-grid">
          <div class="booth-col">
            <h5>Razor-Thin Swing Booths <button type="button" class="info-btn" aria-label="About Razor-Thin Swing Booths" data-info="Polling stations with the smallest historical winning margins in Form 20 results—where small voter shifts can flip the booth.">?</button></h5>
            ${(tb.swing_booths || [])
              .map(
                (b) => `
                  <div class="booth-item">
                    <b>Part ${b.part_number}: ${esc(b.ps_name)}</b>
                    <span>${b.latest_hist_year} margin ${fmtPct(b.margin_pct, 1)} (${esc(partyLabel(b.latest_winner))}) · ${fmtInt(b.electors_2027)} electors</span>
                  </div>`
              )
              .join("") || `<p class="muted-cell">Booth Form 20 data unavailable for this AC.</p>`}
          </div>
          <div class="booth-col">
            <h5>${esc(partyLabel(vp))} Mobilization Strongholds <button type="button" class="info-btn" aria-label="About Mobilization Strongholds" data-info="Polling stations where the selected party historically achieved its highest vote shares—key for turnout maximization.">?</button></h5>
            ${(tb.mobilization_strongholds || [])
              .map(
                (b) => `
                  <div class="booth-item">
                    <b>Part ${b.part_number}: ${esc(b.ps_name)}</b>
                    <span>${esc(partyLabel(vp))} ${fmtPct(b.party_share_pct, 1)} (${b.latest_hist_year}) · ${fmtInt(b.electors_2027)} electors</span>
                  </div>`
              )
              .join("") || `<p class="muted-cell">No historical stronghold booths logged for ${esc(partyLabel(vp))}.</p>`}
          </div>
          <div class="booth-col">
            <h5>High-Growth &amp; Youth Booths <button type="button" class="info-btn" aria-label="About High-Growth and Youth Booths" data-info="Polling stations with the fastest elector growth from 2026 to the 2027 Draft Roll and the highest share of 18–25 year-old voters.">?</button></h5>
            ${(tb.high_growth_youth_booths || [])
              .map(
                (b) => `
                  <div class="booth-item">
                    <b>Part ${b.part_number}: ${esc(b.ps_name)}</b>
                    <span>Roll ${b.roll_growth_26_27_pct >= 0 ? "+" : ""}${fmtPct(b.roll_growth_26_27_pct, 1)} (26→27) · Youth 18–25: ${fmtPct(b.youth_pct, 1)}</span>
                  </div>`
              )
              .join("")}
          </div>
        </div>
      </section>

      <section class="whatif-box">
        <div class="whatif-head">
          <div>
            <h4>Live "What-If" Constituency Simulator <button type="button" class="info-btn" aria-label="About Live What-If Simulator" data-info="Adjust any party's vote share by -15 to +15 percentage points to simulate local momentum or ground shifts; all win probabilities and flip conditions recalculate live.">?</button></h4>
            <small class="muted-cell">Adjust local candidate momentum or ground shifts (-15 to +15 pts) to re-score this seat live.</small>
          </div>
          <button type="button" class="profile-tab" id="resetWhatIfBtn">Reset</button>
        </div>
        <div class="whatif-sliders">
          ${sliderParties
            .map((p) => {
              const val = Number(acDeltas[p] || 0);
              return `
                <div class="whatif-row">
                  <label for="wi_${p}"><span>${esc(partyLabel(p))}</span><span>${val >= 0 ? "+" : ""}${val.toFixed(1)} pts</span></label>
                  <input id="wi_${p}" type="range" min="-15" max="15" step="0.5" value="${val}" data-whatif-party="${p}" />
                </div>`;
            })
            .join("")}
        </div>
      </section>
    </div>
  `;

  container.querySelectorAll("[data-lens-party]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.viewerParty = btn.dataset.lensParty;
      renderAcPredictionTab(ac, predAc);
    });
  });

  container.querySelectorAll("[data-whatif-party]").forEach((inp) => {
    inp.addEventListener("input", () => {
      state.whatIfDeltas[ac.ac_no] = state.whatIfDeltas[ac.ac_no] || {};
      state.whatIfDeltas[ac.ac_no][inp.dataset.whatifParty] = Number(inp.value);
      renderAcPredictionTab(ac, predAc);
    });
  });

  const resetBtn = $("resetWhatIfBtn");
  if (resetBtn) {
    resetBtn.addEventListener("click", () => {
      delete state.whatIfDeltas[ac.ac_no];
      renderAcPredictionTab(ac, predAc);
    });
  }
  activateInfoButtons(container);
}

function renderAcPartyChart(ac) {
  const rows = ac.party_history;
  const candidates = state.data.chart_parties
    .map((party) => ({
      party,
      max: Math.max(...rows.map((row) => row.shares[party] || 0)),
    }))
    .filter((item) => item.max > 2)
    .sort((a, b) => b.max - a.max)
    .slice(0, 5);
  if (!candidates.length) {
    $("acPartyChart").innerHTML = `<p class="chart-note">No party vote-share history available.</p>`;
    return;
  }
  const W = 440;
  const H = 230;
  const m = { top: 14, right: 18, bottom: 30, left: 32 };
  const plotW = W - m.left - m.right;
  const plotH = H - m.top - m.bottom;
  const maxY = Math.max(40, Math.ceil(Math.max(...candidates.map((item) => item.max)) / 10) * 10);
  const x = (index) => m.left + (index / Math.max(1, rows.length - 1)) * plotW;
  const y = (value) => m.top + plotH - (value / maxY) * plotH;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `Party vote-share history for ${ac.ac_name}` });

  [0, Math.round(maxY / 2), maxY].forEach((tick) => {
    svg.appendChild(svgEl("line", { x1: m.left, x2: W - m.right, y1: y(tick), y2: y(tick), class: "svg-grid" }));
    svgText(svg, m.left - 7, y(tick) + 3, `${tick}%`, "svg-axis", "end");
  });
  svg.appendChild(svgEl("line", { x1: m.left, x2: W - m.right, y1: y(0), y2: y(0), class: "svg-axis-line" }));
  rows.forEach((row, index) => {
    const anchor = index === 0 ? "start" : index === rows.length - 1 ? "end" : "middle";
    svgText(svg, x(index), y(0) + 18, String(row.year), "svg-axis-strong", anchor);
  });

  candidates.forEach(({ party }) => {
    const points = rows.map((row, index) => ({
      x: x(index),
      y: y(row.shares[party] || 0),
      value: row.shares[party] || 0,
      year: row.year,
    }));
    const path = points.map((point, index) => `${index === 0 ? "M" : "L"}${point.x.toFixed(2)},${point.y.toFixed(2)}`).join(" ");
    svg.appendChild(
      svgEl("path", {
        d: path,
        fill: "none",
        stroke: partyColor(party),
        "stroke-width": 2,
        "stroke-linecap": "round",
        "stroke-linejoin": "round",
      })
    );
    points.forEach((point) => {
      const circle = svgEl("circle", {
        cx: point.x,
        cy: point.y,
        r: 3,
        fill: partyColor(party),
        stroke: "#fffcf6",
        "stroke-width": 1.4,
      });
      circle.setAttribute(
        "data-tip",
        tooltipHtml(
          `<b>${point.year}</b><br><span class="tooltip-party"><i style="--dot:${partyColor(party)}"></i>${esc(partyLabel(party))}</span>${fmtPct(point.value, 2)} vote share`
        )
      );
      svg.appendChild(circle);
    });
  });

  const chart = $("acPartyChart");
  chart.replaceChildren(svg);
  activateTooltips(chart);
  $("acPartyLegend").innerHTML = candidates
    .map(
      ({ party }) =>
        `<span><i style="--dot:${partyColor(party)}"></i>${esc(partyLabel(party))}</span>`
    )
    .join("");
}

function computeSwingSeats(swing) {
  const tally = {};
  const pair = state.alliance && state.alliance !== "none" ? state.alliance.split("+") : null;
  state.data.forecast.acs.forEach((ac) => {
    const shares = { ...ac.baseline };
    if (pair && pair.length === 2) {
      const [lead, junior] = pair;
      const jShare = shares[junior] || 0;
      shares[lead] = (shares[lead] || 0) + jShare * 0.9;
      shares.OTH = (shares.OTH || 0) + jShare * 0.1;
      shares[junior] = 0;
    }
    const transfer = swing / 100;
    shares.BJP = Math.max(0, (shares.BJP || 0) + transfer);
    shares.INC = Math.max(0, (shares.INC || 0) - transfer);
    const total = Object.values(shares).reduce((sum, value) => sum + value, 0) || 1;
    Object.keys(shares).forEach((party) => {
      shares[party] /= total;
    });
    const winner = Object.entries(shares).sort((a, b) => b[1] - a[1])[0][0];
    tally[winner] = (tally[winner] || 0) + 1;
  });
  return tally;
}

function renderForecast() {
  const slider = $("swingSlider");
  const update = () => {
    state.swing = Number(slider.value);
    const swing = state.swing;
    const direction = swing > 0 ? "BJP" : "INC";
    const amount = Math.abs(swing);
    $("swingValue").textContent = swing === 0
      ? "Neutral"
      : `${direction} +${fmtNumber(amount, 1)} · ${direction === "BJP" ? "INC" : "BJP"} −${fmtNumber(amount, 1)}`;
    document.querySelectorAll(".preset").forEach((button) => {
      button.classList.toggle("is-active", Number(button.dataset.swing) === swing);
    });
    document.querySelectorAll(".alliance-btn").forEach((button) => {
      button.classList.toggle("is-active", button.dataset.alliance === state.alliance);
    });
    renderSwingSeats(computeSwingSeats(swing));
    renderSwingCurve(swing);
  };

  slider.addEventListener("input", update);
  document.querySelectorAll(".preset").forEach((button) => {
    button.addEventListener("click", () => {
      slider.value = button.dataset.swing;
      update();
    });
  });
  document.querySelectorAll(".alliance-btn").forEach((button) => {
    button.addEventListener("click", () => {
      state.alliance = button.dataset.alliance;
      update();
    });
  });
  update();
  renderSeatRanges();
  renderWinGrid();
  const note = state.data.forecast.method;
  if (note && note.baseline) {
    $("forecastMethod").innerHTML = `<strong>How the 2027 model works.</strong> ${esc(note.baseline)} ${esc(note.uncertainty || "")}`;
  }
}

function renderSwingSeats(tally) {
  const entries = Object.entries(tally)
    .filter(([, seats]) => seats > 0)
    .sort((a, b) => b[1] - a[1] || state.data.chart_parties.indexOf(a[0]) - state.data.chart_parties.indexOf(b[0]));
  $("swingSeats").innerHTML = entries
    .map(
      ([party, seats]) => `
        <div class="seat-card" style="--party:${partyColor(party)}">
          <strong>${seats}</strong>
          <span><i></i>${esc(partyLabel(party))}</span>
        </div>`
    )
    .join("");
}

function renderSwingCurve(currentSwing) {
  const values = [];
  for (let swing = -10; swing <= 10; swing += 1) {
    const tally = computeSwingSeats(swing);
    values.push({ swing, bjp: tally.BJP || 0, inc: tally.INC || 0 });
  }
  const W = 660;
  const H = 330;
  const m = { top: 26, right: 20, bottom: 44, left: 40 };
  const plotW = W - m.left - m.right;
  const plotH = H - m.top - m.bottom;
  const x = (swing) => m.left + ((swing + 10) / 20) * plotW;
  const y = (seats) => m.top + plotH - (seats / 40) * plotH;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Projected BJP and INC seats across a uniform swing" });

  [0, 10, 20, 30, 40].forEach((tick) => {
    svg.appendChild(svgEl("line", { x1: m.left, x2: W - m.right, y1: y(tick), y2: y(tick), class: "svg-dark-grid" }));
    svgText(svg, m.left - 9, y(tick) + 3, String(tick), "svg-dark-axis", "end");
  });
  svg.appendChild(svgEl("line", { x1: m.left, x2: W - m.right, y1: y(0), y2: y(0), stroke: "rgba(248,242,231,.22)", "stroke-width": 1 }));
  svg.appendChild(svgEl("line", { x1: m.left, x2: W - m.right, y1: y(21), y2: y(21), stroke: "rgba(231,206,149,.65)", "stroke-width": 1.1, "stroke-dasharray": "5 5" }));
  svgText(svg, W - m.right, y(21) - 7, "majority 21", "svg-threshold-label", "end");

  [-10, -5, 0, 5, 10].forEach((tick) => {
    svgText(svg, x(tick), y(0) + 20, tick === 0 ? "0" : `${tick > 0 ? "+" : ""}${tick}`, "svg-dark-axis", "middle");
  });
  svgText(svg, x(0), y(0) + 35, "INC swing  ←  →  BJP swing", "svg-dark-axis", "middle");

  const drawSeries = (key, color, label) => {
    const points = values.map((item) => ({ x: x(item.swing), y: y(item[key]), value: item[key], swing: item.swing }));
    const path = points.map((point, index) => `${index === 0 ? "M" : "L"}${point.x.toFixed(2)},${point.y.toFixed(2)}`).join(" ");
    svg.appendChild(
      svgEl("path", {
        d: path,
        fill: "none",
        stroke: color,
        "stroke-width": 2.7,
        "stroke-linecap": "round",
        "stroke-linejoin": "round",
      })
    );
    points.forEach((point) => {
      const circle = svgEl("circle", {
        cx: point.x,
        cy: point.y,
        r: 2.7,
        fill: color,
        stroke: "#0b2934",
        "stroke-width": 1.2,
        class: "svg-dark-point",
      });
      circle.setAttribute(
        "data-tip",
        tooltipHtml(
          `<b>${label} · ${point.swing > 0 ? "+" : ""}${point.swing} swing</b><br>${point.value} seats`
        )
      );
      svg.appendChild(circle);
    });
    const last = points[points.length - 1];
    svgText(svg, last.x + 7, last.y + 3, label, "svg-dark-axis-strong", "start");
  };

  drawSeries("inc", "#6da8de", "INC");
  drawSeries("bjp", "#f0a061", "BJP");

  const current = values.reduce((best, item) =>
    Math.abs(item.swing - currentSwing) < Math.abs(best.swing - currentSwing) ? item : best
  );
  const currentX = x(currentSwing);
  svg.appendChild(svgEl("line", { x1: currentX, x2: currentX, y1: m.top, y2: y(0), class: "svg-current-marker", stroke: "rgba(248,242,231,.42)" }));
  [
    ["bjp", "#f0a061"],
    ["inc", "#6da8de"],
  ].forEach(([key, color]) => {
    svg.appendChild(
      svgEl("circle", {
        cx: currentX,
        cy: y(current[key]),
        r: 5,
        fill: color,
        stroke: "#0b2934",
        "stroke-width": 2,
      })
    );
  });

  const wrap = $("swingCurve");
  wrap.replaceChildren(svg);
  activateTooltips(wrap);
}

function renderSeatRanges() {
  const ranges = state.data.forecast.seat_ranges.filter((item) => item.p90 > 0);
  const maxSeats = 40;
  $("seatRangeChart").innerHTML = ranges
    .map((item) => {
      const left = (item.p10 / maxSeats) * 100;
      const width = Math.max(1.2, ((item.p90 - item.p10) / maxSeats) * 100);
      const median = (item.p50 / maxSeats) * 100;
      return `
        <div class="range-row" style="--party:${partyColor(item.party)}">
          <span class="range-party"><i></i>${esc(partyLabel(item.party))}</span>
          <span class="range-track" data-tip="${esc(
            `<b>${esc(partyLabel(item.party))}</b><br>80% range: ${item.p10}–${item.p90} seats<br>Median: ${item.p50} seats`
          )}">
            <span class="range-line" style="left:0;right:0"></span>
            <span class="range-band" style="left:${left}%;width:${width}%"></span>
            <span class="range-dot" style="left:${median}%"></span>
          </span>
          <span class="range-median">${item.p50}</span>
        </div>`;
    })
    .join("");

  const bjp = ranges.find((item) => item.party === "BJP");
  const inc = ranges.find((item) => item.party === "INC");
  $("forecastStats").innerHTML = `
    <div class="forecast-stat"><strong>${bjp ? fmtPct(bjp.majority_prob * 100, 0) : "—"}</strong><span>BJP chance of 21+ seats</span></div>
    <div class="forecast-stat"><strong>${bjp ? fmtPct(bjp.largest_prob * 100, 0) : "—"}</strong><span>BJP chance of largest party</span></div>
    <div class="forecast-stat"><strong>${bjp ? bjp.p50 : "—"}</strong><span>Median BJP seats</span></div>
    <div class="forecast-stat"><strong>${inc ? inc.p50 : "—"}</strong><span>Median INC seats</span></div>
  `;
  activateTooltips($("seatRangeChart"));
}

function renderWinGrid() {
  const acRows = [...state.data.forecast.acs].sort((a, b) => a.ac_no - b.ac_no);
  $("winGrid").innerHTML = acRows
    .map((ac) => {
      const color = partyColor(ac.favorite);
      const alpha = 0.22 + Math.min(0.72, ac.favorite_prob * 0.72);
      const topText = ac.top
        .map((item) => `${partyLabel(item.party)} ${fmtPct(item.prob * 100, 0)}`)
        .join(" · ");
      return `
        <button type="button" class="win-tile" data-ac="${ac.ac_no}" style="--tile:${rgba(color, alpha)}" aria-label="AC ${ac.ac_no}, ${esc(
          ac.ac_name
        )}, model favourite ${esc(partyLabel(ac.favorite))} at ${fmtPct(ac.favorite_prob * 100, 0)}" data-tip="${esc(
          `<b>${esc(ac.ac_name)}</b><br><span class="tooltip-muted">AC ${ac.ac_no} · model baseline</span><br>${esc(topText)}`
        )}">
          <strong>${String(ac.ac_no).padStart(2, "0")}</strong>
          <span>${fmtPct(ac.favorite_prob * 100, 0)}</span>
        </button>`;
    })
    .join("");
  const parties = [...new Set(acRows.map((ac) => ac.favorite))];
  $("winLegend").innerHTML = parties
    .map(
      (party) =>
        `<span><i style="--dot:${partyColor(party)}"></i>${esc(partyLabel(party))}</span>`
    )
    .join("");
  activateTooltips($("winGrid"));
}

function renderMethod() {
  const { meta, forecast } = state.data;
  $("methodSources").innerHTML = meta.sources.map((source) => esc(source)).join("<br>");
  $("methodUpdated").innerHTML = `Snapshot: <strong>${esc(meta.last_updated_label)}</strong>.<br>${fmtInt(
    forecast.simulations
  )} scenario runs.`;
}

async function loadData() {
  try {
    const response = await fetch(DATA_URL, { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    state.data = await response.json();
    renderAll();
  } catch (error) {
    console.error(error);
    $("dataError").hidden = false;
    document.querySelectorAll(".reveal").forEach((node) => node.classList.add("is-visible"));
  }
}

function setupGlobalClicks() {
  document.addEventListener("click", (event) => {
    const target = event.target.closest("[data-ac]");
    if (!target) {
      hideTooltip();
      return;
    }
    const acNo = Number(target.dataset.ac);
    const inPicker = target.closest("#acResults");
    const inWinGrid = target.closest("#winGrid");
    const isActualClick = event.type === "click";
    if (isActualClick) selectAc(acNo, !inPicker, inWinGrid ? "prediction" : null);
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      hideTooltip();
      return;
    }
    if (event.key !== "Enter" && event.key !== " ") return;
    const target = event.target.closest("[data-ac]");
    if (!target || target.tagName === "BUTTON") return;
    event.preventDefault();
    selectAc(Number(target.dataset.ac), !target.closest("#acResults"));
  });
}

function init() {
  tooltipEl = $("chartTooltip");
  setupGlobalClicks();
  activateInfoButtons();
  window.addEventListener("scroll", hideTooltip, { passive: true });
  loadData();
}

init();
