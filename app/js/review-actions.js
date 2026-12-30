// Controller helpers connecting Reviews UI actions, optimistic saving, and dialogs.
import * as account from "./account.js"
import { esc, button, download } from "./ui.js"
import { parseReferences } from "./references.js"
import {
  addCustomField, addSearchRun, confirmDuplicate, createExampleReview, createReview,
  decideFullText, decideTitleAbstract, exportEvidenceCsv, exportReviewBackup,
  exportScreeningCsv, exportSearchesCsv, findReviewDuplicates, linkReportsToStudy,
  prismaFlowSvg, prismaFlowText, restoreReviewBackup, saveEvidence, setRetrievalStatus,
  undoDuplicate, undoLastDecision, unlinkReportFromStudy, updateCriteria
} from "./review-model.js"
import { newReviewDialog } from "./reviews.js"
import * as modal from "./dialogs.js"
import { folders, active } from "./library.js"
import { connectSearch, searchForm } from "./discovery.js"

function currentScreeningQueue(state) {
  const rv = state.review
  if (!rv) return []
  const stage = state.revStage || "ta"
  const filter = state.revFilter || "pending"
  return rv.records.filter(r => !r.duplicateOf && !r.otherRemoved)
    .filter(r => stage === "ta" ? true : r.taDecision === "include")
    .filter(r => {
      if (filter === "all") return true
      if (filter === "flagged") return !!r.reviewFlag
      if (stage === "ta") return filter === "pending" ? (!r.taDecision || r.taDecision === "unsure") : r.taDecision === filter
      if (filter === "pending") return !r.ftDecision || r.ftDecision === "unsure"
      if (filter === "unavailable") return r.retrievalStatus === "unavailable"
      return r.ftDecision === filter
    })
}

export async function loadReviewsList(state, renderContent, report) {
  if (!state.email) {
    state.reviewsList = []
    return renderContent()
  }
  try {
    state.reviewsList = await account.listReviews()
    renderContent()
  } catch (error) {
    report(error)
  }
}

export async function persistReview(state, nextReview, { renderContent, notify, showPlans, quiet = false } = {}) {
  state.review = nextReview
  if (!state.email) {
    // Guest preview mode stays in memory for this tab only.
    state.revSaveStatus = "saved"
    if (!quiet) renderContent()
    return true
  }
  if (state.revConflict) {
    state.revSaveStatus = "error"
    if (!quiet) renderContent()
    return false
  }
  state.revSaveStatus = "saving"
  if (!quiet) renderContent()
  try {
    const res = await account.saveReviewRemote(nextReview.id, nextReview, state.revRevision || 0)
    state.review = res.review
    state.revRevision = res.revision
    state.revSaveStatus = "saved"
    state.revConflict = false
    if (!quiet) renderContent()
    return true
  } catch (error) {
    if (error.status === 409) {
      state.revConflict = true
      state.revSaveStatus = "error"
      notify?.("Conflict: another tab saved this review. Your edits were kept.")
    } else if (error.code === "paper_limit") {
      showPlans?.(error.message)
    } else {
      state.revSaveStatus = "error"
      notify?.(error.message || "Could not save review. Click Retry.")
    }
    if (!quiet) renderContent()
    return false
  }
}

export async function handleReviewAction(action, id, ctx) {
  const { state, render, renderContent, notify, report, showPlans, addPapersToLibrary } = ctx
  const save = (next, opts) => persistReview(state, next, { renderContent, notify, showPlans, ...opts })

  switch (action) {
    case "load-demo-guest": {
      state.review = createExampleReview()
      state.revRevision = 0
      state.revTab = "overview"
      state.revConflict = false
      state.revSaveStatus = "saved"
      state.section = "reviews"
      return render()
    }
    case "rev-back": {
      state.review = null
      state.revConflict = false
      state.revExcludeOpen = ""
      state.revStudyPick = []
      await loadReviewsList(state, renderContent, report)
      return
    }
    case "rev-new-open":
      return modal.show("New review", newReviewDialog(folders(state), state.selected.length))
    case "rev-restore-open":
      return modal.show("Restore review backup", `<form id="rev-restore-form" class="rev-form">
        <label>Indexleaf review backup (.json)
          <input type="file" name="file" accept=".json" required>
        </label>
        <small>All internal record, search, and study IDs are remapped cleanly. Original PDFs are not stored inside review backups.</small>
        <div class="form-buttons">${button("close", "Cancel", "", "light")}<button class="btn primary">Restore review</button></div>
      </form>`)
    case "rev-demo": {
      const existing = (state.reviewsList || []).find(r => r.isExample)
      if (existing) return handleReviewAction("rev-open", existing.id, ctx)
      const demo = createExampleReview()
      const res = await account.createReviewRemote(demo)
      state.review = res.review
      state.revRevision = res.revision
      state.revTab = "overview"
      state.revConflict = false
      state.revSaveStatus = "saved"
      return renderContent()
    }
    case "rev-demo-reset": {
      const demo = createExampleReview()
      if (!state.email) {
        state.review = demo
        state.revTab = "overview"
        return renderContent()
      }
      const current = state.review?.id === demo.id ? { review: state.review, revision: state.revRevision }
        : await account.getReview(demo.id)
      const res = await account.saveReviewRemote(demo.id, demo, current.revision)
      state.review = res.review
      state.revRevision = res.revision
      state.revTab = "overview"
      state.revConflict = false
      state.revSaveStatus = "saved"
      await loadReviewsList(state, () => {}, report)
      notify("Fictional demo review reset")
      return renderContent()
    }
    case "rev-open": {
      const res = await account.getReview(id)
      state.review = res.review
      state.revRevision = res.revision
      state.revTab = res.review.lastStep || "overview"
      state.revStage = "ta"
      state.revFilter = "pending"
      state.revQueueIdx = 0
      state.revConflict = false
      state.revSaveStatus = "saved"
      state.revExcludeOpen = ""
      state.revStudyPick = []
      return renderContent()
    }
    case "rev-delete-ask":
      return modal.show("Delete review?",
        `<p>This removes the review workspace, search log, screening decisions, and evidence table. Your original papers and PDFs in the main Library will <b>not</b> be deleted.</p>
        <div class="form-buttons">${button("close", "Cancel", "", "light")}${button("rev-delete-confirm", "Delete review", "", "delete", id)}</div>`)
    case "rev-delete-confirm":
      await account.deleteReviewRemote(id)
      if (state.review?.id === id) state.review = null
      modal.dialog.close()
      notify("Review deleted. Library papers kept.")
      return loadReviewsList(state, renderContent, report)
    case "rev-tab": {
      if (!state.review) return
      state.revTab = id
      state.revExcludeOpen = ""
      if (state.email && !state.revConflict) {
        const next = { ...state.review, lastStep: id }
        await save(next, { quiet: true })
      }
      return renderContent()
    }
    case "rev-jump": {
      const [tab, stage, filter] = String(id || "").split("|")
      state.revTab = tab || "overview"
      if (stage) state.revStage = stage
      if (filter) state.revFilter = filter
      state.revQueueIdx = 0
      return renderContent()
    }
    case "rev-retry-save":
      return save(state.review)
    case "rev-copy-unsaved":
      return download("Indexleaf-review-unsaved.json", exportReviewBackup(state.review), "application/json")
    case "rev-reload-one": {
      const res = await account.getReview(state.review.id)
      state.review = res.review
      state.revRevision = res.revision
      state.revConflict = false
      state.revSaveStatus = "saved"
      notify("Reloaded latest version")
      return renderContent()
    }
    case "rev-add-search-open":
      return modal.show("Log manual search", `<form id="rev-manual-search-form" class="rev-form">
        <label>Database / source<input name="source" required placeholder="e.g. PubMed, Scopus, Web of Science"></label>
        <label>Exact query<textarea name="query" rows="2" required placeholder='e.g. "reading reminders" AND university'></textarea></label>
        <label>Filters<input name="filters" placeholder="e.g. 2018–2026, English"></label>
        <div class="rev-two">
          <label>Provider total hits<input type="number" name="totalFound" min="0" placeholder="Leave blank if unknown"></label>
          <label>Displayed / retrieved<input type="number" name="displayedCount" min="0" placeholder="Leave blank if unknown"></label>
        </div>
        <label>Notes<textarea name="notes" rows="2"></textarea></label>
        <div class="form-buttons">${button("close", "Cancel", "", "light")}<button class="btn primary">Save search run</button></div>
      </form>`)
    case "rev-add-library-open": {
      const list = active(state)
      if (!list.length) return notify("No active library papers to add.")
      return modal.show("Add papers from library", `<form id="rev-lib-add-form" class="rev-form">
        <p>Select papers to add as a new review search run. Reusing library papers does not consume extra slots.</p>
        <div class="copy-list">${list.map(p => `<label><input type="checkbox" name="paperId" value="${esc(p.id)}">
          <span>${esc(p.title)}<small>${esc([p.year, p.journal].filter(Boolean).join(" · "))}</small></span></label>`).join("")}</div>
        <div class="form-buttons">${button("close", "Cancel", "", "light")}<button class="btn primary">Add selected</button></div>
      </form>`)
    }
    case "rev-find-online": {
      if (!state.email) return showPlans("Log in or create a free account to search PubMed, Crossref and OpenAlex.")
      modal.show("Find papers for review", searchForm(), "discovery")
      connectSearch(modal.dialog, {
        library: state.papers,
        remaining: Math.max(0, state.plan.papers - state.papers.filter(p => !p.sample).length),
        destination: state.review.title,
        search: account.searchPapersMeta,
        async save(papers, meta) {
          const saved = await addPapersToLibrary(papers)
          const next = addSearchRun(state.review, {
            source: meta?.source || "Online search",
            query: meta?.query || "",
            totalFound: meta?.totalFound ?? null,
            displayedCount: meta?.displayedCount ?? papers.length,
            importMethod: "online",
            notes: "Added directly from Find papers.",
            papers: saved || papers
          })
          await save(next)
          modal.dialog.close()
          notify(`Logged search and added ${papers.length} ${papers.length === 1 ? "paper" : "papers"}`)
        }
      })
      return
    }
    case "rev-dup-dismiss":
      state.revDismissedDups = [...new Set([...(state.revDismissedDups || []), id])]
      return renderContent()
    case "rev-dup-confirm": {
      const [keepId, dupId, reason] = String(id || "").split("|")
      const ok = await save(confirmDuplicate(state.review, keepId, dupId, reason || "Confirmed"))
      if (ok) notify("Marked duplicate (library paper untouched)")
      return
    }
    case "rev-dup-undo": {
      const ok = await save(undoDuplicate(state.review, id))
      if (ok) notify("Duplicate restored to screening queue")
      return
    }
    case "rev-stage":
      state.revStage = id
      state.revFilter = "pending"
      state.revQueueIdx = 0
      state.revExcludeOpen = ""
      return renderContent()
    case "rev-prev":
      state.revQueueIdx = Math.max(0, (state.revQueueIdx || 0) - 1)
      state.revExcludeOpen = ""
      return renderContent()
    case "rev-next": {
      const q = currentScreeningQueue(state)
      state.revQueueIdx = Math.min(Math.max(0, q.length - 1), (state.revQueueIdx || 0) + 1)
      state.revExcludeOpen = ""
      return renderContent()
    }
    case "rev-retrieval": {
      const [recId, status] = String(id || "").split("|")
      const next = setRetrievalStatus(state.review, recId, status, { reviewer: state.email || "Demo reviewer" })
      return save(next)
    }
    case "rev-exclude-cancel":
      state.revExcludeOpen = ""
      return renderContent()
    case "rev-decide": {
      const [recId, decision] = String(id || "").split("|")
      const stage = state.revStage || "ta"
      if (stage === "ft" && decision === "exclude") {
        state.revExcludeOpen = recId
        return renderContent()
      }
      const noteEl = document.querySelector("#rev-screen-note")
      const note = noteEl ? noteEl.value : ""
      const next = stage === "ta"
        ? decideTitleAbstract(state.review, recId, decision, { reviewer: state.email || "Demo reviewer", note })
        : decideFullText(state.review, recId, decision, { reviewer: state.email || "Demo reviewer", note })
      const ok = await save(next)
      if (ok) notify(`Saved: ${decision} (Undo available)`)
      return
    }
    case "rev-undo": {
      const ok = await save(undoLastDecision(state.review))
      if (ok) notify("Undid last decision")
      return
    }
    case "rev-add-col-open":
      return modal.show("Add evidence field", `<form id="rev-col-form" class="rev-form">
        <label>Field name<input name="label" maxlength="48" required autofocus placeholder="e.g. Funding source or Code availability"></label>
        <div class="form-buttons">${button("close", "Cancel", "", "light")}<button class="btn primary">Add field</button></div>
      </form>`)
    case "rev-link-study": {
      const ids = state.revStudyPick || []
      if (ids.length < 2) return notify("Tick at least 2 included reports to link them to one study.")
      return modal.show("Link reports to one study", `<form id="rev-link-study-form" class="rev-form">
        <p>Linking keeps every report and its source separate, while counting them as <b>1 distinct study</b> in the PRISMA flow diagram.</p>
        <label>Study label<input name="label" maxlength="90" required autofocus placeholder="e.g. Chen & Okafor 2022–2024 cohort"></label>
        <div class="form-buttons">${button("close", "Cancel", "", "light")}<button class="btn primary">Link ${ids.length} reports</button></div>
      </form>`)
    }
    case "rev-unlink-study": {
      const ok = await save(unlinkReportFromStudy(state.review, id))
      if (ok) notify("Report unlinked from study")
      return
    }
    case "rev-ev-edit": {
      const rec = state.review.records.find(r => r.id === id)
      if (!rec) return
      const ev = state.review.evidence[id] || {}
      return modal.show("Source & verbatim excerpt", `<form id="rev-ev-source-form" data-id="${esc(id)}" class="rev-form">
        <p>${esc(rec.title)}</p>
        <label>Source location type
          <select name="sourceType">
            <option value="abstract" ${ev.sourceType === "abstract" ? "selected" : ""}>Abstract</option>
            <option value="pdf" ${ev.sourceType === "pdf" ? "selected" : ""}>PDF page</option>
            <option value="manual" ${ev.sourceType === "manual" ? "selected" : ""}>Manual reference</option>
          </select>
        </label>
        <div class="rev-two">
          <label>PDF page number<input type="number" name="sourcePage" min="1" value="${esc(ev.sourcePage || "")}"></label>
          <label>Manual label<input name="sourceLabel" value="${esc(ev.sourceLabel || "")}" placeholder="e.g. Table 2"></label>
        </div>
        <label>Verbatim excerpt (exact quote)<textarea name="excerpt" rows="3">${esc(ev.excerpt || "")}</textarea></label>
        <label>Your interpretation<textarea name="interpretation" rows="2">${esc(ev.interpretation || "")}</textarea></label>
        <div class="form-buttons">${button("close", "Cancel", "", "light")}<button class="btn primary">Save excerpt</button></div>
      </form>`)
    }
    case "rev-export-searches":
      return download("Indexleaf-review-searches.csv", exportSearchesCsv(state.review), "text/csv")
    case "rev-export-screening":
      return download("Indexleaf-review-screening.csv", exportScreeningCsv(state.review), "text/csv")
    case "rev-export-evidence":
      return download("Indexleaf-review-evidence.csv", exportEvidenceCsv(state.review), "text/csv")
    case "rev-export-svg":
      return download("Indexleaf-prisma-flow.svg", prismaFlowSvg(state.review), "image/svg+xml")
    case "rev-export-flowtext":
      return download("Indexleaf-prisma-flow.txt", prismaFlowText(state.review), "text/plain")
    case "rev-export-json":
      return download("Indexleaf-review-backup.json", exportReviewBackup(state.review), "application/json")
    case "rev-report-pro": {
      if (state.access?.current !== "pro") {
        return showPlans("Pro preview adds the consolidated printable review report (question, criteria, search log, dated decisions, PRISMA diagram, evidence table, and references).")
      }
      if (!state.email) return showPlans()
      const blob = await account.reviewReport(state.review.id)
      return download("Indexleaf-review-report.html", blob, "text/html")
    }
  }
}

export async function handleReviewSubmit(form, ctx) {
  const { state, renderContent, notify, showPlans } = ctx
  const fd = new FormData(form)
  const data = Object.fromEntries(fd)
  const save = next => persistReview(state, next, { renderContent, notify, showPlans })

  switch (form.id) {
    case "rev-new-form": {
      let rv = createReview({ title: data.title, question: data.question })
      const seed = data.seed || "empty"
      if (seed === "selected") {
        const picked = state.selected.map(id => state.papers.find(p => p.id === id)).filter(Boolean)
        if (picked.length) rv = addSearchRun(rv, { source: "Library selection", query: "Selected papers", totalFound: picked.length, displayedCount: picked.length, importMethod: "library", papers: picked })
      } else if (seed.startsWith("folder:")) {
        const folderName = seed.slice("folder:".length)
        const picked = active(state).filter(p => p.folder === folderName)
        if (picked.length) rv = addSearchRun(rv, { source: `Collection: ${folderName}`, query: folderName, totalFound: picked.length, displayedCount: picked.length, importMethod: "library", papers: picked })
      }
      const res = await account.createReviewRemote(rv)
      state.review = res.review
      state.revRevision = res.revision
      state.revTab = "overview"
      state.revConflict = false
      state.revSaveStatus = "saved"
      modal.dialog.close()
      notify("Review created")
      return renderContent()
    }
    case "rev-restore-form": {
      const file = fd.get("file")
      if (!file || !file.size) throw Error("Choose a review backup JSON file.")
      if (file.size > 10 * 1024 * 1024) throw Error("Review backup exceeds 10 MB.")
      const text = await file.text()
      const parsed = JSON.parse(text)
      // Client validates format immediately before sending to Django for server-side remapping.
      restoreReviewBackup(parsed)
      const res = await account.restoreReviewRemote(parsed)
      state.review = res.review
      state.revRevision = res.revision
      state.revTab = "overview"
      state.revConflict = false
      state.revSaveStatus = "saved"
      modal.dialog.close()
      notify("Review backup restored with remapped IDs")
      return renderContent()
    }
    case "rev-setup-form": {
      const patch = {
        title: data.title,
        questionMode: data.questionMode,
        question: data.question,
        dateRange: data.dateRange,
        scope: data.scope,
        objectives: data.objectives,
        inclusion: data.inclusion,
        exclusion: data.exclusion,
        notes: data.notes
      }
      if (data.questionMode === "structured") {
        patch.structured = {
          population: data.pico_population || "",
          intervention: data.pico_intervention || "",
          comparator: data.pico_comparator || "",
          outcome: data.pico_outcome || ""
        }
      }
      const ok = await save(updateCriteria(state.review, patch, state.email || "Demo reviewer"))
      if (ok) notify("Review setup saved")
      return
    }
    case "rev-manual-search-form": {
      const total = data.totalFound === "" ? null : Number(data.totalFound)
      const displayed = data.displayedCount === "" ? null : Number(data.displayedCount)
      const next = addSearchRun(state.review, {
        source: data.source, query: data.query, filters: data.filters,
        totalFound: Number.isInteger(total) ? total : null,
        displayedCount: Number.isInteger(displayed) ? displayed : null,
        importMethod: "manual", notes: data.notes
      })
      modal.dialog.close()
      const ok = await save(next)
      if (ok) notify("Search run logged")
      return
    }
    case "rev-lib-add-form": {
      const ids = new Set(fd.getAll("paperId"))
      const picked = active(state).filter(p => ids.has(p.id))
      if (!picked.length) throw Error("Select at least one paper.")
      const next = addSearchRun(state.review, {
        source: "Library", query: `Added ${picked.length} library records`,
        totalFound: picked.length, displayedCount: picked.length,
        importMethod: "library", papers: picked
      })
      modal.dialog.close()
      const ok = await save(next)
      if (ok) notify(`Added ${picked.length} ${picked.length === 1 ? "record" : "records"} to review`)
      return
    }
    case "rev-ft-exclude-form": {
      const recId = form.dataset.id
      if (data.reason === "Other" && !String(data.note || "").trim()) {
        throw Error("Add a brief note when choosing Other.")
      }
      const next = decideFullText(state.review, recId, "exclude", {
        reason: data.reason, note: data.note, reviewer: state.email || "Demo reviewer"
      })
      state.revExcludeOpen = ""
      const ok = await save(next)
      if (ok) notify("Full-text exclusion saved (Undo available)")
      return
    }
    case "rev-col-form": {
      const next = addCustomField(state.review, data.label)
      modal.dialog.close()
      return save(next)
    }
    case "rev-link-study-form": {
      const next = linkReportsToStudy(state.review, state.revStudyPick || [], data.label)
      state.revStudyPick = []
      modal.dialog.close()
      const ok = await save(next)
      if (ok) notify("Reports linked to one study")
      return
    }
    case "rev-ev-source-form": {
      const recId = form.dataset.id
      const pageNum = data.sourcePage ? Number(data.sourcePage) : null
      const next = saveEvidence(state.review, recId, {
        sourceType: data.sourceType,
        sourcePage: pageNum,
        sourceLabel: data.sourceLabel,
        excerpt: data.excerpt,
        interpretation: data.interpretation
      })
      modal.dialog.close()
      const ok = await save(next)
      if (ok) notify("Source excerpt saved")
      return
    }
  }
}

export async function handleReviewImportFile(file, ctx) {
  const { state, renderContent, notify, showPlans } = ctx
  if (!file) return
  if (file.size > 30 * 1024 * 1024) throw Error("File exceeds 30 MB.")
  const parsed = parseReferences(await file.text())
  const next = addSearchRun(state.review, {
    source: file.name,
    query: `File import: ${file.name}`,
    totalFound: null, // Unknown unless recorded manually by the reviewer.
    displayedCount: parsed.papers.length,
    importMethod: "file",
    notes: parsed.skipped ? `Skipped ${parsed.skipped} rows without title.` : "",
    papers: parsed.papers
  })
  const ok = await persistReview(state, next, { renderContent, notify, showPlans })
  if (ok) notify(`Imported ${parsed.papers.length} records from ${file.name}`)
}

export async function handleEvidenceCellChange(el, ctx) {
  const { state, renderContent, notify, showPlans } = ctx
  const recId = el.dataset.evRec
  const field = el.dataset.evField
  if (!recId || !field || !state.review) return
  const next = saveEvidence(state.review, recId, { fields: { [field]: el.value } })
  await persistReview(state, next, { renderContent, notify, showPlans, quiet: true })
  const pill = document.querySelector(".rev-save")
  if (pill && state.revSaveStatus === "saved") {
    pill.className = "rev-save saved"
    pill.textContent = "Saved"
  }
}

export function handleScreeningShortcut(event, ctx) {
  const { state } = ctx
  if (state.section !== "reviews" || !state.review || state.revTab !== "screening") return false
  if (event.ctrlKey || event.metaKey || event.altKey) return false
  if (event.target.matches("input,textarea,select,button,a")) return false
  if (window.getSelection?.().toString()) return false
  const key = event.key.toLowerCase()
  const map = { i: "include", e: "exclude", u: "unsure" }
  if (!map[key]) return false
  const queue = currentScreeningQueue(state)
  const rec = queue[Math.min(Math.max(0, state.revQueueIdx || 0), Math.max(0, queue.length - 1))]
  if (!rec) return false
  event.preventDefault()
  handleReviewAction("rev-decide", `${rec.id}|${map[key]}`, ctx).catch(ctx.report)
  return true
}
