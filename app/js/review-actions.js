import { newId } from "./ids.js"
// Controller helpers connecting Reviews UI actions, optimistic saving, and dialogs.
import * as account from "./account.js"
import { esc, button, download } from "./ui.js"
import { parseReferences } from "./references.js"
import {
  addCustomField, addSearchRun, confirmDuplicate, createExampleReview, createReview,
  decideFullText, decideTitleAbstract, exportEvidenceCsv, exportReviewBackup,
  exportScreeningCsv, exportSearchesCsv, findReviewDuplicates, linkReportsToStudy,
  prismaFlowSvg, prismaFlowText, restoreReviewBackup, saveEvidence, screeningQueue,
  nowIso, setRetrievalStatus, undoDuplicate, undoLastDecision, unlinkReportFromStudy, updateCriteria
} from "./review-model.js"
import { newReviewDialog } from "./reviews.js"
import * as modal from "./dialogs.js"
import { folders, active } from "./library.js"
import { connectSearch, searchForm } from "./discovery.js"
import { hasReports } from "./plans.js"

// Per-review save sequencer keyed by state so rapid edits never submit stale revisions
// and earlier responses never overwrite newer local changes.
const saveTrackers = new WeakMap()

function getTracker(state) {
  let tracker = saveTrackers.get(state)
  if (!tracker) {
    tracker = { generation: 0, localSeq: 0, sentSeq: 0, latest: null, latestSeq: 0, draining: false, drainPromise: null, waiters: [] }
    saveTrackers.set(state, tracker)
  }
  return tracker
}

function resetTracker(state) {
  const tracker = getTracker(state)
  state.revFilter = "pending"
  state.revStage = "ta"
  state.revQueueIdx = 0
  state.revStudyPick = []
  state.revExcludeOpen = ""
  state.revExcludeNote = null
  state.revEvidencePage = 0
  tracker.generation += 1
  tracker.localSeq = 0
  tracker.sentSeq = 0
  tracker.latest = null
  tracker.latestSeq = 0
  tracker.draining = false
  tracker.drainPromise = null
  while (tracker.waiters.length) tracker.waiters.shift().resolve(false)
}

export function hasUnsavedReview(state) {
  return Boolean(state.email && state.review && (state.revConflict ||
    ["saving", "dirty", "error"].includes(state.revSaveStatus)))
}

// Let the writer finish every snapshot before dropping this review or switching views.
export async function canLeaveReview(state, notify) {
  if (!state.email || !state.review) return true
  const reviewId = state.review.id
  const tracker = getTracker(state)
  while (tracker.draining && tracker.drainPromise) await tracker.drainPromise
  if (state.review?.id !== reviewId) return false
  if (!hasUnsavedReview(state)) return true
  notify?.(state.revConflict ? "Copy your edits before reloading the review." : "Save failed. Retry before leaving this review.")
  return false
}

function updateSavePill(state) {
  const pill = document.querySelector(".rev-save")
  if (!pill) return
  pill.setAttribute?.("role", "status")
  if (state.revSaveStatus === "saving") {
    pill.className = "rev-save saving"
    pill.textContent = "Saving…"
  } else if (state.revSaveStatus === "error") {
    pill.className = "rev-save error"
    pill.setAttribute?.("role", "alert")
    pill.innerHTML = state.revConflict
      ? 'Conflict · ' + button("rev-copy-unsaved", "Copy my JSON", "Download", "light") + button("rev-reload-one", "Reload", "RotateCcw", "light")
      : 'Not saved · ' + button("rev-retry-save", "Retry", "RotateCcw", "light")
  } else {
    pill.className = "rev-save saved"
    pill.textContent = "Saved"
  }
}

export async function loadReviewsList(state, renderContent, report) {
  if (!state.email) {
    state.reviewsList = []
    return renderContent()
  }
  try {
    state.reviewsList = await account.listReviews()
    if (!state.review) renderContent()
  } catch (error) {
    report(error)
  }
}

export async function persistReview(state, nextReview, { renderContent, notify, showPlans, quiet = false } = {}) {
  const tracker = getTracker(state)
  state.review = nextReview
  if (!state.email) {
    // Guest preview mode stays in memory for this tab only.
    state.revSaveStatus = "saved"
    updateSavePill(state)
    if (!quiet) renderContent()
    return true
  }
  if (state.revConflict) {
    state.revSaveStatus = "error"
    updateSavePill(state)
    if (!quiet) renderContent()
    return false
  }
  const mySeq = ++tracker.localSeq
  tracker.latest = nextReview
  tracker.latestSeq = mySeq
  state.revSaveStatus = "saving"
  updateSavePill(state)
  if (!quiet) renderContent()

  const waiterPromise = new Promise(resolve => tracker.waiters.push({ seq: mySeq, resolve }))

  if (!tracker.draining) {
    tracker.draining = true
    const gen = tracker.generation
    tracker.drainPromise = (async () => {
      try {
        while (tracker.sentSeq < tracker.latestSeq && tracker.generation === gen && !state.revConflict) {
          const snapshot = tracker.latest
          const sendingSeq = tracker.latestSeq
          const sendingId = snapshot.id
          try {
            const res = await account.saveReviewRemote(sendingId, snapshot, state.revRevision || 0)
            // Ignore late responses after switching reviews or reloading.
            if (tracker.generation !== gen || state.review?.id !== sendingId) return
            state.revRevision = res.revision
            tracker.sentSeq = sendingSeq
            if (sendingSeq === tracker.latestSeq) {
              state.review = res.review
              state.revSaveStatus = "saved"
              state.revConflict = false
            }
            for (let i = tracker.waiters.length - 1; i >= 0; i--) {
              if (tracker.waiters[i].seq <= sendingSeq) {
                tracker.waiters[i].resolve(true)
                tracker.waiters.splice(i, 1)
              }
            }
            updateSavePill(state)
            // The optimistic render already showed this edit. Redrawing here would
            // erase text typed in the next field while the request was in flight.
          } catch (error) {
            if (tracker.generation !== gen || state.review?.id !== sendingId) return
            if (error.status === 409) {
              state.revConflict = true
              state.revSaveStatus = "error"
              notify?.("Conflict: another tab saved this review. Your edits were kept.")
            } else if (error.code === "paper_limit") {
              state.revSaveStatus = "error"
              showPlans?.(error.message)
            } else {
              state.revSaveStatus = "error"
              notify?.(error.message || "Could not save review. Click Retry.")
            }
            while (tracker.waiters.length) tracker.waiters.shift().resolve(false)
            // Keep newer text in the active form, even when this request fails.
            updateSavePill(state)
            return
          }
        }
      } finally {
        if (tracker.generation === gen) {
          tracker.draining = false
          tracker.drainPromise = null
        }
      }
    })()
  }
  return waiterPromise
}

export async function handleReviewAction(action, id, ctx) {
  const { state, render, renderContent, notify, report, showPlans, addPapersToLibrary } = ctx
  const save = (next, opts) => persistReview(state, next, { renderContent, notify, showPlans, ...opts })

  if (["rev-back", "rev-open", "rev-demo", "rev-demo-reset", "rev-new-open", "rev-restore-open"].includes(action)
      && !await canLeaveReview(state, notify)) return

  switch (action) {
    case "load-demo-guest": {
      resetTracker(state)
      state.review = createExampleReview()
      state.revRevision = 0
      state.revTab = "overview"
      state.revConflict = false
      state.revSaveStatus = "saved"
      state.section = "reviews"
      return render()
    }
    case "rev-back": {
      resetTracker(state)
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
      resetTracker(state)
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
        resetTracker(state)
        state.review = demo
        state.revTab = "overview"
        return renderContent()
      }
      const current = state.review?.id === demo.id ? { review: state.review, revision: state.revRevision }
        : await account.getReview(demo.id)
      const res = await account.saveReviewRemote(demo.id, demo, current.revision)
      resetTracker(state)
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
      resetTracker(state)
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
    case "rev-delete-confirm": {
      if (!await canLeaveReview(state, notify)) return
      const revision = state.review?.id === id ? state.revRevision
        : state.reviewsList.find(r => r.id === id)?.revision
      await account.deleteReviewRemote(id, revision)
      if (state.review?.id === id) {
        resetTracker(state)
        state.review = null
      }
      modal.dialog.close()
      notify("Review deleted. Library papers kept.")
      return loadReviewsList(state, renderContent, report)
    }
    case "rev-tab": {
      if (!state.review) return
      state.revTab = id
      state.revExcludeOpen = ""
      if (state.email && !state.revConflict) {
        const next = { ...state.review, lastStep: id }
        // Draw the destination now. A delayed response must not wipe the next draft.
        return save(next)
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
      resetTracker(state)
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
      let pendingImport = null
      connectSearch(modal.dialog, {
        library: state.papers,
        remaining: Math.max(0, state.plan.papers - state.papers.filter(p => !p.sample).length),
        destination: state.review.title,
        search: account.searchPapersMeta,
        async save(papers, meta) {
          const statusEl = modal.dialog.querySelector(".found-status")
          const key = JSON.stringify({
            source: meta?.source || "",
            query: meta?.query || "",
            titles: papers.map(p => [p.doi || "", p.pmid || "", p.openalex || "", p.title])
          })
          // Reuse the pending search run on retry so neither library nor review receives duplicates.
          if (!pendingImport || pendingImport.key !== key) {
            // Allocate the same IDs for both writes. Check review limits before saving
            // anything to the library so an oversized search cannot leave orphan papers.
            const rows = papers.map(p => ({ ...p, id: newId() }))
            const next = addSearchRun(state.review, {
              source: meta?.source || "Online search",
              query: meta?.query || "",
              totalFound: meta?.totalFound ?? null,
              displayedCount: meta?.displayedCount ?? papers.length,
              importMethod: "online",
              notes: "Added directly from Find papers.",
              papers: rows
            })
            await addPapersToLibrary(rows)
            if (state.review?.id !== next.id) {
              return notify("Papers saved in your library. Reopen the original review to add them.")
            }
            pendingImport = { key, count: papers.length, next }
          }
          const ok = await save(pendingImport.next)
          if (!ok) {
            if (statusEl) {
              statusEl.classList?.add("search-error")
              statusEl.textContent = state.revConflict
                ? "Conflict: another tab changed this review. Your imported papers were kept; reload or copy JSON before retrying."
                : "Could not save search log to your review yet. Click Add again (or Retry) to retry without duplicates."
            }
            return
          }
          const count = pendingImport.count
          pendingImport = null
          modal.dialog.close()
          notify(`Logged search and added ${count} ${count === 1 ? "paper" : "papers"}`)
        }
      })
      return
    }
    case "rev-dup-dismiss":
      return save({ ...state.review, dismissedPairs: [...new Set([...(state.review.dismissedPairs || []), id])] })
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
      const q = screeningQueue(state.review, state.revStage || "ta", state.revFilter || "pending")
      state.revQueueIdx = Math.min(Math.max(0, q.length - 1), (state.revQueueIdx || 0) + 1)
      state.revExcludeOpen = ""
      return renderContent()
    }
    case "rev-retrieval": {
      const [recId, status] = String(id || "").split("|")
      const next = setRetrievalStatus(state.review, recId, status, { reviewer: state.email || "Demo reviewer" })
      const ok = await save(next)
      if (ok) notify(`Retrieval status: ${status}`)
      return
    }
    case "rev-exclude-cancel": {
      const draft = document.querySelector('#rev-ft-exclude-form [name="note"]')?.value
      state.revExcludeOpen = ""
      renderContent()
      const note = document.querySelector("#rev-screen-note")
      if (note && draft !== undefined) note.value = draft
      return
    }
    case "rev-decide": {
      const [recId, decision] = String(id || "").split("|")
      const stage = state.revStage || "ta"
      const note = document.querySelector("#rev-screen-note")?.value
      if (stage === "ft" && decision === "exclude") {
        state.revExcludeOpen = recId
        state.revExcludeNote = note
        return renderContent()
      }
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
    case "rev-evidence-page":
      state.revEvidencePage = Number(id)
      return renderContent()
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
      if (!hasReports(state.access)) {
        return showPlans("Pro and Researcher plans include the consolidated printable review report (question, criteria, search log, dated decisions, PRISMA diagram, evidence table, and references).")
      }
      if (!state.email) return showPlans()
      if (!await canLeaveReview(state, notify)) return
      const blob = await account.reviewReport(state.review.id, state.revRevision)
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
      if (!data.title?.trim()) throw Error("Enter a review title.")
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
      state.selected = []
      resetTracker(state)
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
      // The exported envelope adds format and time metadata outside the 10 MB review.
      if (file.size > 10 * 1024 * 1024 + 1024) throw Error("Review backup exceeds 10 MB.")
      const text = await file.text()
      const parsed = JSON.parse(text)
      // Client validates format immediately before sending to Django for server-side remapping.
      restoreReviewBackup(parsed)
      const res = await account.restoreReviewRemote(parsed)
      resetTracker(state)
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
      if (!data.title?.trim()) throw Error("Enter a review title.")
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
      // Also retain populated PICO fields while the plain question is shown.
      if (data.pico_population !== undefined) {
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
      const ok = await save(next)
      if (ok) notify("Evidence field added")
      return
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
  if (!file || !state.review) return
  const originalId = state.review.id
  if (file.size > 30 * 1024 * 1024) throw Error("File exceeds 30 MB.")
  const parsed = parseReferences(await file.text())
  if (state.review?.id !== originalId) return notify("The review changed. Reopen the intended review to import.")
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

// Leaving a note field can be followed by Next, a filter change, or a retrieval
// update instead of a decision. Save the note against the displayed record.
export async function handleScreeningNoteChange(el, ctx) {
  const { state, renderContent, notify, showPlans } = ctx
  const { noteRec, stage } = el.dataset
  if (!noteRec || !state.review) return
  const field = stage === "ft" ? "ftNote" : "screenNotes"
  const records = state.review.records.map(r => r.id === noteRec ? { ...r, [field]: el.value } : r)
  const next = { ...state.review, records, updatedAt: nowIso() }
  return persistReview(state, next, { renderContent, notify, showPlans, quiet: true })
}

export async function handleEvidenceCellChange(el, ctx) {
  const { state, renderContent, notify, showPlans } = ctx
  const recId = el.dataset.evRec
  const field = el.dataset.evField
  if (!recId || !field || !state.review) return
  const next = saveEvidence(state.review, recId, { fields: { [field]: el.value } })
  return persistReview(state, next, { renderContent, notify, showPlans, quiet: true })
}

export function handleScreeningShortcut(event, ctx) {
  const { state } = ctx
  if (state.section !== "reviews" || !state.review || state.revTab !== "screening") return false
  if (event.ctrlKey || event.metaKey || event.altKey || event.repeat || state.revExcludeOpen) return false
  if (event.target.matches("input,textarea,select,button,a")) return false
  if (window.getSelection?.().toString()) return false
  const key = event.key.toLowerCase()
  const map = { i: "include", e: "exclude", u: "unsure" }
  if (!map[key]) return false
  const queue = screeningQueue(state.review, state.revStage || "ta", state.revFilter || "pending")
  const rec = queue[Math.min(Math.max(0, state.revQueueIdx || 0), Math.max(0, queue.length - 1))]
  if (!rec) return false
  event.preventDefault()
  handleReviewAction("rev-decide", `${rec.id}|${map[key]}`, ctx).catch(ctx.report)
  return true
}
