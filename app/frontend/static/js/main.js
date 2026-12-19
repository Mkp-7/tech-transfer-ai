/* Tech Transfer AI
   Module 1 + Module 2 + Module 3 + Module 4 frontend logic */

// Page routing
function showPage(pageId) {
  document.querySelectorAll(".page").forEach(p => p.classList.remove("active"));
  document.querySelectorAll(".nav-link").forEach(l => l.classList.remove("active"));
  const page = document.getElementById("page-" + pageId);
  if (page) page.classList.add("active");
  document.querySelectorAll(".nav-link[data-page='" + pageId + "']")
    .forEach(l => l.classList.add("active"));
}

document.querySelectorAll(".nav-link[data-page]").forEach(link => {
  link.addEventListener("click", function(e) {
    e.preventDefault();
    showPage(this.getAttribute("data-page"));
  });
});

showPage("m1");

// ══════════════════════════════════════════════════════════════
// MODULE 1
// ══════════════════════════════════════════════════════════════

let currentDocxUrl = null;
let currentMarkdown = "";

async function loadUnitOps() {
  try {
    const res = await fetch("/api/m1/unit-operations");
    const data = await res.json();
    const sel = document.getElementById("unit-op");
    sel.innerHTML = data.unit_operations
      .map(uo => `<option value="${uo.unit_op}">${uo.equipment_name} (${uo.unit_op})</option>`)
      .join("");
    // Also populate Module 2 dropdown
    const sel2 = document.getElementById("m2-unit-op");
    if (sel2) {
      sel2.innerHTML = data.unit_operations
        .map(uo => `<option value="${uo.unit_op}">${uo.equipment_name} (${uo.unit_op})</option>`)
        .join("");
    }
  } catch (e) {
    document.getElementById("unit-op").innerHTML =
      '<option value="Production Bioreactor">Production Bioreactor, 2000 L (Production Bioreactor)</option>';
  }
}

document.getElementById("ttp-source").addEventListener("change", function () {
  const uploadSection = document.getElementById("upload-section");
  uploadSection.classList.toggle("hidden", this.value !== "upload");
});

async function generateURS() {
  const unitOp = document.getElementById("unit-op").value;
  const docNumber = document.getElementById("doc-number").value || "URS-M1-001";
  const source = document.getElementById("ttp-source").value;

  if (!unitOp) { showError("Please select a unit operation."); return; }

  setLoading(true);
  hideError();
  document.getElementById("output-section").classList.add("hidden");

  const formData = new FormData();
  formData.append("unit_op", unitOp);
  formData.append("doc_number", docNumber);
  formData.append("use_llm", source === "upload" ? "true" : "false");

  if (source === "upload") {
    const file = document.getElementById("ttp-file").files[0];
    const apiKey = document.getElementById("api-key").value;
    if (!file) { setLoading(false); showError("Please upload a TTP file."); return; }
    if (!apiKey) { setLoading(false); showError("Please enter your Anthropic API key."); return; }
    const text = await file.text();
    formData.append("ttp_text", text);
  }

  try {
    const res = await fetch("/api/m1/generate-urs", { method: "POST", body: formData });
    const data = await res.json();

    if (!res.ok) { showError(data.detail || "Generation failed."); return; }

    currentMarkdown = data.urs_markdown;
    currentDocxUrl = data.download_url;

    document.getElementById("output-unit-op").textContent = unitOp;
    document.getElementById("urs-preview").innerHTML = renderMarkdown(data.urs_markdown);
    document.getElementById("output-section").classList.remove("hidden");
    document.getElementById("output-section").scrollIntoView({ behavior: "smooth" });

  } catch (e) {
    showError("Network error: " + e.message);
  } finally {
    setLoading(false);
  }
}

function downloadDocx() {
  if (!currentDocxUrl) return;
  const a = document.createElement("a");
  a.href = currentDocxUrl;
  a.download = "";
  a.click();
}

async function copyMarkdown() {
  if (!currentMarkdown) return;
  try {
    await navigator.clipboard.writeText(currentMarkdown);
    const btn = event.target;
    btn.textContent = "Copied!";
    setTimeout(() => { btn.textContent = "📋 Copy Markdown"; }, 2000);
  } catch (e) {
    alert("Could not copy. Try selecting the text manually.");
  }
}

function setLoading(on) {
  document.getElementById("spinner").classList.toggle("hidden", !on);
  document.getElementById("btn-generate").disabled = on;
}

function showError(msg) {
  const el = document.getElementById("error-msg");
  el.textContent = msg;
  el.classList.remove("hidden");
}

function hideError() {
  document.getElementById("error-msg").classList.add("hidden");
}

function renderMarkdown(md) {
  let html = md
    .replace(/^# (.+)$/gm, '<h1>$1</h1>')
    .replace(/^## (.+)$/gm, '<h2>$1</h2>')
    .replace(/^### (.+)$/gm, '<h3>$1</h3>')
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/^---$/gm, '<hr>')
    .replace(
      /(\|.+\|\n)(\|[-| :]+\|\n)((?:\|.+\|\n?)*)/gm,
      (_, header, sep, body) => {
        const headers = header.split("|").filter((c,i,a) => i > 0 && i < a.length-1).map(c => `<th>${c.trim()}</th>`).join("");
        const rows = body.trim().split("\n").map(row => {
          const cells = row.split("|").filter((c,i,a) => i > 0 && i < a.length-1).map(c => `<td>${c.trim()}</td>`).join("");
          return `<tr>${cells}</tr>`;
        }).join("");
        return `<table><thead><tr>${headers}</tr></thead><tbody>${rows}</tbody></table>`;
      }
    )
    .replace(/^- (.+)$/gm, '<li>$1</li>')
    .replace(/(<li>.*<\/li>\n?)+/g, m => `<ul>${m}</ul>`)
    .replace(/\n\n/g, '</p><p>')
    .replace(/\n/g, '<br>');
  return `<p>${html}</p>`;
}

// ══════════════════════════════════════════════════════════════
// MODULE 2
// ══════════════════════════════════════════════════════════════

let m2CurrentXlsxUrl = null;

async function loadM2UnitOps() {
  try {
    const res = await fetch("/api/m2/unit-operations");
    const data = await res.json();
    const sel = document.getElementById("m2-unit-op");
    if (!sel) return;
    sel.innerHTML = data.unit_operations
      .map(uo => `<option value="${uo.unit_op}">${uo.equipment_name} (${uo.unit_op})</option>`)
      .join("");
  } catch (e) {
    const sel = document.getElementById("m2-unit-op");
    if (sel) sel.innerHTML = '<option value="Production Bioreactor">Production Bioreactor, 2000 L (Production Bioreactor)</option>';
  }
}

async function runGapAnalysis() {
  const unitOp = document.getElementById("m2-unit-op").value;
  if (!unitOp) { showM2Error("Please select a unit operation."); return; }

  setM2Loading(true);
  hideM2Error();
  document.getElementById("m2-results").classList.add("hidden");

  const formData = new FormData();
  formData.append("unit_op", unitOp);

  try {
    const res = await fetch("/api/m2/run", { method: "POST", body: formData });
    const data = await res.json();
    if (!res.ok) { showM2Error(data.detail || "Analysis failed."); return; }

    m2CurrentXlsxUrl = data.download_url;
    renderGapResults(data);

  } catch (e) {
    showM2Error("Network error: " + e.message);
  } finally {
    setM2Loading(false);
  }
}

function renderGapResults(data) {
  document.getElementById("m2-output-unit-op").textContent = (data.ttp_equipment_name || data.unit_op);

  const banner = document.getElementById("m2-banner");
  const hasCrit = data.summary.critical > 0;
  const hasMaj  = data.summary.major > 0;
  const bannerClass = hasCrit ? "banner-red" : hasMaj ? "banner-yellow" : "banner-green";
  banner.className = "gap-banner " + bannerClass;
  banner.innerHTML = `
    <strong>${data.overall_status}</strong>
    <span class="banner-meta">
      Qualification: ${data.qualification_status} &nbsp;|&nbsp;
      Last qualified: ${data.last_qualified_date}
    </span>`;

  // Equipment mapping card
  const mapCard = document.getElementById("m2-equipment-mapping");
  if (mapCard) {
    mapCard.innerHTML = `
      <div class="equip-map-card">
        <div class="equip-map-side">
          <div class="equip-map-label">TTP Process Requirement</div>
          <div class="equip-map-name">${data.ttp_equipment_name || data.unit_op}</div>
          <div class="equip-map-sub">${data.unit_op}</div>
        </div>
        <div class="equip-map-arrow">&#8594;</div>
        <div class="equip-map-side">
          <div class="equip-map-label">CDMO Equipment (OQ Qualified)</div>
          <div class="equip-map-name">${data.equipment_name || data.equipment_id}</div>
          <div class="equip-map-sub">${data.equipment_id} &nbsp;&middot;&nbsp; ${data.equipment_description}</div>
        </div>
      </div>`;
    mapCard.classList.remove("hidden");
  }

  const cards = document.getElementById("m2-summary-cards");
  cards.innerHTML = [
    { label: "Critical", count: data.summary.critical, cls: "scard-red" },
    { label: "Major",    count: data.summary.major,    cls: "scard-orange" },
    { label: "Minor",    count: data.summary.minor,    cls: "scard-blue" },
    { label: "Pass",     count: data.summary.pass,     cls: "scard-green" },
  ].map(s => `
    <div class="summary-card ${s.cls}">
      <div class="scard-count">${s.count}</div>
      <div class="scard-label">${s.label}</div>
    </div>`).join("");

  const tbody = document.getElementById("m2-gap-tbody");
  tbody.innerHTML = data.gap_results.map(gr => {
    const oqRange = (gr.oq_qualified_min != null && gr.oq_qualified_max != null)
      ? `${gr.oq_qualified_min} to ${gr.oq_qualified_max}`
      : "N/A";
    const oemRange = (gr.oem_min != null && gr.oem_max != null)
      ? `${gr.oem_min} to ${gr.oem_max}`
      : "N/A";
    const gapTypeMap = { Green: "No Gap", Yellow: "Procedural", Red: "Hardware", Undetermined: "Undetermined" };
    const gapType = gapTypeMap[gr.gap_color] || gr.gap_color;
    const gapLabel = gr.severity === "None" ? "No Gap"
      : gr.gap_color === "Undetermined" ? "Undetermined"
      : `${gr.severity} - ${gapType}`;
    const gapChipClass = { Critical: "chip-red", Major: "chip-orange", Minor: "chip-blue", None: "chip-green", Undetermined: "chip-grey" }[gr.severity] || "chip-grey";
    return `<tr>
      <td><strong>${gr.parameter}</strong><br><small style="color:#64748b">${gr.unit}</small></td>
      <td>${gr.criticality}</td>
      <td>${gr.required_range}</td>
      <td>${oqRange}</td>
      <td>${oemRange}</td>
      <td><span class="chip ${gapChipClass}">${gapLabel}</span></td>
      <td class="res-cell">${gr.resolution_path}</td>
    </tr>`;
  }).join("");

  // Feed non-passing gaps into the Module 4 "Module 2 Flags" dropdown
  const m2Flags = data.gap_results
    .filter(gr => gr.severity !== "None")
    .map(gr => {
      const label = gr.gap_color === "Undetermined" ? "Undetermined"
        : `${gr.severity} - ${({ Yellow: "Procedural", Red: "Hardware" })[gr.gap_color] || gr.gap_color}`;
      return `${gr.parameter}: ${label}`;
    });
  m4FlagStore.m2[data.unit_op] = { op: toM4UnitOp(data.unit_op), flags: m2Flags };
  renderM4FlagDropdown("m2");

  document.getElementById("m2-results").classList.remove("hidden");
  document.getElementById("m2-results").scrollIntoView({ behavior: "smooth" });
}

function downloadGapExcel() {
  if (!m2CurrentXlsxUrl) return;
  const a = document.createElement("a");
  a.href = m2CurrentXlsxUrl;
  a.download = "";
  a.click();
}

function setM2Loading(on) {
  document.getElementById("m2-spinner").classList.toggle("hidden", !on);
  document.getElementById("btn-m2-run").disabled = on;
}

function showM2Error(msg) {
  const el = document.getElementById("m2-error");
  el.textContent = msg;
  el.classList.remove("hidden");
}

function hideM2Error() {
  document.getElementById("m2-error").classList.add("hidden");
}

function toggleLegend() {
  const panel = document.getElementById("m2-legend");
  const btn = document.querySelector(".legend-toggle-btn");
  const hidden = panel.classList.toggle("hidden");
  btn.textContent = (hidden ? "ℹ What do these ratings mean?" : "ℹ Hide legend");
}

// ══════════════════════════════════════════════════════════════
// MODULE 3
// ══════════════════════════════════════════════════════════════

const FLAG_ICON = { Pass: "✓", Warning: "⚠", Fail: "✗", "Data Gap": "○", Info: "ℹ" };
const FLAG_CLASS = { Pass: "flag-pass", Warning: "flag-warn", Fail: "flag-fail", "Data Gap": "flag-gap", Info: "flag-info" };

async function runScaleUp() {
  const context   = document.getElementById("m3-context").value;
  const vol       = parseFloat(document.getElementById("m3-harvest-vol").value) || 2000;
  const titer     = parseFloat(document.getElementById("m3-harvest-titer").value) || 2.0;
  const bufTemp   = parseFloat(document.getElementById("m3-buf-temp").value) || 20;
  const protConc  = parseFloat(document.getElementById("m3-prot-conc").value) || 0;
  const prodRpm   = document.getElementById("m3-prod-rpm").value ? parseFloat(document.getElementById("m3-prod-rpm").value) : null;
  const prodVvm   = document.getElementById("m3-prod-vvm").value ? parseFloat(document.getElementById("m3-prod-vvm").value) : null;

  document.getElementById("m3-results").classList.add("hidden");
  document.getElementById("m3-error").classList.add("hidden");
  document.getElementById("m3-spinner").classList.remove("hidden");
  document.getElementById("btn-m3-run").disabled = true;

  try {
    const body = {
      context,
      harvest_volume_L: vol,
      harvest_titer_g_L: titer,
      buffer_temp_C: bufTemp,
      prot_mg_mL: protConc,
    };
    if (prodRpm !== null) body.prod_rpm = prodRpm;
    if (prodVvm !== null) body.prod_vvm = prodVvm;

    const res = await fetch("/api/m3/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Scale-up analysis failed.");

    renderScaleUpResults(data);
  } catch (e) {
    const el = document.getElementById("m3-error");
    el.textContent = e.message;
    el.classList.remove("hidden");
  } finally {
    document.getElementById("m3-spinner").classList.add("hidden");
    document.getElementById("btn-m3-run").disabled = false;
  }
}

function renderScaleUpResults(data) {
  document.getElementById("m3-context-label").textContent =
    data.context + " | " + data.harvest_volume_L + " L | " + data.harvest_titer_g_L + " g/L";

  const badge = document.getElementById("m3-overall-badge");
  badge.textContent = (FLAG_ICON[data.overall_flag] || "") + " " + data.overall_flag;
  badge.className = "flag-badge " + (FLAG_CLASS[data.overall_flag] || "");

  const summaryRow = document.getElementById("m3-summary-row");
  summaryRow.innerHTML = Object.entries(data.summary).map(([name, flag]) =>
    `<span class="summary-chip ${FLAG_CLASS[flag] || ''}">${FLAG_ICON[flag] || ''} ${name}</span>`
  ).join("");

  const unitOpsEl = document.getElementById("m3-unit-ops");
  unitOpsEl.innerHTML = "";

  const gaps = [];
  m4FlagStore.m3 = {};

  for (const [key, result] of Object.entries(data.results)) {
    if (!result) continue;
    const section = document.createElement("div");
    section.className = "unit-op-section";

    const header = document.createElement("div");
    header.className = "unit-op-header";
    header.innerHTML = `
      <span class="flag-icon ${FLAG_CLASS[result.overall_flag] || ''}">${FLAG_ICON[result.overall_flag] || ''}</span>
      <h3>${result.unit_op}</h3>
      <span class="context-badge">${result.context}</span>
    `;
    section.appendChild(header);

    const components = [];
    for (const field of ["impeller","sparger","heat_transfer","vessel_shell","sensors",
                          "column_sizing","pressure_drop","skid_piping","bed_height",
                          "mixer_acid","hold_vessel","compliance",
                          "membrane","hydraulics","pumps","feed_channel"]) {
      if (result[field]) components.push(result[field]);
    }
    for (const c of components) {
      section.appendChild(renderComponent(c, gaps));
    }

    // Feed Warning / Fail / Data Gap components into the Module 4 "Module 3 Flags" dropdown
    const m3Flags = components
      .filter(c => ["Fail", "Warning", "Data Gap"].includes(c.flag))
      .map(c => `${c.component_name}: ${c.flag}`);
    const m3Name = result.unit_op || key;
    m4FlagStore.m3[m3Name] = { op: toM4UnitOp(m3Name), flags: m3Flags };

    unitOpsEl.appendChild(section);
  }
  renderM4FlagDropdown("m3");

  if (gaps.length > 0) {
    const gapsList = document.getElementById("m3-gaps-list");
    gapsList.innerHTML = gaps.map(g => `<li><strong>${g.component}</strong>: ${g.text}</li>`).join("");
    document.getElementById("m3-data-gaps").classList.remove("hidden");
  } else {
    document.getElementById("m3-data-gaps").classList.add("hidden");
  }

  document.getElementById("m3-results").classList.remove("hidden");
  document.getElementById("m3-results").scrollIntoView({ behavior: "smooth" });
}

function renderComponent(c, gaps) {
  const div = document.createElement("div");
  div.className = "component-row";
  div.innerHTML = `
    <span class="comp-flag ${FLAG_CLASS[c.flag] || ''}" title="${c.flag}">${FLAG_ICON[c.flag] || c.flag}</span>
    <div class="comp-body">
      <div class="comp-name"><span class="method-tag">${c.method}</span> ${c.component_name}</div>
      <div class="comp-note">${c.note || ""}</div>
    </div>
  `;
  if (c.data_gap_description) {
    gaps.push({ component: c.component_name, text: c.data_gap_description });
  }
  return div;
}

// ── Module 4 - Deviation & CAPA Analysis ─────────────────────

// Flags captured from the latest Module 2 / Module 3 runs in this browser session.
// Shape: { m2: { sourceUnitOp: { op: m4UnitOpKey, flags: [..] } }, m3: { ... } }
const m4FlagStore = { m2: {}, m3: {} };

// Map Module 2 / Module 3 unit-op names onto Module 4's unit-op keys.
function toM4UnitOp(name) {
  const n = (name || "").toLowerCase();
  if (/viral/.test(n)) return "viral_inactivation";
  if (/chrom|protein a/.test(n)) return "chromatography";
  if (/tff|uf\/df|ultrafiltration|diafiltration/.test(n)) return "tff";
  return "bioreactor";
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, ch => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);
}

function updateM4FlagSummary(which) {
  const box = document.getElementById("m4-" + which + "-flags");
  const all = box.querySelectorAll("input[type=checkbox]");
  const checked = box.querySelectorAll("input[type=checkbox]:checked");
  const label = which === "m2" ? "Module 2" : "Module 3";
  box.querySelector("summary").textContent = all.length === 0
    ? `No ${label} flags yet`
    : `${checked.length} of ${all.length} flags selected`;
}

function renderM4FlagDropdown(which) {
  const box = document.getElementById("m4-" + which + "-flags");
  if (!box) return;
  const panel = box.querySelector(".flag-dropdown-panel");
  const groups = Object.entries(m4FlagStore[which]).filter(([, g]) => g.flags.length);
  if (groups.length === 0) {
    const runHint = which === "m2" ? "Run Module 2 Gap Analysis" : "Run Module 3 Scale-Up Analysis";
    const store = m4FlagStore[which];
    panel.innerHTML = Object.keys(store).length
      ? `<div class="flag-empty">No gaps or warnings found in the last run.</div>`
      : `<div class="flag-empty">${runHint} to populate this list.</div>`;
  } else {
    panel.innerHTML = groups.map(([src, g]) => `
      <div class="flag-group-title">${escapeHtml(src)} &rarr; ${escapeHtml(g.op.replace(/_/g, " "))}</div>
      ${g.flags.map(f => `
        <label class="flag-option">
          <input type="checkbox" checked data-op="${escapeHtml(g.op)}" value="${escapeHtml(src + " - " + f)}" />
          <span>${escapeHtml(f)}</span>
        </label>`).join("")}
    `).join("");
    panel.querySelectorAll("input").forEach(cb => cb.addEventListener("change", () => updateM4FlagSummary(which)));
  }
  updateM4FlagSummary(which);
}

function collectM4Flags(which) {
  const out = {};
  document.querySelectorAll("#m4-" + which + "-flags input[type=checkbox]:checked").forEach(cb => {
    (out[cb.dataset.op] = out[cb.dataset.op] || []).push(cb.value);
  });
  return JSON.stringify(out);
}

// Close a flag dropdown when clicking outside it
document.addEventListener("click", e => {
  document.querySelectorAll(".flag-dropdown[open]").forEach(d => { if (!d.contains(e.target)) d.removeAttribute("open"); });
});

async function runCAPAAnalysis() {
  const fei      = document.getElementById("m4-fei").value.trim();
  const siteName = document.getElementById("m4-site-name").value.trim();
  const m2Flags  = collectM4Flags("m2");
  const m3Flags  = collectM4Flags("m3");

  if (!fei) {
    document.getElementById("m4-error").textContent = "Please enter a FEI number.";
    document.getElementById("m4-error").classList.remove("hidden");
    return;
  }

  document.getElementById("m4-results").classList.add("hidden");
  document.getElementById("m4-error").classList.add("hidden");
  document.getElementById("m4-spinner").classList.remove("hidden");
  document.getElementById("btn-m4-run").disabled = true;

  try {
    const formData = new FormData();
    formData.append("fei_number", fei);
    formData.append("site_name", siteName);
    formData.append("module2_flags", m2Flags);
    formData.append("module3_flags", m3Flags);

    const res = await fetch("/api/m4/run", { method: "POST", body: formData });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Analysis failed.");

    renderCAPAResults(data);
  } catch (e) {
    document.getElementById("m4-error").textContent = e.message;
    document.getElementById("m4-error").classList.remove("hidden");
  } finally {
    document.getElementById("m4-spinner").classList.add("hidden");
    document.getElementById("btn-m4-run").disabled = false;
  }
}

function renderCAPAResults(data) {
  document.getElementById("m4-site-label").textContent =
    data.site_name + " (FEI: " + data.fei_number + ")";

  const dl = document.getElementById("m4-download-link");
  dl.href = data.download_url;
  dl.download = data.xlsx_filename;

  const rs = data.risk_summary;
  const tierClass = { High: "flag-fail", Medium: "flag-warn", Low: "flag-pass" };
  document.getElementById("m4-risk-summary").innerHTML =
    `<span class="summary-chip flag-fail">&#9650; High: ${rs.high}</span>` +
    `<span class="summary-chip flag-warn">&#9650; Medium: ${rs.medium}</span>` +
    `<span class="summary-chip flag-pass">&#9650; Low: ${rs.low}</span>` +
    `<span class="summary-chip">CAPA entries: ${rs.total_capas}</span>`;

  const insp = data.inspection_summary;
  if (insp) {
    const block = document.getElementById("m4-inspection-block");
    block.classList.remove("hidden");
    document.getElementById("m4-inspection-info").innerHTML = `
      <span class="comp-flag flag-info">&#9432;</span>
      <div class="comp-body">
        <div class="comp-name">${insp.site_name} - ${insp.country}</div>
        <div class="comp-note">
          Inspections: ${insp.total_inspections} &nbsp;|&nbsp;
          NAI: ${insp.nai} &nbsp; VAI: ${insp.vai} &nbsp; OAI: ${insp.oai} &nbsp;|&nbsp;
          Last: ${insp.last_inspection_date} &nbsp;|&nbsp;
          Health score: ${insp.site_health_score}/100
        </div>
      </div>`;
  }

  const risksEl = document.getElementById("m4-unit-op-risks");
  risksEl.innerHTML = "";
  for (const r of data.unit_op_risks) {
    const cls = tierClass[r.risk_tier] || "";
    const div = document.createElement("div");
    div.className = "component-row";
    div.innerHTML = `
      <span class="comp-flag ${cls}">${r.risk_tier[0]}</span>
      <div class="comp-body">
        <div class="comp-name">
          <span class="method-tag">${r.risk_tier}</span>
          ${r.unit_op.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase())}
          &nbsp;-&nbsp; score: ${r.risk_score}
        </div>
        <div class="comp-note">
          Industry citations: ${r.industry_citation_count} &nbsp;|&nbsp;
          Site citations: ${r.site_citation_count} &nbsp;|&nbsp;
          Module flags: ${r.module_flags.length}
          ${r.top_cfr_clauses.length ? " &nbsp;|&nbsp; Top CFR: " + r.top_cfr_clauses.slice(0,3).join(", ") : ""}
        </div>
      </div>`;
    risksEl.appendChild(div);
  }

  document.getElementById("m4-capa-count").textContent =
    "(" + data.capa_register.length + " entries - full register in Excel download)";
  const capaEl = document.getElementById("m4-capa-list");
  capaEl.innerHTML = "";
  for (const c of data.capa_register.slice(0, 10)) {
    const cls = tierClass[c.risk_tier] || "";
    const div = document.createElement("div");
    div.className = "component-row";
    div.innerHTML = `
      <span class="comp-flag ${cls}">${c.risk_tier[0]}</span>
      <div class="comp-body">
        <div class="comp-name">
          <span class="method-tag">${c.unit_op.replace(/_/g," ")}</span>
          ${c.cfr_number} - ${c.cfr_description || c.category}
        </div>
        <div class="comp-note"><strong>Root cause:</strong> ${c.root_cause_theme}</div>
        <div class="comp-note"><strong>Corrective:</strong> ${c.corrective_action}</div>
      </div>`;
    capaEl.appendChild(div);
  }
  if (data.capa_register.length > 10) {
    const more = document.createElement("p");
    more.className = "hint";
    more.textContent = `+ ${data.capa_register.length - 10} more entries in the Excel download.`;
    capaEl.appendChild(more);
  }

  document.getElementById("m4-results").classList.remove("hidden");
  document.getElementById("m4-results").scrollIntoView({ behavior: "smooth" });
}

// Init
loadUnitOps();
loadM2UnitOps();
renderM4FlagDropdown("m2");
renderM4FlagDropdown("m3");
