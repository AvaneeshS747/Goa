const APP_CONFIG = window.__GOA_CONFIG__ || {};
const DATA_URL = APP_CONFIG.HOMEPAGE_DATA_URL || "/home/assets/data.json";
const SVG_NS = "http://www.w3.org/2000/svg";

const state = {
  data: null,
  selectedAc: null,
  swing: 0,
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

function hideTooltip() {
  tooltipEl?.classList.remove("is-visible");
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
  $("heroUpdated").textContent = `Last updated ${meta.last_updated_label} · public, aggregate-only data.`;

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
    <p class="insight-body">${fmtPct(youngest.youth_share_pct)} of its electors are aged 18–25, compared with ${fmtPct(oldest.youth_share_pct)} in ${esc(oldest.ac_name)}. ${esc(largest.ac_name)} is the largest constituency with ${fmtInt(largest.electors)} electors. Women outnumber men on the roll by ${fmtInt(female - male)}.</p>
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
      rect.setAttribute(
        "data-tip",
        tooltipHtml(
          `<b>${yearData.year}${yearData.year === 2007 ? "*" : ""}</b><br><span class="tooltip-party"><i style="--dot:${partyColor(party)}"></i>${esc(partyLabel(party))}</span>${fmtInt(value)} seat${value === 1 ? "" : "s"}`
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
    svgText(svg, x + barW / 2, y(0) + 34, yearData.year === 2007 ? "pre-delimitation" : "general", "svg-axis", "middle");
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
        cells.push(`<div class="heatmap-cell" style="--cell:rgba(201,188,169,.22)" data-tip="${esc(
          `<b>${esc(row.ac_name)}</b><br>${year}: no result`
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

function selectAc(acNo, scroll = false) {
  const ac = state.data.constituencies.find((item) => item.ac_no === Number(acNo));
  if (!ac) return;
  state.selectedAc = ac.ac_no;
  document.querySelectorAll(".ac-chip").forEach((chip) => {
    chip.classList.toggle("is-active", Number(chip.dataset.ac) === ac.ac_no);
    chip.setAttribute("aria-pressed", String(Number(chip.dataset.ac) === ac.ac_no));
  });
  renderAcProfile(ac);
  if (scroll) {
    document.getElementById("constituencies").scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "start" });
  }
}

function renderAcProfile(ac) {
  const color = partyColor(ac.winner_party_2022);
  const stats = [
    ["Electors", fmtInt(ac.electors), "2026 roll"],
    ["Polling parts", fmtInt(ac.booths), "in this AC"],
    ["Turnout · 2022", fmtPct(ac.turnout_pct_2022), "assembly election"],
    ["Margin · 2022", fmtInt(ac.margin_votes_2022), `${fmtPct(ac.margin_pct_2022, 2)} of votes`],
  ];
  const historyRows = (ac.history || [])
    .map(
      (row) => `
        <tr>
          <td class="year-cell">${row.year}${row.subtype === "bye" ? '<span class="bye-tag">bye</span>' : ""}</td>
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

  $("acProfile").innerHTML = `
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
            <strong>${esc(ac.winner_2022 || "—")}</strong>
            <span>${esc(partyLabel(ac.winner_party_2022))} · 2022 winner</span>
          </div>
        </div>
      </div>
      <div class="profile-stats">
        ${stats.map(([label, value, sub]) => `<div class="profile-stat"><span>${label}</span><strong>${value}</strong><small>${sub}</small></div>`).join("")}
      </div>
    </div>
    <div class="profile-body">
      <section class="profile-panel">
        <h4>Recent elections</h4>
        <table class="profile-table">
          <thead><tr><th>Year</th><th>Winner</th><th>Margin</th><th>Turnout</th></tr></thead>
          <tbody>${historyRows || `<tr><td colspan="4" class="muted-cell">No recent results.</td></tr>`}</tbody>
        </table>
      </section>
      <section class="profile-panel">
        <h4>Who lives here</h4>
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
            <h5>Party vote-share history</h5>
            <div class="profile-chart" id="acPartyChart"></div>
            <div class="party-legend" id="acPartyLegend"></div>
          </div>
        </div>
      </section>
    </div>
  `;
  renderAcPartyChart(ac);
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
  state.data.forecast.acs.forEach((ac) => {
    const shares = { ...ac.baseline };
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
  update();
  renderSeatRanges();
  renderWinGrid();
  const note = state.data.forecast.method.note;
  if (note) {
    $("forecastMethod").innerHTML = `<strong>How the scenario works.</strong> Baseline vote share is 35% of 2017 plus 65% of 2022, normalised in every constituency. The simulation adds a shared state swing and local variation, then picks the winner in each of ${fmtInt(
      state.data.forecast.simulations
    )} runs. It does not know candidate lists, alliances, campaign events, or opinion polls. ${esc(note)}`;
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
  $("methodUpdated").innerHTML = `Data snapshot: <strong>${esc(meta.last_updated_label)}</strong>.<br>Forecast: ${fmtInt(
    forecast.simulations
  )} scenarios, generated for public exploration.`;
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
    const isActualClick = event.type === "click";
    if (isActualClick) selectAc(acNo, !inPicker);
  });

  document.addEventListener("keydown", (event) => {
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
  window.addEventListener("scroll", hideTooltip, { passive: true });
  loadData();
}

init();
