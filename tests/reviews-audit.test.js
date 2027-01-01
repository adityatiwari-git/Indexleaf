import test from "node:test"
import assert from "node:assert/strict"
import {
  addSearchRun, computeFlow, createExampleReview, decideFullText, decideTitleAbstract,
  exportReviewBackup, prismaFlowSvg, prismaFlowText, restoreReviewBackup, saveEvidence,
  setRetrievalStatus, undoLastDecision
} from "../app/js/review-model.js"
import { reviewWorkspacePage } from "../app/js/reviews.js"
import { sampleLibrary } from "../app/js/storage.js"

function setupDom() {
  const prevDoc = globalThis.document
  const prevWin = globalThis.window
  const prevFetch = globalThis.fetch
  const elements = new Map()
  const dialog = {
    open: true,
    innerHTML: "",
    className: "",
    closed: false,
    close() { this.open = false; this.closed = true },
    showModal() { this.open = true; this.closed = false },
    addEventListener() {},
    querySelector(sel) {
      if (sel === ".modal-body") return { scrollTop: 0 }
      return elements.get(`dialog:${sel}`) || null
    }
  }
  const pill = { className: "rev-save saved", textContent: "Saved", innerHTML: "" }
  elements.set(".rev-save", pill)
  elements.set("#logout-form input", { value: "csrf-test-token" })

  globalThis.document = {
    body: { dataset: { userId: "42", email: "auditor@example.test" } },
    hidden: false,
    querySelector(sel) {
      if (sel === "dialog") return dialog
      return elements.get(sel) || null
    },
    addEventListener() {}
  }
  globalThis.window = {
    getSelection: () => ({ toString: () => "" }),
    setInterval: () => 0
  }
  return {
    dialog,
    pill,
    elements,
    restore() {
      if (prevDoc === undefined) delete globalThis.document
      else globalThis.document = prevDoc
      if (prevWin === undefined) delete globalThis.window
      else globalThis.window = prevWin
      globalThis.fetch = prevFetch
    }
  }
}

function deferred() {
  let resolve, reject
  const promise = new Promise((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}

test("Bug 1: undo restores complete previous state (studyId, retrieval, reason, notes, flag) and preserves history", () => {
  const demo = createExampleReview()
  const linked = demo.records.find(r => r.studyId)
  assert.ok(linked, "demo should have linked reports")
  const origStudyId = linked.studyId
  const origHistoryLen = demo.decisionHistory.length
  const origEvidence = demo.evidence[linked.id]

  // Exclude a linked report, then undo -> must stay 4 reports / 3 distinct studies.
  const excluded = decideFullText(demo, linked.id, "exclude", {
    reason: "Wrong outcome", note: "Temporary exclusion", reviewer: "auditor@example.test"
  })
  assert.equal(computeFlow(excluded).includedReports, 3)
  assert.equal(computeFlow(excluded).includedStudies, 3)
  assert.equal(excluded.records.find(r => r.id === linked.id).studyId, null)

  const undone = undoLastDecision(excluded, linked.id)
  const restoredRec = undone.records.find(r => r.id === linked.id)
  const f = computeFlow(undone)
  assert.equal(f.includedReports, 4)
  assert.equal(f.includedStudies, 3)
  assert.equal(restoredRec.studyId, origStudyId)
  assert.equal(restoredRec.retrievalStatus, "retrieved")
  assert.equal(restoredRec.ftDecision, "include")
  assert.deepEqual(undone.evidence[linked.id], origEvidence)
  assert.ok(undone.decisionHistory.length >= origHistoryLen + 1, "undo must preserve decision history rather than erasing it")

  // Changing T/A from include -> exclude clears dependent FT/study/retrieval; undo restores all of them.
  const taExcl = decideTitleAbstract(demo, linked.id, "exclude", { note: "T/A override note" })
  const taUndone = undoLastDecision(taExcl, linked.id)
  const afterTaUndo = taUndone.records.find(r => r.id === linked.id)
  assert.equal(afterTaUndo.taDecision, "include")
  assert.equal(afterTaUndo.retrievalStatus, "retrieved")
  assert.equal(afterTaUndo.ftDecision, "include")
  assert.equal(afterTaUndo.studyId, origStudyId)

  // Changing retrieval status from retrieved -> unavailable clears FT/study; undo restores all of them.
  const unavail = setRetrievalStatus(demo, linked.id, "unavailable", { note: "Link broke" })
  const unavailUndone = undoLastDecision(unavail, linked.id)
  const afterRetUndo = unavailUndone.records.find(r => r.id === linked.id)
  assert.equal(afterRetUndo.retrievalStatus, "retrieved")
  assert.equal(afterRetUndo.ftDecision, "include")
  assert.equal(afterRetUndo.studyId, origStudyId)

  // Changing FT exclude (with reason & note) -> include, then undo restores exact reason & note.
  const ftExcl = demo.records.find(r => r.ftDecision === "exclude")
  const origReason = ftExcl.ftReason
  const origNote = ftExcl.ftNote
  const reIncluded = decideFullText(demo, ftExcl.id, "include", { note: "Changed mind" })
  const ftUndone = undoLastDecision(reIncluded, ftExcl.id)
  const afterFtUndo = ftUndone.records.find(r => r.id === ftExcl.id)
  assert.equal(afterFtUndo.ftDecision, "exclude")
  assert.equal(afterFtUndo.ftReason, origReason)
  assert.equal(afterFtUndo.ftNote, origNote)
})

test("Bug 2: rapid evidence edits serialize saves, avoid stale revision overwrites, and show accurate status", async () => {
  const env = setupDom()
  try {
    const actions = await import("../app/js/review-actions.js?audit-save")
    const rv = createExampleReview()
    const recId = rv.records[0].id
    const state = {
      ...sampleLibrary(),
      email: "auditor@example.test",
      review: rv,
      revRevision: 5,
      revSaveStatus: "saved",
      revConflict: false
    }
    const notices = []
    const ctx = {
      state,
      render() {},
      renderContent() {},
      notify: msg => notices.push(msg),
      report: err => { throw err },
      showPlans() {}
    }

    const calls = []
    const first = deferred()
    const second = deferred()
    globalThis.fetch = async (url, opts) => {
      const body = JSON.parse(opts.body)
      calls.push({ url, revision: body.revision, fields: body.review.evidence[recId]?.fields })
      const d = calls.length === 1 ? first : second
      return d.promise
    }

    const p1 = actions.handleEvidenceCellChange({ dataset: { evRec: recId, evField: "design" }, value: "Cluster RCT" }, ctx)
    const p2 = actions.handleEvidenceCellChange({ dataset: { evRec: recId, evField: "sample" }, value: "250 students" }, ctx)

    await new Promise(r => setTimeout(r, 10))
    assert.equal(calls.length, 1, "second rapid edit must wait for the first save to avoid duplicate revisions")
    assert.equal(calls[0].revision, 5)
    assert.equal(state.revSaveStatus, "saving")
    assert.match(env.pill.textContent, /Saving/)

    // Resolve first save with older snapshot (only Cluster RCT, no 250 students yet).
    const server1 = saveEvidence(rv, recId, { fields: { design: "Cluster RCT" } })
    first.resolve(Response.json({ review: server1, revision: 6 }))

    await new Promise(r => setTimeout(r, 10))
    assert.equal(state.review.evidence[recId].fields.sample, "250 students", "earlier response must not overwrite newer local edit")
    assert.equal(state.review.evidence[recId].fields.design, "Cluster RCT")
    assert.equal(state.revSaveStatus, "saving", "must stay saving while newer edit is in flight")
    assert.equal(calls.length, 2)
    assert.equal(calls[1].revision, 6, "second save must use the updated revision")
    assert.equal(calls[1].fields.design, "Cluster RCT")
    assert.equal(calls[1].fields.sample, "250 students")

    const server2 = saveEvidence(server1, recId, { fields: { sample: "250 students" } })
    second.resolve(Response.json({ review: server2, revision: 7 }))

    await Promise.all([p1, p2])
    assert.equal(state.revSaveStatus, "saved")
    assert.equal(state.revRevision, 7)
    assert.equal(state.review.evidence[recId].fields.design, "Cluster RCT")
    assert.equal(state.review.evidence[recId].fields.sample, "250 students")

    // Network failure keeps unsaved edit and reports error (never Saved).
    globalThis.fetch = async () => Response.json({ detail: "Offline" }, { status: 500 })
    await actions.handleEvidenceCellChange({ dataset: { evRec: recId, evField: "sample" }, value: "300 students" }, ctx)
    assert.equal(state.revSaveStatus, "error")
    assert.equal(state.review.evidence[recId].fields.sample, "300 students")
    assert.match(env.pill.className, /error/)
  } finally {
    env.restore()
  }
})

test("Bug 2b: conflict (409) and stale response after reload never overwrite newer state", async () => {
  const env = setupDom()
  try {
    const actions = await import("../app/js/review-actions.js?audit-conflict")
    const rv = createExampleReview()
    const state = {
      ...sampleLibrary(),
      email: "auditor@example.test",
      review: rv,
      revRevision: 2,
      revSaveStatus: "saved",
      revConflict: false
    }
    const notices = []
    let redraws = 0
    const ctx = { state, render() {}, renderContent() { redraws++ }, notify: m => notices.push(m), report() {}, showPlans() {} }

    // 409 conflict keeps unsaved edits.
    globalThis.fetch = async () => Response.json({ detail: "Conflict" }, { status: 409 })
    const localEdit = { ...rv, title: "Unsaved local title" }
    const ok = await actions.persistReview(state, localEdit, ctx)
    assert.equal(ok, false)
    assert.equal(state.revConflict, true)
    assert.equal(state.revSaveStatus, "error")
    assert.equal(state.review.title, "Unsaved local title")
    assert.equal(redraws, 1, "the server response must leave the next draft in the form")
    assert.match(env.pill.innerHTML, /rev-copy-unsaved/)

    // Reloading supersedes any in-flight save from before the reload.
    const late = deferred()
    state.revConflict = false
    globalThis.fetch = async (url, opts) => {
      if (opts?.method === "PUT") return late.promise
      return Response.json({ review: { ...rv, title: "Reloaded server title" }, revision: 9 })
    }
    const inFlight = actions.persistReview(state, { ...rv, title: "Old tab edit" }, ctx)
    await actions.handleReviewAction("rev-reload-one", rv.id, ctx)
    late.resolve(Response.json({ review: { ...rv, title: "Stale server reply" }, revision: 3 }))
    await inFlight
    assert.equal(state.review.title, "Reloaded server title")
    assert.equal(state.revRevision, 9)
  } finally {
    env.restore()
  }
})

test("Bug 3: unavailable reports are excluded from full-text pending queue and keyboard shortcuts", async () => {
  const env = setupDom()
  try {
    const actions = await import("../app/js/review-actions.js?audit-queue")
    const demo = createExampleReview()
    const unavailableRec = demo.records.find(r => r.retrievalStatus === "unavailable")
    assert.ok(unavailableRec, "demo should have 1 unavailable report")

    const state = {
      ...sampleLibrary(),
      email: "auditor@example.test",
      section: "reviews",
      review: demo,
      revTab: "screening",
      revStage: "ft",
      revFilter: "pending",
      revQueueIdx: 0
    }
    const pendingHtml = reviewWorkspacePage(state)
    assert.match(pendingHtml, /0 left/)
    assert.doesNotMatch(pendingHtml, new RegExp(unavailableRec.title))
    assert.match(pendingHtml, /Queue clear for this filter/)

    const shortcutHandled = actions.handleScreeningShortcut(
      { key: "i", ctrlKey: false, metaKey: false, altKey: false, target: { matches: () => false }, preventDefault() {} },
      { state, renderContent() {}, notify() {}, report() {}, showPlans() {} }
    )
    assert.equal(shortcutHandled, false, "keyboard shortcut must not act on unavailable reports in pending queue")

    // Unavailable filter MUST show the unavailable report.
    const unavailHtml = reviewWorkspacePage({ ...state, revFilter: "unavailable" })
    assert.match(unavailHtml, new RegExp(unavailableRec.title))

    // Reports marked sought (awaiting retrieval) appear in pending AND tab badge count.
    let withSought = addSearchRun(demo, {
      source: "Manual", query: "sought test", totalFound: 1, displayedCount: 1,
      papers: [{ title: "Awaiting PDF retrieval paper", abstract: "Pending retrieval" }]
    })
    const soughtId = withSought.records.at(-1).id
    withSought = decideTitleAbstract(withSought, soughtId, "include")
    const flow = computeFlow(withSought)
    assert.equal(flow.reportsRetrievalPending, 1)
    const soughtHtml = reviewWorkspacePage({ ...state, review: withSought, revTab: "screening", revStage: "ft", revFilter: "pending" })
    assert.match(soughtHtml, /Awaiting PDF retrieval paper/)
    assert.match(soughtHtml, /1 left/)
  } finally {
    env.restore()
  }
})

test("Bug 4: rev-find-online does not report success when review save fails and retries without duplicates", async () => {
  const env = setupDom()
  const modal = await import("../app/js/dialogs.js")
  const origQuery = modal.dialog.querySelector
  const origClose = modal.dialog.close
  const origShow = modal.dialog.showModal
  const origAdd = modal.dialog.addEventListener
  try {
    const actions = await import("../app/js/review-actions.js?audit-find")
    const rv = createExampleReview()
    const baseSearches = rv.searches.length
    const baseRecords = rv.records.length
    const state = {
      ...sampleLibrary(),
      email: "auditor@example.test",
      plan: { papers: 30 },
      review: rv,
      revRevision: 1,
      revSaveStatus: "saved",
      revConflict: false
    }
    const notices = []
    let libAdds = 0
    const ctx = {
      state,
      render() {},
      renderContent() {},
      notify: msg => notices.push(msg),
      report() {},
      showPlans() {},
      async addPapersToLibrary(papers) {
        libAdds += 1
        return papers.map((p, i) => ({ ...p, id: `saved-lib-${i}` }))
      }
    }

    let saveClickHandler = null
    const addBtn = {
      disabled: false,
      textContent: "Add",
      addEventListener(type, fn) { if (type === "click") saveClickHandler = fn }
    }
    const listeners = {}
    const statusEl = { textContent: "", classList: { add() {}, remove() {} } }
    const infoEl = { textContent: "" }
    const sourceEl = { value: "openalex", addEventListener() {} }
    const queryEl = { value: "nudges", addEventListener() {} }
    const submitBtn = { disabled: false }

    modal.dialog.open = true
    modal.dialog.closed = false
    modal.dialog.close = function () { this.open = false; this.closed = true }
    modal.dialog.showModal = function () { this.open = true; this.closed = false }
    modal.dialog.addEventListener = () => {}
    modal.dialog.querySelector = sel => {
      if (sel === ".modal-body") return { scrollTop: 0 }
      if (sel === "#paper-search") return {
        elements: { source: sourceEl, query: queryEl },
        addEventListener(type, fn) { listeners[`form:${type}`] = fn },
        querySelector: () => submitBtn
      }
      if (sel === ".search-privacy") return { innerHTML: "" }
      if (sel === ".found-status") return statusEl
      if (sel === ".found-list") return {
        innerHTML: "", scrollTop: 0, replaceChildren() {},
        querySelectorAll: () => [{ dataset: { i: "0" }, value: "0", checked: true }],
        addEventListener(type, fn) { listeners[`list:${type}`] = fn }
      }
      if (sel === ".found-actions") return {
        hidden: false,
        querySelector: s => s === "button" ? addBtn : infoEl
      }
      return null
    }

    await actions.handleReviewAction("rev-find-online", null, ctx)
    assert.ok(listeners["form:submit"], "search form handler should attach")

    // Perform mocked search.
    globalThis.fetch = async url => {
      if (url === "/api/search/") {
        return Response.json({ papers: [{ title: "Online Paper 1", authors: "Lee, A.", year: "2025", openalex: "W99999" }], total: 42, partial: true })
      }
      return Response.json({ detail: "Temporary DB error" }, { status: 500 })
    }
    await listeners["form:submit"]({ preventDefault() {}, stopPropagation() {} })
    await new Promise(r => setTimeout(r, 15))
    assert.ok(saveClickHandler, "add button click handler should attach")

    // First save attempt fails (500).
    await saveClickHandler()
    assert.equal(modal.dialog.closed, false, "dialog must stay open when review save fails")
    assert.ok(!notices.some(m => /Logged search/i.test(m)), "must NOT show false success notification on save failure")
    assert.equal(state.revSaveStatus, "error")
    assert.equal(state.review.searches.length, baseSearches + 1)
    assert.equal(state.review.records.length, baseRecords + 1)

    // Retry save succeeds -> MUST NOT re-import library papers or duplicate the search run.
    globalThis.fetch = async (url, opts) => {
      const body = JSON.parse(opts.body)
      return Response.json({ review: body.review, revision: body.revision + 1 })
    }
    await saveClickHandler()
    assert.equal(libAdds, 1, "retry must not re-add papers to the library")
    assert.equal(state.review.searches.length, baseSearches + 1, "retry must not duplicate the search run")
    assert.equal(state.review.records.length, baseRecords + 1, "retry must not duplicate review records")
    assert.equal(modal.dialog.closed, true, "dialog closes only after save succeeds")
    assert.ok(notices.some(m => /Logged search/i.test(m)), "success toast displays only after save succeeds")
  } finally {
    modal.dialog.querySelector = origQuery
    modal.dialog.close = origClose
    modal.dialog.showModal = origShow
    modal.dialog.addEventListener = origAdd
    env.restore()
  }
})

test("Backup restoration preserves study links inside undo history and reports separate pending from decided", () => {
  const demo = createExampleReview()
  const linked = demo.records.find(r => r.studyId)
  const excluded = decideFullText(demo, linked.id, "exclude", { reason: "Wrong outcome", note: "Temp" })
  const restored = restoreReviewBackup(exportReviewBackup(excluded))

  // Undo after backup restore must restore the REMAPPED studyId, not the old one!
  const restoredRec = restored.records.find(r => r.title === linked.title)
  const afterUndo = undoLastDecision(restored, restoredRec.id)
  const finalRec = afterUndo.records.find(r => r.id === restoredRec.id)
  assert.ok(finalRec.studyId, "studyId should be restored after backup round-trip")
  assert.ok(restored.studies.some(s => s.id === finalRec.studyId), "restored studyId must match remapped study list")
  assert.equal(computeFlow(afterUndo).includedReports, 4)
  assert.equal(computeFlow(afterUndo).includedStudies, 3)

  // Reports explicitly distinguish decided vs awaiting screening.
  const text = prismaFlowText(restored)
  assert.match(text, /decided/i)
  assert.match(text, /awaiting|pending/i)
  const svg = prismaFlowSvg(restored)
  assert.match(svg, /decided/i)
})

test("Back waits for the final evidence write even while the first request is delayed", async () => {
  const env = setupDom()
  try {
    const a = await import("../app/js/review-actions.js")
    const review = createExampleReview()
    const state = { review, revRevision: 1, email: "reader@example.test" }
    const ctx = { state, renderContent() {}, report(error) { throw error } }
    const delayed = deferred()
    const saved = []
    globalThis.fetch = async (_url, opts) => {
      if (opts?.method !== "PUT") return Response.json({ reviews: [] })
      const { review, revision } = JSON.parse(opts.body)
      saved.push(review)
      if (saved.length === 1) await delayed.promise
      return Response.json({ review, revision: revision + 1 })
    }
    const rec = review.records[0].id
    const edit = (field, value) => a.handleEvidenceCellChange({ dataset: { evRec: rec, evField: field }, value }, ctx)
    const writes = [edit("design", "First"), edit("sample", "Second")]
    const back = a.handleReviewAction("rev-back", null, ctx)
    assert.ok(state.review)
    delayed.resolve()
    await back
    assert.deepEqual(await Promise.all(writes), [true, true])
    assert.equal(saved.length, 2)
    assert.equal(saved[1].evidence[rec].fields.design, "First")
    assert.equal(saved[1].evidence[rec].fields.sample, "Second")
    assert.equal(state.review, null)
  } finally {
    env.restore()
  }
})

test("A failed quiet save provides Retry and keeps the review open until it succeeds", async () => {
  const env = setupDom()
  try {
    const a = await import("../app/js/review-actions.js")
    const state = { review: createExampleReview(), revRevision: 1, email: "reader@example.test" }
    const ctx = { state, renderContent() {}, notify() {} }
    globalThis.fetch = async () => Response.json({detail: "Unavailable"}, {status: 503})
    await a.persistReview(state, {...state.review, title: "Still here"}, { ...ctx, quiet: true })
    await a.handleReviewAction("rev-back", null, ctx)
    assert.equal(state.review.title, "Still here")
    assert.match(env.pill.innerHTML, /data-do="rev-retry-save"/)
    globalThis.fetch = async (_url, opts) => Response.json({review: JSON.parse(opts.body).review, revision: 2})
    await a.handleReviewAction("rev-retry-save", null, ctx)
    assert.equal(state.revSaveStatus, "saved")
    assert.equal(state.revRevision, 2)
  } finally {
    env.restore()
  }
})

test("Search coverage is based on imported counts, even for older backups", async () => {
  const {createReview, exportSearchesCsv} = await import("../app/js/review-model.js")
  const empty = createReview({title: "Coverage"})
  assert.equal(computeFlow(empty).isDraft, true)
  const run = n => addSearchRun(empty, {source: "Library", totalFound: n, displayedCount: n, papers: [{title: "Reading"}]})
  const partial = run(10)
  assert.equal(partial.searches[0].partial, true)
  partial.searches[0].partial = false
  const first = partial.records[0].id
  const screened = decideFullText(decideTitleAbstract(partial, first, "include"), first, "include")
  assert.equal(computeFlow(screened).isDraft, true)
  assert.match(exportSearchesCsv(screened), /Yes \(partial/)
  const full = run(1)
  assert.equal(computeFlow(decideTitleAbstract(full, full.records[0].id, "exclude")).isDraft, false)
})

test("New reviews can start from the current selection and legacy account JSON imports notes", async () => {
  const {newReviewDialog} = await import("../app/js/reviews.js")
  const {restoreBackup} = await import("../app/js/references.js")
  assert.match(newReviewDialog([], 2), /value="selected" selected>Currently selected library papers \(2\)/)
  const legacy = {format: "Indexleaf-Account-Export-1", papers: [{title: "Paper", notes: "Notes"}]}
  assert.equal(restoreBackup(JSON.stringify(legacy)).papers[0].notes, "Notes")
})

test("a delayed tab save cannot redraw a newly typed setup draft", async () => {
  const env = setupDom()
  try {
    const a = await import("../app/js/review-actions.js")
    const state = { review: createExampleReview(), revRevision: 1, email: "reader@example.test", revTab: "screening" }
    const delayed = deferred()
    const draws = []
    globalThis.fetch = async () => delayed.promise
    const ctx = { state, renderContent() { draws.push(state.revTab) }, notify() {} }
    const save = a.handleReviewAction("rev-tab", "overview", ctx)
    assert.deepEqual(draws, ["overview"])
    delayed.resolve(Response.json({review:state.review, revision:2}))
    await save
    assert.deepEqual(draws, ["overview"])
    assert.equal(state.revRevision, 2)
  } finally {
    env.restore()
  }
})

test("leaving a note field or changing retrieval status preserves the note without deciding a record", async () => {
  const env = setupDom()
  try {
    const a = await import("../app/js/review-actions.js")
    const state = { review: createExampleReview(), revRevision: 1, email: "reader@example.test", revTab:"screening",
      revStage:"ft", revFilter:"all", papers:[] }
    const ctx = { state, renderContent() {}, notify() {} }
    const record = state.review.records.find(r => r.ftDecision === "include")
    const html = reviewWorkspacePage(state)
    assert.match(html, new RegExp('data-note-rec="' + record.id + '" data-stage="ft"'))
    const writes = []
    globalThis.fetch = async (_url, opts) => {
      const {review, revision} = JSON.parse(opts.body)
      writes.push(review)
      return Response.json({review, revision:revision + 1})
    }
    const note = "Check supplement, page 6"
    await a.handleScreeningNoteChange({dataset:{noteRec:record.id, stage:"ft"}, value:note}, ctx)
    assert.equal(writes[0].decisionHistory.length, state.review.decisionHistory.length)
    assert.equal(writes[0].records.find(r => r.id === record.id).ftDecision, "include")
    await a.handleReviewAction("rev-retrieval", record.id + "|sought", ctx)
    const updated = writes[1].records.find(r => r.id === record.id)
    assert.equal(updated.ftNote, note)
    assert.equal(updated.ftDecision, "")
    assert.equal(updated.screenNotes, record.screenNotes)
  } finally {
    env.restore()
  }
})
