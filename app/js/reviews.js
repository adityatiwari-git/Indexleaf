// HTML builders for Indexleaf's systematic review workspace (all untrusted text goes through esc()).
import { esc, button, icon, headline, blank, options, citationLinks } from "./ui.js"
import {
  EVIDENCE_COLUMNS, EXCLUSION_REASONS, PRISMA_ATTRIBUTION,
  computeFlow, partialSearch, findReviewDuplicates, prismaFlowSvg, prismaFlowText, reviewAnalytics,
  screeningQueue, isIncludedReport, DUPLICATE_BATCH
} from "./review-model.js"
import { hasReports } from "./plans.js"

const fmtTime = iso => {
  if (!iso) return "Not saved yet"
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? String(iso).slice(0, 19)
    : d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })
}

export function nextAction(review, flow = computeFlow(review), dupCount = findReviewDuplicates(review).length) {
  if (!review.records.length) {
    return { tab: "searches", label: "Add search or papers", detail: "Log a database search, import citations, or add papers from your library." }
  }
  if (dupCount > 0) {
    return { tab: "searches", label: `Review ${dupCount} ${dupCount === 1 ? "duplicate" : "duplicates"}`, detail: "Confirm or keep duplicate pairs before screening." }
  }
  const taLeft = flow.taPending + flow.taUnsure
  if (taLeft > 0) {
    return { tab: "screening", stage: "ta", label: `Screen ${taLeft} ${taLeft === 1 ? "record" : "records"}`, detail: "Decide Include, Exclude, or Unsure on title and abstract." }
  }
  if (flow.reportsRetrievalPending > 0) {
    return { tab: "screening", stage: "ft", label: `Track ${flow.reportsRetrievalPending} ${flow.reportsRetrievalPending === 1 ? "report" : "reports"}`, detail: "Mark full-text reports as retrieved or unavailable." }
  }
  const ftLeft = flow.ftPending + flow.ftUnsure
  if (ftLeft > 0) {
    return { tab: "screening", stage: "ft", label: `Assess ${ftLeft} full ${ftLeft === 1 ? "text" : "texts"}`, detail: "Complete full-text eligibility with a primary exclusion reason." }
  }
  if (flow.flaggedCount) {
    return { tab: "screening", stage: "ta", filter: "flagged", label: "Recheck flagged decisions",
      detail: "Revisit decisions affected by changes to the criteria." }
  }
  const rem = flow.ids.includedReports.filter(id => !review.evidence?.[id]).length
  if (rem > 0) {
    return { tab: "evidence", label: `Extract evidence (${rem} left)`, detail: "Record design, sample, method, findings, and source locations." }
  }
  return { tab: "report", label: "Open flow & report", detail: "Review PRISMA counts, descriptive charts, and exports." }
}

export function reviewsListPage(state) {
  const { email, reviewsList = [] } = state
  if (!email) {
    return headline("Reviews", "", "") +
      `<div class="rev-panel rev-next">
        <h2>Structured literature reviews</h2>
        <p>Plan a review question and criteria, log searches, remove duplicates with provenance, screen in two stages, extract evidence, and export a PRISMA 2020 flow diagram.</p>
        <div class="row" style="flex-wrap:wrap;gap:10px">
          <a class="btn primary" href="/register/">Create free account</a>
          <a class="btn outline" href="/login/">Log in</a>
          ${button("load-demo-guest", "Preview example review", "BookOpen", "light")}
        </div>
        <small style="margin-top:10px">Free accounts include the complete individual review workflow and CSV/JSON/SVG exports. Pro and Researcher include consolidated printable review reports.</small>
      </div>`
  }
  const hasExample = reviewsList.some(r => r.isExample)
  const actions = `<div class="compare-actions">
    ${button("rev-restore-open", "Restore backup", "Upload", "outline")}
    ${button("rev-demo", hasExample ? "Open example" : "Load example review", "BookOpen", "outline")}
    ${button("rev-new-open", "New review", "Plus", "primary")}
  </div>`
  if (!reviewsList.length) {
    return headline("Reviews", 0, actions) +
      blank("Start your first review",
        "Keep reviews separate from quick side-by-side comparisons. Start blank, from a collection, or load the fictional reading-reminders demo.",
        `<div class="row" style="flex-wrap:wrap;justify-content:center;gap:10px">
          ${button("rev-new-open", "New review", "Plus", "primary")}
          ${button("rev-demo", "Load example review", "BookOpen", "outline")}
        </div>`, "ListChecks")
  }
  const cards = reviewsList.map(r => {
    const f = r.flow || {}
    return `<article class="rev-card">
      <div class="between" style="align-items:start;gap:8px">
        <div class="row" style="gap:6px;flex-wrap:wrap">
          ${r.isExample ? `<span class="rev-badge demo">Fictional demo</span>` : ""}
          ${f.isDraft ? `<span class="rev-badge draft">Draft</span>` : `<span class="rev-badge">Complete</span>`}
        </div>
        <small>${esc(fmtTime(r.updatedAt))}</small>
      </div>
      <h2>${esc(r.title)}</h2>
      <p>${esc(r.question || "No research question entered yet.")}</p>
      <div class="rev-stats">
        <span><b>${f.identified ?? 0}</b> records</span>
        <span><b>${f.taPending ?? 0}</b> T/A pending</span>
        <span><b>${f.includedReports ?? 0}</b> reports</span>
        <span><b>${f.includedStudies ?? 0}</b> studies</span>
      </div>
      <div class="rev-card-actions">
        ${button("rev-open", "Open review", "BookOpen", "primary", r.id)}
        ${r.isExample
          ? button("rev-demo-reset", "Reset", "RotateCcw", "light", r.id)
          : button("rev-delete-ask", "Delete", "Trash2", "light danger", r.id)}
      </div>
    </article>`
  }).join("")
  return headline("Reviews", reviewsList.length, actions) +
    `<p class="sub">Saved comparisons live under <b>Saved projects</b>. Reviews track search logs, two-stage screening, study links, evidence extraction, and PRISMA 2020 counts.</p>
    <div class="rev-list">${cards}</div>`
}

export function newReviewDialog(collections = [], selectedCount = 0) {
  return `<form id="rev-new-form" class="rev-form">
    <label>Review title<input name="title" maxlength="300" required autofocus placeholder="e.g. Reading reminders in university libraries"></label>
    <label>Research question<textarea name="question" rows="2" placeholder="What specific question is this review answering?"></textarea></label>
    <label>Start with papers
      <select name="seed">
        <option value="empty">Empty review (add searches or papers later)</option>
        ${selectedCount ? `<option value="selected" selected>Currently selected library papers (${selectedCount})</option>` : ""}
        ${collections.map(c => `<option value="folder:${esc(c)}">Collection: ${esc(c)}</option>`).join("")}
      </select>
    </label>
    <small>Reusing library papers inside a review does not use extra paper slots, and removing them from a review never deletes the originals.</small>
    <div class="form-buttons">${button("close", "Cancel", "", "light")}<button class="btn primary">Create review</button></div>
  </form>`
}

function savePill(status, updatedAt) {
  if (status === "saving") return `<span class="rev-save saving" role="status">Saving…</span>`
  if (status === "error") return `<span class="rev-save error" role="alert">Not saved · ${button("rev-retry-save", "Retry", "RotateCcw", "light")}</span>`
  if (status === "dirty") return `<span class="rev-save saving" role="status">Unsaved changes</span>`
  return `<span class="rev-save saved" role="status">Saved · ${esc(fmtTime(updatedAt))}</span>`
}

export function reviewWorkspacePage(state) {
  const rv = state.review
  if (!rv) return reviewsListPage(state)
  const flow = computeFlow(rv)
  const tab = state.revTab || "overview"

  const conflictBanner = state.revConflict
    ? `<div class="rev-banner conflict" role="alert">
        <span><b>Conflict detected:</b> Another tab saved a newer version of this review. Your unsaved edits are still here.</span>
        <div class="row">
          ${button("rev-copy-unsaved", "Copy my JSON", "Download", "outline")}
          ${button("rev-reload-one", "Reload latest", "RotateCcw", "primary")}
        </div>
      </div>` : ""

  const demoBanner = rv.isExample
    ? `<div class="rev-banner demo">
        <span><b>Fictional example review:</b> Separate from your personal papers. Changes here are for learning and can be reset anytime.</span>
        <div class="row">${state.email ? button("rev-demo-reset", "Reset example", "RotateCcw", "outline", rv.id) : ""}</div>
      </div>` : ""

  const guestBanner = !state.email
    ? `<div class="rev-banner">
        <span>Preview mode (guest): changes stay in this tab only. Sign in with a free account to save reviews permanently.</span>
        <a class="btn primary" href="/register/">Create free account</a>
      </div>` : ""

  const tabs = [
    ["overview", "Overview", ""],
    ["searches", "Search log", rv.searches.length],
    ["screening", "Screening", flow.taPending + flow.taUnsure + flow.reportsRetrievalPending + flow.ftPending + flow.ftUnsure],
    ["evidence", "Evidence", flow.includedReports],
    ["report", "Report", flow.isDraft ? "Draft" : ""]
  ].map(([key, label, count]) =>
    `<button class="rev-tab ${tab === key ? "active" : ""}" data-do="rev-tab" data-id="${key}" role="tab" aria-selected="${tab === key}">
      ${esc(label)}${count !== "" && count !== 0 ? `<span class="count">${esc(count)}</span>` : ""}
    </button>`).join("")

  let body = ""
  if (tab === "overview") body = overviewTab(rv, flow, nextAction(rv, flow))
  else if (tab === "searches") body = searchesTab(rv, flow, findReviewDuplicates(rv), state)
  else if (tab === "screening") body = screeningTab(rv, flow, state)
  else if (tab === "evidence") body = evidenceTab(rv, state)
  else body = reportTab(rv, flow, state)

  return `<div class="rev-shell">
    <div class="rev-crumb">
      <button data-do="nav" data-id="all">← Library</button><span>/</span>
      <button data-do="rev-back">Reviews</button><span>/</span>
      <span class="cut">${esc(rv.title)}</span>
    </div>
    <div class="between" style="flex-wrap:wrap;gap:12px">
      <h1 style="font-size:clamp(1.65rem,2.4vw,2.2rem)">${esc(rv.title)}</h1>
      <div class="row" style="flex-wrap:wrap;gap:8px">
        ${rv.isExample ? `<span class="rev-badge demo">Fictional</span>` : ""}
        ${flow.isDraft ? `<span class="rev-badge draft">Draft</span>` : ""}
        ${savePill(state.revSaveStatus, rv.updatedAt)}
      </div>
    </div>
    <div class="rev-meta">
      <span>${flow.identified} identified</span>
      <span>${flow.screenedTotal} screened queue</span>
      <span>${flow.includedReports} included ${flow.includedReports === 1 ? "report" : "reports"}</span>
      <span>${flow.includedStudies} distinct ${flow.includedStudies === 1 ? "study" : "studies"}</span>
      ${flow.flaggedCount ? `<span class="rev-badge warn">${flow.flaggedCount} flagged to re-check</span>` : ""}
    </div>
    ${conflictBanner}${demoBanner}${guestBanner}
    <nav class="rev-tabs" role="tablist" aria-label="Review steps">${tabs}</nav>
    ${body}
  </div>`
}

function overviewTab(rv, flow, next) {
  const s = rv.structured || {}
  const criteriaLog = (rv.criteriaHistory || []).slice(-5).reverse()
  return `<div class="rev-grid">
    <section class="rev-panel">
      <h2>Review setup &amp; criteria</h2>
      <form id="rev-setup-form" class="rev-form">
        <label>Title<input name="title" maxlength="300" required value="${esc(rv.title)}"></label>
        <label>Question format
          <select name="questionMode" id="rev-q-mode">
            <option value="plain" ${rv.questionMode !== "structured" ? "selected" : ""}>Plain text</option>
            <option value="structured" ${rv.questionMode === "structured" ? "selected" : ""}>Structured (PICO)</option>
          </select>
        </label>
        <label>Research question<textarea name="question" rows="2">${esc(rv.question)}</textarea></label>
        <div class="rev-two" id="rev-pico" ${rv.questionMode === "structured" ? "" : "hidden"}>
          <label>Population / setting<input name="pico_population" value="${esc(s.population)}"></label>
          <label>Intervention / exposure<input name="pico_intervention" value="${esc(s.intervention)}"></label>
          <label>Comparator<input name="pico_comparator" value="${esc(s.comparator)}"></label>
          <label>Outcome<input name="pico_outcome" value="${esc(s.outcome)}"></label>
        </div>
        <div class="rev-two">
          <label>Date range<input name="dateRange" placeholder="e.g. 2018–2026" value="${esc(rv.dateRange)}"></label>
          <label>Scope<input name="scope" value="${esc(rv.scope)}"></label>
        </div>
        <label>Objectives<textarea name="objectives" rows="2">${esc(rv.objectives)}</textarea></label>
        <div class="rev-two">
          <label>Inclusion criteria<textarea name="inclusion" rows="3">${esc(rv.inclusion)}</textarea></label>
          <label>Exclusion criteria<textarea name="exclusion" rows="3">${esc(rv.exclusion)}</textarea></label>
        </div>
        <label>Reviewer notes<textarea name="notes" rows="2">${esc(rv.notes)}</textarea></label>
        <div class="between" style="flex-wrap:wrap;gap:10px">
          <small>Changing criteria records a timestamp and flags existing decisions for review.</small>
          <div class="row">
            <button type="reset" class="btn light">Reset changes</button>
            <button class="btn primary">Save setup</button>
          </div>
        </div>
      </form>
      ${criteriaLog.length ? `<div class="scr-hist"><h3>Criteria change history</h3>
        <ul style="padding:0;margin:6px 0 0">${criteriaLog.map(c =>
          `<li><b>${esc(fmtTime(c.at))}</b> · Updated ${esc((c.fields || []).join(", "))}</li>`).join("")}</ul>
      </div>` : ""}
    </section>
    <aside>
      <section class="rev-panel rev-next">
        <h2>Next step</h2>
        <div class="rev-kpis">
          <div class="rev-kpi"><b>${flow.taPending + flow.taUnsure}</b><span>T/A pending</span></div>
          <div class="rev-kpi"><b>${flow.reportsRetrievalPending + flow.ftPending + flow.ftUnsure}</b><span>Full-text pending</span></div>
          <div class="rev-kpi"><b>${flow.includedReports}</b><span>Reports included</span></div>
          <div class="rev-kpi"><b>${flow.includedStudies}</b><span>Distinct studies</span></div>
        </div>
        <p>${esc(next.detail)}</p>
        ${next.stage
          ? button("rev-jump", next.label, "BookOpen", "primary", `screening|${next.stage}|${next.filter || "pending"}`)
          : button("rev-tab", next.label, "BookOpen", "primary", next.tab)}
      </section>
      <section class="rev-panel">
        <h2>Quick actions</h2>
        <div style="display:grid;gap:8px">
          ${button("rev-tab", "Go to Search log", "Search", "outline", "searches")}
          ${button("rev-export-json", "Export review backup", "Download", "outline")}
          ${rv.isExample ? "" : button("rev-delete-ask", "Delete this review", "Trash2", "light danger", rv.id)}
        </div>
        <small style="margin-top:8px">Deleting a review never deletes papers from your main Library.</small>
      </section>
    </aside>
  </div>`
}

function searchesTab(rv, flow, dups, state) {
  const searchRows = rv.searches.map(s => `<tr>
    <td><b>${esc(s.source)}</b><br><small>${esc(s.importMethod)}</small></td>
    <td>${esc(s.query || "—")}${s.filters ? `<br><small>Filters: ${esc(s.filters)}</small>` : ""}${s.notes ? `<br><small>${esc(s.notes)}</small>` : ""}</td>
    <td>${esc(fmtTime(s.at))}</td>
    <td>${s.totalFound !== null && s.totalFound !== undefined ? esc(s.totalFound) : "Unknown"}</td>
    <td>${s.displayedCount !== null && s.displayedCount !== undefined ? esc(s.displayedCount) : "Unknown"}</td>
    <td>${esc(s.importedCount)}</td>
    <td>${partialSearch(s) ? `<span class="rev-badge draft">Partial / unknown</span>` : `<span class="rev-badge">Complete</span>`}</td>
  </tr>`).join("")

  const dupRecords = rv.records.filter(r => r.duplicateOf)
  const dupCards = dups.map(pair => `<div class="rev-dup">
    <div class="between" style="flex-wrap:wrap;gap:8px">
      <div class="row" style="gap:6px;flex-wrap:wrap">
        <span class="rev-badge ${pair.conclusive ? "demo" : "draft"}">${pair.conclusive ? "ID match" : "Confirm suggestion"}</span>
        <b>${esc(pair.reasons.join(" · "))}</b>
      </div>
      <div class="row" style="gap:8px;flex-wrap:wrap">
        ${button("rev-dup-dismiss", "Keep both", "Check", "outline", pair.id)}
        ${button("rev-dup-confirm", "Mark duplicate", "CopyCheck", "primary", `${pair.keep.id}|${pair.duplicate.id}|${pair.reasons[0]}`)}
      </div>
    </div>
    <div class="rev-dup-grid">
      <div class="rev-dup-side"><b>Keep:</b> ${esc(pair.keep.title)}<small>${esc([pair.keep.authors, pair.keep.year, pair.keep.source].filter(Boolean).join(" · "))}</small><small>${esc(pair.keep.doi || pair.keep.pmid || pair.keep.openalex || "No ID")}</small></div>
      <div class="rev-dup-side"><b>Duplicate:</b> ${esc(pair.duplicate.title)}<small>${esc([pair.duplicate.authors, pair.duplicate.year, pair.duplicate.source].filter(Boolean).join(" · "))}</small><small>${esc(pair.duplicate.doi || pair.duplicate.pmid || pair.duplicate.openalex || "No ID")}</small></div>
    </div>
  </div>`).join("")

  return `<section class="rev-panel">
    <div class="between" style="flex-wrap:wrap;gap:10px;margin-bottom:12px">
      <div><h2>Search runs (${rv.searches.length})</h2><small>Provider totals, displayed results, imported records, and unique references stay separate. Coverage is complete when all results were displayed and imported.</small></div>
      <div class="row" style="flex-wrap:wrap;gap:8px">
        ${state.email ? button("rev-find-online", "Find papers online", "Search", "outline") : ""}
        ${button("rev-add-library-open", "Add from library", "LibraryBig", "outline")}
        <label class="btn outline attach">${icon("Upload")}Import file
          <input type="file" id="rev-import-file" accept=".ris,.nbib,.bib,.bibtex,.csv,.tsv,.txt">
        </label>
        ${button("rev-add-search-open", "Log manual search", "Plus", "primary")}
      </div>
    </div>
    ${rv.searches.length ? `<div class="rev-scroll"><table class="rev-table">
      <thead><tr><th>Source</th><th>Query &amp; filters</th><th>Date</th><th>Provider total</th><th>Displayed</th><th>Imported</th><th>Coverage</th></tr></thead>
      <tbody>${searchRows}</tbody>
    </table></div>` : `<p>No search runs logged yet. Import a citation file, search online, or add papers from your library.</p>`}
    <p class="sub" style="margin:12px 0 0">Identified records: <b>${flow.identified}</b> · Duplicates removed: <b>${flow.duplicatesRemoved}</b> · Other removals: <b>${flow.otherRemoved}</b> · Unique screening queue: <b>${flow.screenedTotal}</b></p>
  </section>

  <section class="rev-panel">
    <div class="between" style="flex-wrap:wrap;gap:10px;margin-bottom:12px">
      <h2>Duplicate review (${dups.length}${dups.length >= DUPLICATE_BATCH ? "+ in batches" : " pending"})</h2>
      ${dups.length ? "" : `<span class="rev-badge">No pending pairs</span>`}
    </div>
    <p style="margin-bottom:12px">Removing a duplicate inside a review keeps source provenance and <b>never</b> deletes the original paper from your Library.</p>
    ${dups.length >= DUPLICATE_BATCH ? `<p>Showing the first ${DUPLICATE_BATCH} pairs. More appear as you decide.</p>` : ""}
    ${dupCards || `<p>No unreviewed duplicate candidates found.</p>`}
    ${dupRecords.length ? `<details style="margin-top:14px"><summary>Confirmed duplicates (${dupRecords.length}) — click to review or undo</summary>
      <div class="rev-scroll" style="margin-top:10px"><table class="rev-table">
        <thead><tr><th>Removed duplicate</th><th>Reason</th><th>Action</th></tr></thead>
        <tbody>${dupRecords.map(r => `<tr>
          <td>${esc(r.title)}<br><small>${esc(r.source)} · ${esc(r.doi || r.pmid || r.openalex || "No ID")}</small></td>
          <td>${esc(r.duplicateReason || "Confirmed")}</td>
          <td>${button("rev-dup-undo", "Undo", "Undo2", "outline", r.id)}</td>
        </tr>`).join("")}</tbody>
      </table></div>
    </details>` : ""}
  </section>`
}

function screeningTab(rv, flow, state) {
  const stage = state.revStage || "ta"
  const filter = state.revFilter || "pending"
  const baseQueue = rv.records.filter(r => !r.duplicateOf && !r.otherRemoved)
    .filter(r => stage === "ta" ? true : r.taDecision === "include")

  const filtered = screeningQueue(rv, stage, filter)

  const activeIdx = Math.min(Math.max(0, state.revQueueIdx || 0), Math.max(0, filtered.length - 1))
  const rec = filtered[activeIdx]
  const canUndo = rv.decisionHistory.some(h => !h.undone && (h.stage === "ta" || h.stage === "ft" || h.stage === "retrieval"))
  const libPaper = rec?.paperId ? state.papers.find(p => p.id === rec.paperId) : null

  const bar = `<div class="scr-bar">
    <div class="scr-stages" role="tablist" aria-label="Screening stage">
      <button class="${stage === "ta" ? "active" : ""}" data-do="rev-stage" data-id="ta">1. Title &amp; abstract (${flow.taPending + flow.taUnsure} left)</button>
      <button class="${stage === "ft" ? "active" : ""}" data-do="rev-stage" data-id="ft">2. Full-text eligibility (${flow.reportsRetrievalPending + flow.ftPending + flow.ftUnsure} left)</button>
    </div>
    <div class="row" style="flex-wrap:wrap;gap:8px">
      <select id="rev-filter" aria-label="Filter screening queue" class="sort" style="height:36px;padding:0 28px 0 12px">
        ${options(stage === "ta" ? ["pending", "include", "exclude", "unsure", "flagged", "all"] : ["pending", "include", "exclude", "unsure", "unavailable", "flagged", "all"], filter)}
      </select>
      ${canUndo ? button("rev-undo", "Undo", "Undo2", "outline") : ""}
    </div>
  </div>`

  if (!rec) {
    return bar + `<div class="rev-panel">${blank(
      baseQueue.length ? "Queue clear for this filter" : (stage === "ta" ? "No records to screen" : "No records advanced to full text"),
      baseQueue.length ? "Switch the filter to review decided records, or continue to the next step."
        : (stage === "ta" ? "Add records in Search log first." : "Include records at Title & abstract screening to advance them here."),
      stage === "ta" && flow.reportsSought > 0
        ? button("rev-stage", "Go to full-text eligibility", "BookOpen", "primary", "ft")
        : (flow.includedReports > 0 ? button("rev-tab", "Extract evidence", "Table2", "primary", "evidence") : "")
    )}</div>`
  }

  const currentDecision = stage === "ta" ? rec.taDecision : rec.ftDecision
  const currentNote = stage === "ta" ? rec.screenNotes : rec.ftNote
  const excluding = stage === "ft" && state.revExcludeOpen === rec.id
  const pdfBtn = libPaper?.pdf ? button("pdf", "Open PDF", "FileText", "outline", libPaper.id)
    : (libPaper?.pages?.length ? button("text", "Read extracted text", "ScanText", "outline", libPaper.id) : "")

  const ftControls = stage === "ft" ? `<div class="row" style="flex-wrap:wrap;gap:8px;margin-top:12px">
    <small style="font-weight:600;color:var(--text)">Report retrieval:</small>
    ${["sought", "retrieved", "unavailable"].map(st =>
      `<button class="btn ${rec.retrievalStatus === st ? "soft" : "outline"}" style="height:32px;font-size:.83rem;padding:0 10px" data-do="rev-retrieval" data-id="${esc(rec.id)}|${st}">${st[0].toUpperCase() + st.slice(1)}</button>`).join("")}
  </div>` : ""

  const reasonBox = excluding
    ? `<form id="rev-ft-exclude-form" data-id="${esc(rec.id)}" class="scr-reason-box rev-form">
        <label>Primary exclusion reason (required)
          <select name="reason" required>
            <option value="">Choose a reason…</option>
            ${options(EXCLUSION_REASONS, rec.ftReason)}
          </select>
        </label>
        <label>Note (required if Other)<textarea name="note" data-note-rec="${esc(rec.id)}" data-stage="ft" rows="2">${esc(state.revExcludeNote ?? rec.ftNote)}</textarea></label>
        <div class="form-buttons">${button("rev-exclude-cancel", "Cancel", "", "light")}<button class="btn delete">Confirm exclusion</button></div>
      </form>` : ""

  const hist = rv.decisionHistory.filter(h => h.recordId === rec.id).slice(0, 6)

  return bar + `<div class="scr-layout">
    <article class="scr-card">
      <div class="between" style="flex-wrap:wrap;gap:8px">
        <div class="row" style="gap:6px;flex-wrap:wrap">
          <span class="rev-badge">${stage === "ta" ? "Stage 1 · Title/Abstract" : "Stage 2 · Full text"}</span>
          <span class="rev-badge">${currentDecision ? esc(currentDecision) : "pending"}</span>
          ${rec.reviewFlag ? `<span class="rev-badge warn">${esc(rec.reviewFlag)}</span>` : ""}
        </div>
        <small>${activeIdx + 1} of ${filtered.length}</small>
      </div>
      <h2>${esc(rec.title)}</h2>
      <small>${esc([rec.authors, rec.year, rec.journal, rec.source].filter(Boolean).join(" · "))}</small>
      <div class="links" style="margin-top:8px">${citationLinks(rec)} ${pdfBtn}</div>
      ${ftControls}
      <p class="scr-abstract">${rec.abstract ? esc(rec.abstract) : `<em class="ev-missing">No abstract supplied. Check the source link or attach a PDF.</em>`}</p>
      ${excluding ? "" : `<div class="rev-form">
        <label>${stage === "ta" ? "Screening" : "Full-text"} note<textarea id="rev-screen-note" data-note-rec="${esc(rec.id)}" data-stage="${stage}" rows="2" placeholder="Optional reasoning for this decision…">${esc(currentNote)}</textarea></label>
      </div>
      <div class="scr-actions">
        ${button("rev-decide", "Include (I)", "Check", "scr-include", `${rec.id}|include`)}
        ${button("rev-decide", "Exclude (E)", "X", "scr-exclude", `${rec.id}|exclude`)}
        ${button("rev-decide", "Unsure (U)", "CircleHelp", "scr-unsure", `${rec.id}|unsure`)}
      </div>`}
      <small style="margin-top:8px">${stage === "ta"
        ? "Include advances to full-text review. Unsure stays pending. Shortcuts: I, E, U (disabled while typing)."
        : "Full-text Exclude requires a primary reason. Shortcuts: I, E, U (disabled while typing)."}</small>
      ${reasonBox}
      <div class="scr-nav">
        ${button("rev-prev", "Previous", "", "outline")}
        <span>Record ${activeIdx + 1} of ${filtered.length}</span>
        ${button("rev-next", "Next", "", "outline")}
      </div>
      ${hist.length ? `<div class="scr-hist"><b>Decision history</b><ul style="padding:0;margin:6px 0 0">${hist.map(h =>
        `<li>${esc(fmtTime(h.at))} · <b>${esc(h.stage)}</b>: ${esc(h.from)} → ${esc(h.to)}${h.reason ? ` (${esc(h.reason)})` : ""}</li>`).join("")}</ul></div>` : ""}
    </article>
    <aside class="scr-criteria">
      <h3>Inclusion criteria</h3>
      <p style="color:var(--text)">${esc(rv.inclusion || "Not specified yet. Add criteria in Overview.")}</p>
      <h3>Exclusion criteria</h3>
      <p style="color:var(--text)">${esc(rv.exclusion || "Not specified yet.")}</p>
      <h3>Research question</h3>
      <p style="color:var(--text)">${esc(rv.question || "Not specified.")}</p>
    </aside>
  </div>`
}

function evidenceTab(rv, state) {
  const included = rv.records.filter(isIncludedReport)
  if (!included.length) {
    return `<div class="rev-panel">${blank("No included reports yet",
      "Include reports during Stage 2 full-text eligibility to extract evidence and link multiple reports from the same study.",
      button("rev-tab", "Go to Screening", "BookOpen", "primary", "screening"), "Table2")}</div>`
  }
  const hidden = new Set(rv.hiddenColumns || [])
  const allCols = [...EVIDENCE_COLUMNS, ...(rv.customFields || [])]
  const visibleCols = allCols.filter(c => c.locked || !hidden.has(c.key))

  const colToggles = `<div class="ev-cols">
    <b style="font-size:.82rem;color:var(--muted)">Columns:</b>
    ${allCols.filter(c => !c.locked).map(c =>
      `<label><input type="checkbox" data-rev-col="${esc(c.key)}" ${hidden.has(c.key) ? "" : "checked"}>${esc(c.label)}</label>`).join("")}
    ${button("rev-add-col-open", "Add field", "Plus", "light")}
  </div>`

  const papers = new Map(state.papers.map(p => [p.id, p]))
  const studies = new Map(rv.studies.map(s => [s.id, s.label]))
  const size = 50
  const last = Math.ceil(included.length / size) - 1
  const page = Math.max(0, Math.min(last, state.revEvidencePage || 0))
  const start = page * size
  const pager = last > 0 ? `<div class="row" style="flex-wrap:wrap;gap:8px;margin:8px 0">
    ${page > 0 ? button("rev-evidence-page", "Previous", "", "outline", String(page - 1)) : ""}
    <span>Reports ${start + 1}–${Math.min(start + size, included.length)} of ${included.length}</span>
    ${page < last ? button("rev-evidence-page", "Next", "", "outline", String(page + 1)) : ""}
  </div>` : ""
  const rows = included.slice(start, start + size).map(r => {
    const ev = rv.evidence[r.id] || { fields: {}, sourceType: "abstract", excerpt: "", interpretation: "" }
    const studyLabel = r.studyId ? (studies.get(r.studyId) || r.studyId) : ""
    const libPaper = papers.get(r.paperId)
    const srcJump = ev.sourceType === "pdf"
      ? (ev.sourcePage > 0 && ev.sourcePage <= libPaper?.pages?.length
        ? button(`page-${ev.sourcePage - 1}`, `PDF p.${ev.sourcePage}`, "FileText", "light", libPaper.id)
        : `<small>PDF ${ev.sourcePage ? "p." + esc(ev.sourcePage) : "(page unspecified)"}</small>`)
      : (ev.sourceType === "manual" ? `<small>${esc(ev.sourceLabel || "Manual ref")}</small>` : `<small>Abstract</small>`)

    return `<tr>
      <td class="sticky-col">
        <b>${esc(r.title)}</b>
        <small>${esc([r.authors?.split(";")[0], r.year].filter(Boolean).join(" · "))}</small>
        <div class="row" style="gap:6px;flex-wrap:wrap;margin-top:6px">
          <label style="font-size:.8rem;display:inline-flex;align-items:center;gap:4px;font-weight:400">
            <input type="checkbox" data-rev-study="${esc(r.id)}" ${(state.revStudyPick || []).includes(r.id) ? "checked" : ""}>Link
          </label>
          ${studyLabel ? `<span class="rev-badge demo" title="${esc(studyLabel)}">Study: ${esc(studyLabel.slice(0, 18))}</span> ${button("rev-unlink-study", "Unlink", "X", "light", r.id)}` : ""}
        </div>
        <div style="margin-top:6px">${srcJump} ${button("rev-ev-edit", "Source / excerpt", "Pencil", "light", r.id)}</div>
      </td>
      ${visibleCols.filter(c => c.key !== "citation").map(c =>
        `<td><textarea class="ev-cell-input" data-ev-rec="${esc(r.id)}" data-ev-field="${esc(c.key)}" placeholder="Missing">${esc(ev.fields?.[c.key] ?? "")}</textarea></td>`).join("")}
    </tr>`
  }).join("")

  return `<section class="rev-panel">
    <div class="between" style="flex-wrap:wrap;gap:10px;margin-bottom:10px">
      <div><h2>Evidence table (${included.length} reports)</h2><small>Missing cells stay blank. Never fabricate a value. Edits save cleanly without deleting your library notes.</small></div>
      <div class="row" style="flex-wrap:wrap;gap:8px">
        ${button("rev-link-study", `Link selected (${(state.revStudyPick || []).length})`, "Files", "outline")}
        ${button("rev-export-evidence", "Export CSV", "Download", "outline")}
      </div>
    </div>
    ${colToggles}
    ${pager}
    <div class="rev-scroll"><table class="rev-table">
      <thead><tr>${visibleCols.map(c => `<th class="${c.locked ? "sticky-col" : ""}">${esc(c.label)}</th>`).join("")}</tr></thead>
      <tbody>${rows}</tbody>
    </table></div>
  </section>`
}

function reportTab(rv, flow, state) {
  const analytics = reviewAnalytics(rv)
  const isPro = hasReports(state.access)
  const barChart = (title, items) => {
    const max = Math.max(1, ...items.map(([, n]) => n))
    return `<section class="chart"><h2>${esc(title)}</h2>${items.length
      ? items.slice(0, 6).map(([label, n]) => `<div class="stat rev-stat"><span class="rev-stat-label" title="${esc(label)}">${esc(label)}</span><div class="track"><i style="width:${(100 * n) / max}%"></i></div><b>${n}</b></div>`).join("")
      : `<small>No data yet.</small>`}</section>`
  }
  const mapHtml = analytics.evidenceMap.methods.length && analytics.evidenceMap.outcomes.length
    ? `<div class="rev-scroll"><table class="rev-table ev-map">
        <thead><tr><th class="sticky-col">Method \\ Outcome</th>${analytics.evidenceMap.outcomes.map(o => `<th>${esc(o)}</th>`).join("")}</tr></thead>
        <tbody>${analytics.evidenceMap.matrix.map(row => `<tr><th class="sticky-col">${esc(row.method)}</th>${row.cells.map(c =>
          c.count ? `<td class="hit">${c.count}</td>` : `<td class="gap">Gap in this collection</td>`).join("")}</tr>`).join("")}</tbody>
      </table></div>`
    : `<small>Fill in Method and Outcome fields in the Evidence tab to view the evidence map.</small>`

  return `<section class="rev-panel">
    <div class="between" style="flex-wrap:wrap;gap:10px">
      <h2>PRISMA 2020 flow diagram ${flow.isDraft ? `<span class="rev-badge draft">Draft</span>` : ""}</h2>
      <div class="rev-exports" style="margin:0">
        ${button("rev-export-svg", "Download SVG", "Download", "outline")}
        ${button("rev-report-pro", isPro ? "Printable report (HTML)" : "Consolidated report · Pro", isPro ? "Download" : "Lock", "primary")}
      </div>
    </div>
    ${flow.warnings.length ? `<div class="rev-banner conflict" style="margin-top:12px"><div><b>Status flags:</b><ul style="margin:4px 0 0 18px;padding:0">${flow.warnings.map(w => `<li>${esc(w)}</li>`).join("")}</ul></div></div>` : ""}
    <div class="rev-diagram">${prismaFlowSvg(rv, flow)}</div>
    <p class="sub" style="margin:8px 0">Derived automatically from saved records and decisions — cannot be overwritten manually. Click to inspect:
      <button class="rev-count-link" data-do="rev-jump" data-id="searches|">${flow.identified} identified</button> ·
      <button class="rev-count-link" data-do="rev-jump" data-id="screening|ta|exclude">${flow.taExcluded} T/A excluded</button> ·
      <button class="rev-count-link" data-do="rev-jump" data-id="screening|ft|exclude">${flow.ftExcluded} full-text excluded</button> ·
      <button class="rev-count-link" data-do="rev-jump" data-id="evidence|">${flow.includedReports} included reports (${flow.includedStudies} studies)</button>.
    </p>
    <details><summary>Text equivalent of flow diagram</summary><pre style="white-space:pre-wrap;font-size:.86rem;background:var(--side);padding:12px;border-radius:8px;margin-top:8px">${esc(prismaFlowText(rv, flow))}</pre></details>
    <small style="margin-top:10px">${esc(PRISMA_ATTRIBUTION)}</small>
  </section>

  <section class="rev-panel">
    <h2>Free exports &amp; backup</h2>
    <div class="rev-exports">
      ${button("rev-export-searches", "Search log CSV", "Table2", "outline")}
      ${button("rev-export-screening", "Screening CSV", "Table2", "outline")}
      ${button("rev-export-evidence", "Evidence CSV", "Table2", "outline")}
      ${button("rev-export-flowtext", "Flow summary TXT", "FileText", "outline")}
      ${button("rev-export-json", "Review backup JSON", "Braces", "outline")}
    </div>
    <small>CSV exports neutralize spreadsheet formulas. Backups remap IDs cleanly on restore and omit original PDF binaries.</small>
  </section>

  <section class="rev-panel">
    <h2>Descriptive summary &amp; missing fields</h2>
    <div class="charts">
      ${barChart("By publication year", analytics.byYear)}
      ${barChart("By journal", analytics.byJournal)}
      ${barChart("By source", analytics.bySource)}
      ${barChart("Full-text exclusions by reason", analytics.byReason)}
    </div>
    <p class="sub" style="margin:14px 0 6px">Missing fields among ${analytics.totalActive} active records:
      Abstract <b>${analytics.missing.abstract}</b> · DOI <b>${analytics.missing.doi}</b> · Year <b>${analytics.missing.year}</b> · Journal <b>${analytics.missing.journal}</b> · Authors <b>${analytics.missing.authors}</b>.</p>
    <h3 style="margin:16px 0 8px">Evidence map (Method × Outcome)</h3>
    ${analytics.evidenceMap.truncated ? "<p>Showing up to 50 methods and 50 outcomes alphabetically. Export the evidence CSV for all entries.</p>" : ""}
    ${mapHtml}
    <small style="margin-top:8px">Empty cells indicate gaps in this review collection only — not proof that no research exists worldwide.</small>
  </section>`
}
