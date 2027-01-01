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

test("Keep both survives backup remapping and does not hide unrelated similar titles", () => {
  const rv = addSearchRun(createReview({title:"Kept pair"}), {
    papers: Array.from({length:3}, () => ({title:"A shared publication title"}))
  })
  const all = findReviewDuplicates(rv)
  rv.dismissedPairs = [all[0].id]
  const restored = restoreReviewBackup(exportReviewBackup(rv))
  assert.equal(findReviewDuplicates(restored).length, 2)
  assert.deepEqual(restored.dismissedPairs, [restored.records.slice(0,2).map(r => r.id).sort().join("|")])
})

test("a PICO-only change flags decisions and saves the structured criteria history", () => {
  const rv = createExampleReview()
  const changed = updateCriteria(rv, { structured: {population:"First-year students"} })
  assert.ok(computeFlow(changed).flaggedCount > 0)
  assert.deepEqual(changed.criteriaHistory.at(-1).fields, ["structured"])
  assert.equal(changed.criteriaHistory.at(-1).structured.population, "First-year students")
  assert.equal(nextAction(changed, computeFlow(changed), 0).filter, "flagged")
})

test("relinking one report preserves the remaining study across JSON round-trips", () => {
  const rv = createExampleReview()
  const ids = computeFlow(rv).ids.includedReports
  const grouped = linkReportsToStudy(rv, ids.slice(0, 3), "First group")
  const relinked = linkReportsToStudy(grouped, ids.slice(2), "Second group")
  assert.equal(relinked.studies.length, 2)
  assert.equal(computeFlow(restoreReviewBackup(exportReviewBackup(relinked))).includedStudies, 2)
})

test("contradictory legacy full-text data never counts unavailable reports twice", () => {
  const rv = createExampleReview()
  const missing = rv.records.find(r => r.retrievalStatus === "unavailable")
  missing.ftDecision = "include"
  missing.title = "Unavailable report marker"
  const f = computeFlow(rv)
  assert.equal(f.ftAssessed, 6)
  assert.equal(f.includedReports, 4)
  assert.doesNotMatch(exportEvidenceCsv(rv), /Unavailable report marker/)
  const record = rv.records.find(r => r.ftDecision === "include" && r.id !== missing.id)
  const pending = setRetrievalStatus(rv, record.id, "sought")
  assert.equal(nextAction(pending, computeFlow(pending), 0).stage, "ft")
})

test("PDF references without attachments stay PDF references in evidence and CSV", () => {
  const rv = createExampleReview()
  const id = computeFlow(rv).ids.includedReports[0]
  const updated = saveEvidence(rv, id, {sourceType:"pdf", sourcePage:34})
  const html = reviewWorkspacePage({review:updated, papers:[], revTab:"evidence", revStudyPick:[]})
  assert.match(html, /PDF p.34/)
  assert.match(exportEvidenceCsv(saveEvidence(updated, id, {sourcePage:null})), /PDF \(page unspecified\)/)
})

test("large review views are bounded while evidence CSV keeps all reports", () => {
  const rv = addSearchRun(createReview({title:"Bulk library"}), {
    papers: Array.from({length:5000}, () => ({title:"Identical imported work"}))
  })
  assert.equal(findReviewDuplicates(rv).length, 300)
  rv.records.forEach((record, i) => {
    record.taDecision = record.ftDecision = "include"
    rv.evidence[record.id] = {fields:{method:"Method " + i, outcome:"Outcome " + i}}
  })
  const {evidenceMap} = reviewAnalytics(rv)
  assert.equal(evidenceMap.truncated, true)
  assert.equal(evidenceMap.matrix.length, 50)
  assert.equal(evidenceMap.matrix[0].cells[0].count, 1)
  assert.equal(evidenceMap.matrix[0].cells.length, 50)
  const html = reviewWorkspacePage({review:rv, papers:[], revTab:"evidence", revEvidencePage:99})
  assert.match(html, /Reports 4951–5000 of 5000/)
  assert.equal((html.match(/data-rev-study=/g) || []).length, 50)
  assert.match(exportEvidenceCsv(rv), /Method 4999/)
})

test("undo detaches borrowed identifiers, search runs and PDF links after a chain of merges", () => {
  let rv = createReview({ title: "Multiple sources" })
  for (const [source, paper] of [
    ["A", {id:"primary"}],
    ["B", {id:"second", pmid:"1234"}],
    ["C", {id:"pdf", doi:"10.1000/example", abstract:"A later abstract", pdf:true, pages:["1", "2"]}]
  ]) rv = addSearchRun(rv, {source, papers:[{title:"Shared study title", ...paper}]})
  const [a,b,c] = rv.records
  rv = confirmDuplicate(rv, b.id, c.id)
  rv = confirmDuplicate(rv, a.id, b.id)
  assert.equal(rv.records[0].paperId, "pdf")
  assert.equal(rv.records[0].pageCount, 2)
  assert.equal(rv.records[0].searchIds.length, 3)
  const restored = restoreReviewBackup(exportReviewBackup(rv))
  const unmerged = undoDuplicate(restored, restored.records[2].id)
  assert.equal(unmerged.records[0].paperId, null)
  assert.equal(unmerged.records[0].doi, "")
  assert.deepEqual(unmerged.records[0].searchIds, [restored.searches[2].id, restored.searches[1].id])

  rv = undoDuplicate(rv, c.id)
  assert.equal(rv.records[0].pmid, "1234")
  assert.equal(rv.records[0].doi, "")
  assert.equal(rv.records[0].abstract, "")
  assert.equal(rv.records[0].paperId, "primary")
  assert.equal(rv.records[0].hasPdf, false)
  assert.equal(rv.records[0].pageCount, 0)
  rv = undoLastDecision(rv)
  assert.equal(rv.records[0].paperId, "pdf")
  rv = undoLastDecision(rv)
  assert.deepEqual(rv.records[0], a)
  assert.equal(rv.records[1].paperId, "pdf")
  rv = undoLastDecision(rv)
  assert.deepEqual(rv.records, [a,b,c])
})

test("imports cannot exceed the review record, search or UTF-8 storage limit", () => {
  const review = createReview({title:"Limits"})
  assert.throws(() => addSearchRun(review, {papers:Array(5001).fill({})}), /5,000/)
  assert.throws(() => addSearchRun({...review, searches:Array(200).fill({})}, {}), /200 saved searches/)
  assert.throws(() => addSearchRun(review, {papers:[{abstract:"α".repeat(5*1024*1024)}]}), /10 MB/)
  assert.deepEqual(review.records, [])
  assert.deepEqual(review.searches, [])
})
