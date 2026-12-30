import test from "node:test"
import assert from "node:assert/strict"
import {
  addCustomField, addSearchRun, computeFlow, confirmDuplicate, createExampleReview,
  createReview, decideFullText, decideTitleAbstract, exportEvidenceCsv,
  exportReviewBackup, exportScreeningCsv, exportSearchesCsv, findReviewDuplicates,
  linkReportsToStudy, prismaFlowSvg, prismaFlowText, restoreReviewBackup,
  reviewAnalytics, saveEvidence, setRetrievalStatus, undoDuplicate,
  undoLastDecision, unlinkReportFromStudy, updateCriteria
} from "../app/js/review-model.js"
import { nextAction, reviewWorkspacePage, reviewsListPage } from "../app/js/reviews.js"
import { sidebar } from "../app/js/library.js"
import { sampleLibrary } from "../app/js/storage.js"

test("fictional acceptance scenario: 12 -> 2 dupes -> 10 -> 3 excl -> 7 -> 1 unavail -> 6 -> 2 excl -> 4 reports / 3 studies", () => {
  const demo = createExampleReview()
  const flow = computeFlow(demo)
  assert.equal(flow.identified, 12)
  assert.equal(flow.duplicatesRemoved, 2)
  assert.equal(flow.otherRemoved, 0)
  assert.equal(flow.screenedTotal, 10)
  assert.equal(flow.taExcluded, 3)
  assert.equal(flow.taPending, 0)
  assert.equal(flow.reportsSought, 7)
  assert.equal(flow.reportsUnavailable, 1)
  assert.equal(flow.ftAssessed, 6)
  assert.equal(flow.ftExcluded, 2)
  assert.equal(flow.ftExcludedReasons.length, 2)
  assert.equal(flow.includedReports, 4)
  assert.equal(flow.includedStudies, 3)
  assert.equal(flow.isDraft, false)

  // Undo one full-text exclusion -> pending count, diagram, and exports all update together.
  const exclRecord = demo.records.find(r => r.ftDecision === "exclude")
  const undone = undoLastDecision(demo, exclRecord.id)
  const f2 = computeFlow(undone)
  assert.equal(f2.ftExcluded, 1)
  assert.equal(f2.ftPending, 1)
  assert.equal(f2.isDraft, true)
  assert.match(prismaFlowSvg(undone, f2), /DRAFT/)
  assert.match(prismaFlowText(undone, f2), /Pending \/ unsure at full text: 1/)
  assert.match(exportScreeningCsv(undone), /pending/)
})

test("deduplication separates conclusive ID matches from ambiguous title suggestions and preserves provenance", () => {
  let rv = createReview({ title: "Dedup check" })
  rv = addSearchRun(rv, {
    source: "PubMed", query: "q1", totalFound: 500, displayedCount: 2, importMethod: "online",
    papers: [
      { id: "lib-1", title: "Plant canopy light", authors: "Smith, A.", year: "2022", doi: "10.1000/ABC" },
      { id: "lib-2", title: "Short study on soil moisture", authors: "Lee, B.", year: "2021" }
    ]
  })
  rv = addSearchRun(rv, {
    source: "OpenAlex", query: "q2", totalFound: null, displayedCount: 2, importMethod: "online",
    papers: [
      { id: "lib-3", title: "Plant canopy light.", authors: "Smith, A.", year: "2022", doi: "https://doi.org/10.1000/abc" },
      { id: "lib-4", title: "Short study on soil moisture!", authors: "Lee, B.", year: "2021" }
    ]
  })
  assert.equal(rv.searches[0].partial, true)
  assert.equal(rv.searches[1].partial, true)
  const pairs = findReviewDuplicates(rv)
  assert.equal(pairs.length, 2)
  assert.equal(pairs[0].conclusive, true)
  assert.deepEqual(pairs[0].reasons, ["DOI", "Title, year & author"])
  assert.equal(pairs[1].conclusive, false)
  assert.equal(pairs[1].reasons[0], "Title, year & author")

  rv = confirmDuplicate(rv, pairs[0].keep.id, pairs[0].duplicate.id, "DOI")
  const kept = rv.records.find(r => r.id === pairs[0].keep.id)
  assert.equal(kept.searchIds.length, 2)
  assert.equal(computeFlow(rv).duplicatesRemoved, 1)

  rv = undoDuplicate(rv, pairs[0].duplicate.id)
  assert.equal(computeFlow(rv).duplicatesRemoved, 0)
})

test("full-text exclusion requires a reason and changing an earlier decision clears dependent state without losing notes", () => {
  let rv = createReview({ title: "Screening rules" })
  rv = addSearchRun(rv, {
    source: "Manual", query: "test", totalFound: 1, displayedCount: 1,
    papers: [{ title: "Alpha trial", abstract: "A test" }]
  })
  const id = rv.records[0].id
  rv = decideTitleAbstract(rv, id, "include", { note: "Keep this note" })
  rv = setRetrievalStatus(rv, id, "retrieved")
  assert.throws(() => decideFullText(rv, id, "exclude", {}), /primary exclusion reason/)
  rv = decideFullText(rv, id, "exclude", { reason: "Wrong outcome" })
  assert.equal(computeFlow(rv).ftExcluded, 1)

  rv = decideTitleAbstract(rv, id, "exclude", { note: "Keep this note" })
  const rec = rv.records[0]
  assert.equal(rec.ftDecision, "")
  assert.equal(rec.retrievalStatus, "")
  assert.equal(rec.screenNotes, "Keep this note")
  assert.match(rec.reviewFlag, /Re-check/)
})

test("criteria updates record timestamped history and flag decided records", () => {
  let rv = createReview({ title: "Criteria tracking", inclusion: "Adults" })
  rv = addSearchRun(rv, {
    source: "Manual", query: "x", totalFound: 1, displayedCount: 1,
    papers: [{ title: "Study One" }]
  })
  rv = decideTitleAbstract(rv, rv.records[0].id, "include")
  rv = updateCriteria(rv, { inclusion: "University undergraduates" }, "reviewer@example.test")
  assert.equal(rv.criteriaHistory.length, 1)
  assert.equal(rv.records[0].reviewFlag, "Criteria changed after decision")
})

test("study linking counts multiple reports as one study and unlinking restores separate counts", () => {
  let rv = createReview({ title: "Study links" })
  rv = addSearchRun(rv, {
    source: "Manual", query: "x", totalFound: 2, displayedCount: 2,
    papers: [{ title: "Report A" }, { title: "Report B" }]
  })
  for (const r of rv.records) {
    rv = decideTitleAbstract(rv, r.id, "include")
    rv = setRetrievalStatus(rv, r.id, "retrieved")
    rv = decideFullText(rv, r.id, "include")
  }
  assert.equal(computeFlow(rv).includedStudies, 2)
  rv = linkReportsToStudy(rv, rv.records.map(r => r.id), "Shared cohort")
  assert.equal(computeFlow(rv).includedReports, 2)
  assert.equal(computeFlow(rv).includedStudies, 1)
  rv = unlinkReportFromStudy(rv, rv.records[0].id)
  assert.equal(computeFlow(rv).includedStudies, 2)
  assert.equal(rv.studies.length, 0)
})

test("exports neutralize spreadsheet formulas, escape markup, and mark evidence map gaps", () => {
  let rv = createExampleReview()
  rv = addCustomField(rv, "Funding")
  const customKey = rv.customFields[0].key
  rv = saveEvidence(rv, rv.records[0].id, { excerpt: "<script>alert(1)</script>", fields: { [customKey]: "=SUM(A1:A2)" } })
  const evCsv = exportEvidenceCsv(rv)
  assert.ok(evCsv.includes("'=SUM(A1:A2)"))
  const srchCsv = exportSearchesCsv(rv)
  assert.match(srchCsv, /Fictional Database A/)
  const svg = prismaFlowSvg(rv)
  assert.match(svg, /PRISMA 2020/)
  assert.doesNotMatch(svg, /<script>/)
  const map = reviewAnalytics(rv).evidenceMap
  assert.ok(map.matrix.length > 0)
  assert.ok(map.matrix.some(row => row.cells.some(c => c.count === 0)))
})

test("backup restoration remaps every internal ID and drops foreign paperId references", () => {
  const demo = createExampleReview()
  const raw = exportReviewBackup(demo)
  const restored = restoreReviewBackup(raw)
  assert.notEqual(restored.id, demo.id)
  assert.equal(restored.isExample, false)
  assert.equal(restored.records.length, demo.records.length)
  const oldIds = new Set(demo.records.map(r => r.id))
  for (const r of restored.records) {
    assert.ok(!oldIds.has(r.id))
    assert.equal(r.paperId, null)
    if (r.duplicateOf) assert.ok(restored.records.some(x => x.id === r.duplicateOf))
    if (r.studyId) assert.ok(restored.studies.some(s => s.id === r.studyId))
  }
  const f1 = computeFlow(demo)
  const f2 = computeFlow(restored)
  assert.equal(f2.includedReports, f1.includedReports)
  assert.equal(f2.includedStudies, f1.includedStudies)
  assert.equal(f2.duplicatesRemoved, f1.duplicatesRemoved)
  assert.throws(() => restoreReviewBackup("{}"), /Indexleaf review backup/)
})

test("Reviews UI renders sidebar entry, next action, conflict recovery, and escapes untrusted titles", () => {
  const base = { ...sampleLibrary(), section: "reviews", access: { current: "free", plans: { guest: { papers: 3 }, free: { papers: 30 }, pro: { papers: 500 } } } }
  assert.match(sidebar(base), /data-do="nav" data-id="reviews"/)
  assert.match(reviewsListPage(base), /Preview example review/)

  let rv = createExampleReview()
  rv.title = "<img src=x onerror=alert(1)>"
  const html = reviewWorkspacePage({ ...base, email: "r@example.test", review: rv, revTab: "overview", revConflict: true, revSaveStatus: "error" })
  assert.doesNotMatch(html, /<img src=x/)
  assert.match(html, /&lt;img src=x/)
  assert.match(html, /Conflict detected/)
  assert.match(html, /Copy my JSON/)
  assert.equal(nextAction(createExampleReview()).tab, "report")
})
