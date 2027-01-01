// Pure domain logic for Indexleaf Reviews (no DOM required, unit-tested in Node).
import { doiKey, normalize } from "./analysis.js"

export const EXCLUSION_REASONS = [
  "Wrong population or setting",
  "Wrong intervention or exposure",
  "Wrong outcome",
  "Wrong study design",
  "Insufficient detail or protocol only",
  "Full text language not readable",
  "Other"
]

export const EVIDENCE_COLUMNS = [
  { key: "citation", label: "Citation", locked: true, defaultOn: true },
  { key: "question", label: "Research question", defaultOn: true },
  { key: "design", label: "Design", defaultOn: true },
  { key: "sample", label: "Sample / dataset", defaultOn: true },
  { key: "method", label: "Method", defaultOn: true },
  { key: "outcome", label: "Outcome", defaultOn: true },
  { key: "finding", label: "Main finding", defaultOn: true },
  { key: "limitations", label: "Limitations", defaultOn: true },
  { key: "notes", label: "Reviewer notes", defaultOn: true },
  { key: "dataset", label: "Dataset (comp.)", group: "computational", defaultOn: false },
  { key: "metric", label: "Evaluation metric", group: "computational", defaultOn: false },
  { key: "baseline", label: "Comparison method", group: "computational", defaultOn: false },
  { key: "validation", label: "Validation", group: "computational", defaultOn: false }
]

export const REVIEW_BACKUP_FORMAT = "Indexleaf-Review-1"
export const PRISMA_ATTRIBUTION = "Adapted from the PRISMA 2020 flow diagram (Page MJ et al., BMJ 2021;372:n71). Generating a diagram does not certify review quality."

export function nowIso() {
  return new Date().toISOString()
}

export function uid(prefix = "") {
  const raw = globalThis.crypto?.randomUUID
    ? globalThis.crypto.randomUUID()
    : `${Date.now().toString(16)}-${Math.random().toString(16).slice(2, 10)}`
  return prefix ? `${prefix}-${raw}` : raw
}

export function createReview({ title, question = "", structured = null, scope = "", objectives = "",
  dateRange = "", inclusion = "", exclusion = "", notes = "", isExample = false, id = uid("rev") } = {}) {
  const ts = nowIso()
  return {
    id,
    title: String(title || "Untitled review").trim(),
    question: String(question || "").trim(),
    questionMode: structured ? "structured" : "plain",
    structured: structured || { population: "", intervention: "", comparator: "", outcome: "" },
    scope: String(scope || "").trim(),
    objectives: String(objectives || "").trim(),
    dateRange: String(dateRange || "").trim(),
    inclusion: String(inclusion || "").trim(),
    exclusion: String(exclusion || "").trim(),
    notes: String(notes || "").trim(),
    criteriaHistory: [],
    dismissedPairs: [],
    searches: [],
    occurrences: [], // raw imported source occurrences preserving provenance
    records: [],     // canonical review records (one active per unique reference, duplicates linked)
    studies: [],     // explicit study groupings linking >=1 included report record
    decisionHistory: [],
    evidence: {},    // { [recordId]: { fields: {}, excerpt, interpretation, sourceType, sourcePage, sourceLabel, paperId } }
    customFields: [],// [{ key, label }]
    hiddenColumns: EVIDENCE_COLUMNS.filter(c => !c.defaultOn).map(c => c.key),
    isExample: !!isExample,
    lastStep: "overview",
    createdAt: ts,
    updatedAt: ts
  }
}

export function updateCriteria(review, patch, reviewer = "Local reader") {
  const changed = ["inclusion", "exclusion", "question", "dateRange", "scope"].filter(
    k => patch[k] !== undefined && String(patch[k]).trim() !== String(review[k] || "").trim()
  )
  if (patch.questionMode && patch.questionMode !== review.questionMode) changed.push("questionMode")
  if (patch.structured && Object.keys(patch.structured).some(k =>
    String(patch.structured[k]).trim() !== String(review.structured?.[k] || "").trim()
  )) changed.push("structured")
  const ts = nowIso()
  const next = { ...review, updatedAt: ts }
  for (const k of ["title", "question", "questionMode", "scope", "objectives", "dateRange", "inclusion", "exclusion", "notes"]) {
    if (patch[k] !== undefined) next[k] = typeof patch[k] === "string" ? patch[k].trim() : patch[k]
  }
  if (patch.structured) next.structured = { ...review.structured, ...patch.structured }
  if (changed.length) {
    next.criteriaHistory = [
      ...(review.criteriaHistory || []),
      { at: ts, reviewer, fields: changed, inclusion: next.inclusion, exclusion: next.exclusion,
        question: next.question, questionMode: next.questionMode, structured: next.structured,
        dateRange: next.dateRange, scope: next.scope }
    ]
    // Flag previously decided records so the reviewer knows to reconsider after criteria edits.
    next.records = review.records.map(r => {
      if (r.duplicateOf || r.otherRemoved) return r
      if (r.taDecision || r.ftDecision) {
        return { ...r, reviewFlag: "Criteria changed after decision" }
      }
      return r
    })
  }
  return next
}

export function clearReviewFlag(review, recordId) {
  return {
    ...review,
    updatedAt: nowIso(),
    records: review.records.map(r => r.id === recordId ? { ...r, reviewFlag: "" } : r)
  }
}

export function normalizeIdSet(rec = {}) {
  const doi = doiKey(rec.doi || "")
  const pmid = String(rec.pmid || "").trim().match(/^(?:PMID\s*:?\s*|https?:\/\/pubmed\.ncbi\.nlm\.nih\.gov\/)?([0-9]{1,10})\/?$/i)?.[1] || ""
  const openalex = /^W[0-9]{1,20}$/i.test(String(rec.openalex || "").trim())
    ? String(rec.openalex).trim().toUpperCase() : ""
  return { doi: /^10\.\d{4,9}\/\S+$/.test(doi) ? doi : "", pmid, openalex }
}

function makeRecordFromInput(paper, searchId, sourceLabel) {
  const ids = normalizeIdSet(paper)
  return {
    id: uid("rec"),
    paperId: paper.id || null,
    title: String(paper.title || "Untitled").trim(),
    authors: String(paper.authors || "").trim(),
    year: String(paper.year || "").trim(),
    journal: String(paper.journal || "").trim(),
    abstract: String(paper.abstract || "").trim(),
    doi: ids.doi,
    pmid: ids.pmid,
    openalex: ids.openalex,
    source: String(sourceLabel || paper.source || "Library").trim(),
    searchIds: searchId ? [searchId] : [],
    hasPdf: !!paper.pdf,
    pageCount: Array.isArray(paper.pages) ? paper.pages.length : 0,
    duplicateOf: null,
    duplicateReason: "",
    duplicateConfirmed: false,
    otherRemoved: false,
    otherRemovalReason: "",
    taDecision: "",        // "", "include", "exclude", "unsure"
    taReason: "",
    retrievalStatus: "",   // "", "sought", "retrieved", "unavailable"
    ftDecision: "",        // "", "include", "exclude", "unsure"
    ftReason: "",
    ftNote: "",
    screenNotes: "",
    reviewFlag: "",
    studyId: null,
    addedAt: nowIso()
  }
}

// Recompute from counts so backups created before selective import was tracked stay honest.
export function partialSearch(run) {
  const { totalFound, displayedCount, importedCount } = run
  return run.partial === true || !Number.isInteger(totalFound) || totalFound < 0 ||
    displayedCount !== totalFound || importedCount !== totalFound
}

export function addSearchRun(review, {
  source, query, filters = "", totalFound = null, displayedCount = null,
  importedCount = 0, importMethod = "online", notes = "", papers = [], at = nowIso(), id = uid("srch")
}) {
  // Reject oversized imports before replacing a usable review with an unsavable draft.
  if (review.searches.length >= 200) throw Error("A review supports up to 200 saved searches.")
  if (review.records.length + papers.length > 5000) {
    throw Error("A review supports up to 5,000 records. Import fewer citations or start a new review.")
  }
  const entry = {
    id,
    source: String(source || "Manual").trim(),
    query: String(query || "").trim(),
    filters: String(filters || "").trim(),
    at,
    totalFound: Number.isInteger(totalFound) && totalFound >= 0 ? totalFound : null,
    displayedCount: Number.isInteger(displayedCount) && displayedCount >= 0 ? displayedCount : null,
    importedCount: papers.length || Math.max(0, Number(importedCount) || 0),
    importMethod, // "online", "file", "library", "manual"
    notes: String(notes || "").trim()
  }
  entry.partial = partialSearch(entry)
  const occurrences = [...review.occurrences]
  const records = [...review.records]
  for (const paper of papers) {
    const rec = makeRecordFromInput(paper, id, entry.source)
    records.push(rec)
    occurrences.push({
      id: uid("occ"),
      searchId: id,
      recordId: rec.id,
      paperId: rec.paperId,
      source: entry.source,
      title: rec.title,
      doi: rec.doi,
      pmid: rec.pmid,
      openalex: rec.openalex,
      at
    })
  }
  const next = { ...review, searches: [entry, ...review.searches], occurrences, records, updatedAt: nowIso() }
  if (new Blob([JSON.stringify(next)]).size > 10 * 1024 * 1024) {
    throw Error("This import would exceed the 10 MB review limit. Import fewer citations or start a new review.")
  }
  return next
}

// Identify conclusive ID matches and ambiguous title/year/author suggestions without auto-merging.
export const DUPLICATE_BATCH = 300

export function findReviewDuplicates(review, dismissedPairs = review.dismissedPairs || []) {
  const active = review.records.filter(r => !r.duplicateOf && !r.otherRemoved)
  const dismissed = new Set(dismissedPairs)
  const byKey = new Map()
  const pairs = new Map()

  function addPair(a, b, reason, conclusive) {
    const id = a.id < b.id ? `${a.id}|${b.id}` : `${b.id}|${a.id}`
    if (dismissed.has(id)) return
    let pair = pairs.get(id)
    if (!pair) {
      pair = { id, keep: a, duplicate: b, reasons: [], conclusive: false }
      pairs.set(id, pair)
    }
    if (!pair.reasons.includes(reason)) pair.reasons.push(reason)
    if (conclusive) pair.conclusive = true
  }

  // Work in bounded batches even for a file containing thousands of identical citations.
  candidates: for (const r of active) {
    const idKeys = [
      ["DOI", r.doi, true],
      ["PMID", r.pmid, true],
      ["OpenAlex", r.openalex, true]
    ]
    for (const [label, val, conclusive] of idKeys) {
      if (!val) continue
      const k = `${label}|${val}`
      const prev = byKey.get(k) || []
      for (const other of prev) {
        addPair(other, r, label, conclusive)
        if (pairs.size >= DUPLICATE_BATCH) break candidates
      }
      prev.push(r)
      byKey.set(k, prev)
    }
    const normTitle = normalize(r.title || "")
    if (normTitle.length >= 12) {
      const tk = `Title|${normTitle}`
      const prev = byKey.get(tk) || []
      for (const other of prev) {
        const sameYear = r.year && other.year && r.year === other.year
        const firstAuthorA = normalize(String(other.authors || "").split(/[;,]/)[0])
        const firstAuthorB = normalize(String(r.authors || "").split(/[;,]/)[0])
        const sameAuthor = firstAuthorA && firstAuthorB && firstAuthorA === firstAuthorB
        const reason = sameYear && sameAuthor ? "Title, year & author"
          : sameYear ? "Title & year" : "Similar title"
        addPair(other, r, reason, false)
        if (pairs.size >= DUPLICATE_BATCH) break candidates
      }
      prev.push(r)
      byKey.set(tk, prev)
    }
  }
  return [...pairs.values()].sort((a, b) => Number(b.conclusive) - Number(a.conclusive))
}

function snapshotRecordState(r) {
  return {
    taDecision: r.taDecision || "",
    retrievalStatus: r.retrievalStatus || "",
    ftDecision: r.ftDecision || "",
    ftReason: r.ftReason || "",
    ftNote: r.ftNote || "",
    screenNotes: r.screenNotes || "",
    reviewFlag: r.reviewFlag || "",
    studyId: r.studyId || null,
    duplicateOf: r.duplicateOf || null,
    duplicateReason: r.duplicateReason || "",
    duplicateConfirmed: !!r.duplicateConfirmed
  }
}

// Keep original source links separate from data borrowed from duplicate records.
// Recompute only the affected chain so undoing B in A <- B <- C works in either order.
const mergeFields = ["doi", "pmid", "openalex", "abstract"]

function refreshMergedSources(records, keepId) {
  const byId = new Map(records.map(r => [r.id, r]))
  const children = new Map()
  for (const r of records) {
    if (!r.duplicateOf) continue
    if (!children.has(r.duplicateOf)) children.set(r.duplicateOf, [])
    children.get(r.duplicateOf).push(r.id)
  }
  const seen = new Set()
  while (byId.has(keepId) && !seen.has(keepId)) {
    seen.add(keepId)
    const keep = byId.get(keepId)
    const original = keep.beforeMerge || {
      searchIds: keep.searchIds || [], paperId: keep.paperId || null,
      hasPdf: !!keep.hasPdf, pageCount: keep.pageCount || 0,
      missing: mergeFields.filter(key => !keep[key])
    }
    const merged = { ...keep, searchIds: original.searchIds, paperId: original.paperId,
      hasPdf: original.hasPdf, pageCount: original.pageCount }
    for (const key of mergeFields) if (original.missing.includes(key)) merged[key] = ""
    const sources = new Set(original.searchIds)
    for (const childId of children.get(keepId) || []) {
      const child = byId.get(childId)
      for (const sid of child.searchIds || []) sources.add(sid)
      for (const key of mergeFields) if (!merged[key] && child[key]) merged[key] = child[key]
      // Never pair a PDF's page count with the ID of a different attachment.
      if (child.paperId && (!merged.paperId || (!merged.hasPdf && child.hasPdf))) {
        merged.paperId = child.paperId
        merged.hasPdf = !!child.hasPdf
        merged.pageCount = child.pageCount || 0
      }
    }
    merged.searchIds = [...sources]
    if (children.has(keepId)) merged.beforeMerge = original
    else delete merged.beforeMerge
    byId.set(keepId, merged)
    keepId = keep.duplicateOf
  }
  return records.map(r => byId.get(r.id))
}

// Mark a record as duplicate of another inside this review (never touches library papers).
export function confirmDuplicate(review, keepId, duplicateId, reason = "Confirmed match") {
  if (keepId === duplicateId) return review
  const keep = review.records.find(r => r.id === keepId && !r.duplicateOf)
  const dup = review.records.find(r => r.id === duplicateId && !r.duplicateOf)
  if (!keep || !dup) return review
  const prevState = snapshotRecordState(dup)
  const records = review.records.map(r => r.id === duplicateId
    ? { ...r, duplicateOf: keepId, duplicateReason: reason, duplicateConfirmed: true } : r)
  return {
    ...review,
    records: refreshMergedSources(records, keepId),
    decisionHistory: [
      { id: uid("hist"), recordId: duplicateId, stage: "dedup", reviewer: "Reviewer", from: "unique", to: `duplicate:${keepId}`, reason, prevState, at: nowIso() },
      ...review.decisionHistory
    ],
    updatedAt: nowIso()
  }
}

export function undoDuplicate(review, duplicateId) {
  const dup = review.records.find(r => r.id === duplicateId && r.duplicateOf)
  if (!dup) return review
  const prevState = snapshotRecordState(dup)
  return {
    ...review,
    records: refreshMergedSources(review.records.map(r => r.id === duplicateId
      ? { ...r, duplicateOf: null, duplicateReason: "", duplicateConfirmed: false } : r), dup.duplicateOf),
    decisionHistory: [
      { id: uid("hist"), recordId: duplicateId, stage: "dedup", reviewer: "Reviewer", from: `duplicate:${dup.duplicateOf}`, to: "unique", reason: "Undo duplicate", prevState, at: nowIso() },
      ...review.decisionHistory
    ],
    updatedAt: nowIso()
  }
}

export function setOtherRemoval(review, recordId, removed, reason = "") {
  return {
    ...review,
    records: review.records.map(r => r.id === recordId
      ? { ...r, otherRemoved: !!removed, otherRemovalReason: removed ? String(reason || "Removed before screening").trim() : "" }
      : r),
    updatedAt: nowIso()
  }
}

export function decideTitleAbstract(review, recordId, decision, { reviewer = "Local reader", note } = {}) {
  if (!["include", "exclude", "unsure", ""].includes(decision)) throw Error("Invalid screening decision.")
  const rec = review.records.find(r => r.id === recordId)
  if (!rec) return review
  const prev = rec.taDecision || ""
  const prevState = snapshotRecordState(rec)
  const ts = nowIso()
  const invalidatedFt = decision !== "include" && (rec.ftDecision || rec.retrievalStatus)
  const records = review.records.map(r => {
    if (r.id !== recordId) return r
    const next = {
      ...r,
      taDecision: decision,
      screenNotes: note !== undefined ? String(note) : r.screenNotes,
      reviewFlag: invalidatedFt ? "Re-check: earlier screening decision changed" : ""
    }
    if (decision === "include" && !next.retrievalStatus) {
      next.retrievalStatus = "sought"
    } else if (decision !== "include") {
      // Clear dependent eligibility state from active totals without deleting notes or history.
      next.retrievalStatus = ""
      next.ftDecision = ""
      next.ftReason = ""
      next.studyId = null
    }
    return next
  })
  return {
    ...review,
    records,
    decisionHistory: [
      { id: uid("hist"), recordId, stage: "ta", reviewer, from: prev || "pending", to: decision || "pending", reason: note ? String(note).slice(0, 120) : "", prevState, at: ts },
      ...review.decisionHistory
    ],
    updatedAt: ts
  }
}

export function setRetrievalStatus(review, recordId, status, { reviewer = "Local reader", note = "" } = {}) {
  if (!["sought", "retrieved", "unavailable", ""].includes(status)) throw Error("Invalid retrieval status.")
  const rec = review.records.find(r => r.id === recordId)
  if (!rec || rec.taDecision !== "include") return review
  const prev = rec.retrievalStatus || ""
  const prevState = snapshotRecordState(rec)
  const ts = nowIso()
  const records = review.records.map(r => {
    if (r.id !== recordId) return r
    const next = { ...r, retrievalStatus: status }
    if (status !== "retrieved") {
      next.ftDecision = ""
      next.ftReason = ""
      next.studyId = null
    }
    return next
  })
  return {
    ...review,
    records,
    decisionHistory: [
      { id: uid("hist"), recordId, stage: "retrieval", reviewer, from: prev || "none", to: status || "none", reason: note, prevState, at: ts },
      ...review.decisionHistory
    ],
    updatedAt: ts
  }
}

export function decideFullText(review, recordId, decision, { reason = "", note, reviewer = "Local reader" } = {}) {
  if (!["include", "exclude", "unsure", ""].includes(decision)) throw Error("Invalid full-text decision.")
  if (decision === "exclude" && !String(reason || "").trim()) {
    throw Error("Choose a primary exclusion reason for full-text exclusion.")
  }
  const rec = review.records.find(r => r.id === recordId)
  if (!rec || rec.taDecision !== "include") return review
  const prev = rec.ftDecision || ""
  const prevState = snapshotRecordState(rec)
  const ts = nowIso()
  const records = review.records.map(r => {
    if (r.id !== recordId) return r
    return {
      ...r,
      retrievalStatus: decision ? "retrieved" : r.retrievalStatus,
      ftDecision: decision,
      ftReason: decision === "exclude" ? String(reason).trim() : "",
      ftNote: note !== undefined ? String(note).trim() : (r.ftNote || ""),
      reviewFlag: "",
      studyId: decision === "include" ? r.studyId : null
    }
  })
  return {
    ...review,
    records,
    decisionHistory: [
      { id: uid("hist"), recordId, stage: "ft", reviewer, from: prev || "pending", to: decision || "pending", reason: decision === "exclude" ? String(reason).trim() : "", note: String(note || "").slice(0, 120), prevState, at: ts },
      ...review.decisionHistory
    ],
    updatedAt: ts
  }
}

export function undoLastDecision(review, recordId = null) {
  const idx = review.decisionHistory.findIndex(h =>
    !h.undone &&
    (h.stage === "ta" || h.stage === "ft" || h.stage === "retrieval" || h.stage === "dedup") &&
    (!recordId || h.recordId === recordId)
  )
  if (idx < 0) return review
  const entry = review.decisionHistory[idx]
  const ts = nowIso()
  const records = review.records.map(r => {
    if (r.id !== entry.recordId) return r
    if (entry.prevState && typeof entry.prevState === "object") {
      return {
        ...r,
        taDecision: entry.prevState.taDecision || "",
        retrievalStatus: entry.prevState.retrievalStatus || "",
        ftDecision: entry.prevState.ftDecision || "",
        ftReason: entry.prevState.ftReason || "",
        ftNote: entry.prevState.ftNote || "",
        screenNotes: entry.prevState.screenNotes || "",
        reviewFlag: entry.prevState.reviewFlag || "",
        studyId: entry.prevState.studyId || null,
        duplicateOf: entry.prevState.duplicateOf || null,
        duplicateReason: entry.prevState.duplicateReason || "",
        duplicateConfirmed: !!entry.prevState.duplicateConfirmed
      }
    }
    // Fallback for legacy history entries saved before prevState snapshots were added.
    if (entry.stage === "dedup") {
      if (typeof entry.to === "string" && entry.to.startsWith("duplicate:")) {
        return { ...r, duplicateOf: null, duplicateReason: "", duplicateConfirmed: false }
      }
      if (typeof entry.from === "string" && entry.from.startsWith("duplicate:")) {
        return { ...r, duplicateOf: entry.from.slice("duplicate:".length) || null, duplicateReason: entry.reason || "Confirmed", duplicateConfirmed: true }
      }
      return r
    }
    if (entry.stage === "ta") {
      return { ...r, taDecision: entry.from === "pending" ? "" : entry.from, reviewFlag: "" }
    }
    if (entry.stage === "retrieval") {
      return { ...r, retrievalStatus: entry.from === "none" ? "" : entry.from, reviewFlag: "" }
    }
    if (entry.stage === "ft") {
      return {
        ...r,
        ftDecision: entry.from === "pending" ? "" : entry.from,
        ftReason: entry.from === "exclude" ? r.ftReason : "",
        reviewFlag: ""
      }
    }
    return r
  })
  // Preserve the full audit trail: mark the reversed entry undone and append an undo log item.
  const markedHistory = review.decisionHistory.map((h, i) => i === idx ? { ...h, undone: true } : h)
  const auditEntry = {
    id: uid("hist"),
    recordId: entry.recordId,
    stage: "undo",
    reviewer: entry.reviewer || "Local reader",
    from: entry.to,
    to: entry.from,
    reason: `Undid ${entry.stage} change`,
    undoneEntryId: entry.id,
    at: ts
  }
  const target = entry.stage === "dedup" && (entry.prevState?.duplicateOf ||
    review.records.find(r => r.id === entry.recordId)?.duplicateOf)
  return { ...review, records: target ? refreshMergedSources(records, target) : records,
    decisionHistory: [auditEntry, ...markedHistory], updatedAt: ts }
}

// Explicit study grouping: multiple reports can link to one study without collapsing records.
export function linkReportsToStudy(review, recordIds, label = "") {
  const ids = [...new Set(recordIds)]
  const selected = new Set(ids)
  const included = review.records.filter(r => selected.has(r.id) && isIncludedReport(r))
  if (included.length < 2) throw Error("Select at least two included reports to link to one study.")
  const studyId = uid("std")
  const studyName = String(label || included[0].title.slice(0, 60)).trim()
  const idSet = new Set(included.map(r => r.id))
  const previous = new Set(included.map(r => r.studyId).filter(Boolean))
  const remaining = new Map()
  for (const r of review.records) {
    if (previous.has(r.studyId) && !idSet.has(r.id)) {
      remaining.set(r.studyId, (remaining.get(r.studyId) || 0) + 1)
    }
  }
  const retired = new Set([...previous].filter(id => !(remaining.get(id) >= 2)))
  const studies = [
    ...review.studies.filter(s => !retired.has(s.id)),
    { id: studyId, label: studyName, createdAt: nowIso() }
  ]
  const records = review.records.map(r => idSet.has(r.id) ? { ...r, studyId }
    : retired.has(r.studyId) ? { ...r, studyId: null } : r)
  return { ...review, studies, records, updatedAt: nowIso() }
}

export function unlinkReportFromStudy(review, recordId) {
  const target = review.records.find(r => r.id === recordId)
  if (!target?.studyId) return review
  const oldStudyId = target.studyId
  const records = review.records.map(r => r.id === recordId ? { ...r, studyId: null } : r)
  const remaining = records.filter(r => r.studyId === oldStudyId)
  // If fewer than 2 reports remain in the study link, clean up the orphan label (record stays included).
  const finalRecords = remaining.length < 2
    ? records.map(r => r.studyId === oldStudyId ? { ...r, studyId: null } : r)
    : records
  const studies = remaining.length < 2
    ? review.studies.filter(s => s.id !== oldStudyId)
    : review.studies
  return { ...review, studies, records: finalRecords, updatedAt: nowIso() }
}

export function saveEvidence(review, recordId, patch) {
  const current = review.evidence[recordId] || {
    fields: {}, excerpt: "", interpretation: "", sourceType: "abstract", sourcePage: null, sourceLabel: ""
  }
  const fields = { ...current.fields, ...(patch.fields || {}) }
  return {
    ...review,
    evidence: {
      ...review.evidence,
      [recordId]: {
        ...current,
        ...patch,
        fields,
        updatedAt: nowIso()
      }
    },
    updatedAt: nowIso()
  }
}

export function addCustomField(review, label) {
  const clean = String(label || "").trim().slice(0, 48)
  if (!clean) throw Error("Enter a field name.")
  const key = "custom_" + normalize(clean).replace(/\s+/g, "_").slice(0, 32)
  if ((review.customFields || []).some(f => f.key === key) || EVIDENCE_COLUMNS.some(c => c.key === key)) {
    throw Error("That column already exists.")
  }
  return {
    ...review,
    customFields: [...(review.customFields || []), { key, label: clean }],
    updatedAt: nowIso()
  }
}

// Single source of truth for both the Screening UI queue and keyboard shortcuts.
export function screeningQueue(review, stage = "ta", filter = "pending") {
  if (!review) return []
  return (review.records || [])
    .filter(r => !r.duplicateOf && !r.otherRemoved)
    .filter(r => stage === "ta" ? true : r.taDecision === "include")
    .filter(r => {
      if (filter === "all") return true
      if (filter === "flagged") return !!r.reviewFlag
      if (stage === "ta") {
        return filter === "pending" ? (!r.taDecision || r.taDecision === "unsure") : r.taDecision === filter
      }
      if (filter === "unavailable") return r.retrievalStatus === "unavailable"
      if (filter === "pending") return r.retrievalStatus !== "unavailable" && (!r.ftDecision || r.ftDecision === "unsure")
      return r.retrievalStatus !== "unavailable" && r.ftDecision === filter
    })
}

// Single authoritative PRISMA 2020 flow calculation. Never allow manual overrides of derived totals.
export function isIncludedReport(r) {
  return !r.duplicateOf && !r.otherRemoved && r.taDecision === "include" &&
    r.retrievalStatus !== "unavailable" && r.ftDecision === "include"
}

export function computeFlow(review) {
  const records = review.records || []
  const identified = records.length
  const duplicatesRemoved = records.filter(r => !!r.duplicateOf)
  const otherRemoved = records.filter(r => !r.duplicateOf && r.otherRemoved)
  const screenedQueue = records.filter(r => !r.duplicateOf && !r.otherRemoved)

  const taIncluded = screenedQueue.filter(r => r.taDecision === "include")
  const taExcluded = screenedQueue.filter(r => r.taDecision === "exclude")
  const taUnsure = screenedQueue.filter(r => r.taDecision === "unsure")
  const taPending = screenedQueue.filter(r => !r.taDecision)

  const reportsSought = taIncluded
  const reportsUnavailable = taIncluded.filter(r => r.retrievalStatus === "unavailable")
  const reportsRetrieved = taIncluded.filter(r => r.retrievalStatus !== "unavailable" &&
    (r.retrievalStatus === "retrieved" || r.ftDecision))
  const reportsRetrievalPending = taIncluded.filter(r => (!r.retrievalStatus || r.retrievalStatus === "sought") && !r.ftDecision)

  const ftAssessed = reportsRetrieved
  const ftExcluded = ftAssessed.filter(r => r.ftDecision === "exclude")
  const ftUnsure = ftAssessed.filter(r => r.ftDecision === "unsure")
  const ftPending = ftAssessed.filter(r => !r.ftDecision)
  const includedReports = ftAssessed.filter(r => r.ftDecision === "include")

  // Distinct studies: each linked studyId counts once; each unlinked report counts as its own study.
  const studyKeys = new Set(includedReports.map(r => r.studyId || `single:${r.id}`))
  const excludedReasons = new Map()
  for (const r of ftExcluded) {
    const reason = r.ftReason || "Unspecified"
    excludedReasons.set(reason, (excludedReasons.get(reason) || 0) + 1)
  }

  const flaggedCount = screenedQueue.filter(r => !!r.reviewFlag).length
  const warnings = []
  if (identified !== duplicatesRemoved.length + otherRemoved.length + screenedQueue.length) {
    warnings.push("Identification totals do not balance.")
  }
  if (taIncluded.length !== reportsUnavailable.length + reportsRetrieved.length + reportsRetrievalPending.length) {
    warnings.push("Report retrieval totals do not balance.")
  }
  if (ftAssessed.length !== includedReports.length + ftExcluded.length + ftUnsure.length + ftPending.length) {
    warnings.push("Full-text eligibility totals do not balance.")
  }
  if ((review.searches || []).some(partialSearch)) {
    warnings.push("Some searches have missing results, selective imports or unknown totals.")
  }
  if (flaggedCount) {
    warnings.push(`${flaggedCount} ${flaggedCount === 1 ? "decision needs" : "decisions need"} reconsideration after recent changes.`)
  }
  if (!identified) {
    warnings.push("Add records before completing this review.")
  }

  const isDraft = warnings.length > 0 || taPending.length > 0 || taUnsure.length > 0 ||
    reportsRetrievalPending.length > 0 || ftPending.length > 0 || ftUnsure.length > 0

  return {
    isDraft,
    warnings,
    identified,
    duplicatesRemoved: duplicatesRemoved.length,
    otherRemoved: otherRemoved.length,
    screenedTotal: screenedQueue.length,
    taScreenedDecided: taIncluded.length + taExcluded.length,
    taExcluded: taExcluded.length,
    taUnsure: taUnsure.length,
    taPending: taPending.length,
    reportsSought: reportsSought.length,
    reportsUnavailable: reportsUnavailable.length,
    reportsRetrievalPending: reportsRetrievalPending.length,
    ftAssessed: ftAssessed.length,
    ftScreenedDecided: includedReports.length + ftExcluded.length,
    ftExcluded: ftExcluded.length,
    ftExcludedReasons: [...excludedReasons].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])),
    ftUnsure: ftUnsure.length,
    ftPending: ftPending.length,
    includedReports: includedReports.length,
    includedStudies: studyKeys.size,
    flaggedCount,
    ids: {
      identified: records.map(r => r.id),
      duplicatesRemoved: duplicatesRemoved.map(r => r.id),
      otherRemoved: otherRemoved.map(r => r.id),
      screened: screenedQueue.map(r => r.id),
      taExcluded: taExcluded.map(r => r.id),
      taPending: [...taPending, ...taUnsure].map(r => r.id),
      reportsSought: reportsSought.map(r => r.id),
      reportsUnavailable: reportsUnavailable.map(r => r.id),
      reportsRetrievalPending: reportsRetrievalPending.map(r => r.id),
      ftAssessed: ftAssessed.map(r => r.id),
      ftExcluded: ftExcluded.map(r => r.id),
      ftPending: [...reportsRetrievalPending, ...ftPending, ...ftUnsure].map(r => r.id),
      includedReports: includedReports.map(r => r.id)
    }
  }
}

export function reviewAnalytics(review) {
  const active = review.records.filter(r => !r.duplicateOf && !r.otherRemoved)
  const countBy = (list, fn) => {
    const map = new Map()
    for (const item of list) {
      const k = String(fn(item) || "Unspecified")
      map.set(k, (map.get(k) || 0) + 1)
    }
    return [...map].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
  }
  const missing = {
    abstract: active.filter(r => !r.abstract).length,
    doi: active.filter(r => !r.doi).length,
    year: active.filter(r => !r.year).length,
    journal: active.filter(r => !r.journal).length,
    authors: active.filter(r => !r.authors).length
  }
  // Count once per report. A sparse map avoids rescanning all records for each cell.
  const counts = new Map(), labels = new Set()
  for (const r of active) {
    if (!isIncludedReport(r)) continue
    const { method, outcome } = review.evidence[r.id]?.fields || {}
    if (outcome) labels.add(outcome)
    if (!method) continue
    if (!counts.has(method)) counts.set(method, new Map())
    const row = counts.get(method)
    if (outcome) row.set(outcome, (row.get(outcome) || 0) + 1)
  }
  // Bound the on-screen grid only. The CSV retains every field and row.
  const methods = [...counts.keys()].sort().slice(0, 50)
  const outcomes = [...labels].sort().slice(0, 50)
  const truncated = counts.size > methods.length || labels.size > outcomes.length
  const matrix = methods.map(method => ({
    method, cells: outcomes.map(outcome => ({outcome, count: counts.get(method).get(outcome) || 0}))
  }))
  return {
    totalActive: active.length,
    byYear: countBy(active, r => r.year).sort((a, b) => (Number(b[0]) || 0) - (Number(a[0]) || 0)),
    byJournal: countBy(active, r => r.journal),
    bySource: countBy(active, r => r.source),
    byReason: countBy(active.filter(r => r.ftDecision === "exclude"), r => r.ftReason),
    missing,
    evidenceMap: { methods, outcomes, matrix, truncated }
  }
}

function escXml(s) {
  return String(s ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;").replaceAll('"', "&quot;")
}

export function prismaFlowText(review, flow = computeFlow(review)) {
  const taAwaiting = flow.taPending + flow.taUnsure
  const ftAwaiting = flow.ftPending + flow.ftUnsure
  const lines = [
    `PRISMA 2020 Flow Summary — ${review.title}${flow.isDraft ? " [DRAFT]" : ""}`,
    `Research question: ${review.question || "Not entered"}`,
    "",
    "IDENTIFICATION",
    `- Records identified from databases and registers: ${flow.identified}`,
    `- Duplicate records removed before screening: ${flow.duplicatesRemoved}`,
    `- Records removed for other reasons: ${flow.otherRemoved}`,
    "",
    "SCREENING",
    `- Title/abstract queue total: ${flow.screenedTotal} (${flow.taScreenedDecided} decided, ${taAwaiting} awaiting screening/unsure)`,
    `- Records excluded at title/abstract: ${flow.taExcluded}`,
    `- Pending / unsure at title/abstract: ${taAwaiting}`,
    `- Reports sought for retrieval: ${flow.reportsSought} (${flow.reportsRetrievalPending} awaiting retrieval)`,
    `- Reports not retrieved: ${flow.reportsUnavailable}`,
    `- Reports assessed for eligibility (full text): ${flow.ftAssessed} (${flow.ftScreenedDecided} decided, ${ftAwaiting} awaiting decision/unsure)`,
    `- Reports excluded at full text: ${flow.ftExcluded}`
  ]
  for (const [reason, n] of flow.ftExcludedReasons) lines.push(`    * ${reason}: ${n}`)
  lines.push(
    `- Pending / unsure at full text: ${ftAwaiting}`,
    "",
    "INCLUDED",
    `- Studies included in review: ${flow.includedStudies}`,
    `- Reports of included studies: ${flow.includedReports}`,
    "",
    `Note: ${PRISMA_ATTRIBUTION}`
  )
  return lines.join("\n")
}

export function prismaFlowSvg(review, flow = computeFlow(review)) {
  const wrapReason = (label, n) => {
    const full = `${label}: n = ${n}`
    if (full.length <= 46) return [full]
    const cut = full.lastIndexOf(" ", 44)
    const split = cut > 12 ? cut : 44
    return [full.slice(0, split), full.slice(split).trim()]
  }
  const reasonLines = flow.ftExcludedReasons.slice(0, 4).flatMap(([r, n]) => wrapReason(r, n))
  if (flow.ftExcludedReasons.length > 4) reasonLines.push(`+${flow.ftExcludedReasons.length - 4} more reasons`)
  const box = (x, y, w, h, lines, fill = "#ffffff", stroke = "#9bb8ab", bodySize = 11) => {
    const text = lines.map((line, i) =>
      `<text x="${x + 12}" y="${y + 22 + i * 16}" font-size="${i === 0 ? 12 : bodySize}" font-weight="${i === 0 ? 600 : 400}" fill="#192c28">${escXml(line)}</text>`
    ).join("")
    return `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="8" fill="${fill}" stroke="${stroke}" stroke-width="1.3"/>${text}`
  }
  const arrow = (x1, y1, x2, y2) =>
    `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="#4b6b5f" stroke-width="1.4" marker-end="url(#pf-arr)"/>`

  const exclH = Math.max(74, 42 + (reasonLines.length + 1) * 16)
  const bottomY = Math.max(418, 322 + exclH + 22)
  const svgH = Math.max(520, bottomY + 102)
  const bandH = bottomY - 22 - 144

  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 ${svgH}" width="760" height="${svgH}" role="img" aria-label="PRISMA 2020 flow diagram for ${escXml(review.title)}" font-family="DM Sans, Arial, sans-serif">
  <defs><marker id="pf-arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 1L10 5L0 9z" fill="#4b6b5f"/></marker></defs>
  <rect width="760" height="${svgH}" fill="#fbfcfb"/>
  <text x="20" y="24" font-size="13" font-weight="700" fill="#12614f">PRISMA 2020 Flow Diagram${flow.isDraft ? " · DRAFT" : ""}</text>
  <rect x="16" y="42" width="26" height="74" rx="5" fill="#e2f0e9"/>
  <text x="33" y="79" font-size="9.5" font-weight="700" fill="#12614f" text-anchor="middle" transform="rotate(-90 33 79)">IDENTIFICATION</text>
  <rect x="16" y="144" width="26" height="${bandH}" rx="5" fill="#e2f0e9"/>
  <text x="33" y="${144 + bandH / 2}" font-size="10" font-weight="700" fill="#12614f" text-anchor="middle" transform="rotate(-90 33 ${144 + bandH / 2})">SCREENING</text>
  <rect x="16" y="${bottomY}" width="26" height="62" rx="5" fill="#12614f"/>
  <text x="33" y="${bottomY + 31}" font-size="9.5" font-weight="700" fill="#fff" text-anchor="middle" transform="rotate(-90 33 ${bottomY + 31})">INCLUDED</text>

  ${box(58, 42, 300, 74, ["Records identified from:", `Databases & registers (n = ${flow.identified})`, `Search runs logged (n = ${review.searches.length})`])}
  ${box(412, 42, 326, 74, ["Records removed before screening:", `Duplicate records (n = ${flow.duplicatesRemoved})`, `Removed for other reasons (n = ${flow.otherRemoved})`], "#f5f8f6")}
  ${arrow(358, 79, 410, 79)}
  ${arrow(208, 116, 208, 142)}

  ${box(58, 144, 300, 68, ["Records screened", `(n = ${flow.screenedTotal}) · ${flow.taScreenedDecided} decided`, `Awaiting / unsure (n = ${flow.taPending + flow.taUnsure})`])}
  ${box(412, 144, 326, 68, ["Records excluded", `(n = ${flow.taExcluded})`], "#f5f8f6")}
  ${arrow(358, 178, 410, 178)}
  ${arrow(208, 212, 208, 231)}

  ${box(58, 233, 300, 68, ["Reports sought for retrieval", `(n = ${flow.reportsSought})`, `Awaiting retrieval (n = ${flow.reportsRetrievalPending})`])}
  ${box(412, 233, 326, 68, ["Reports not retrieved", `(n = ${flow.reportsUnavailable})`], "#f5f8f6")}
  ${arrow(358, 267, 410, 267)}
  ${arrow(208, 301, 208, 320)}

  ${box(58, 322, 300, 74, ["Reports assessed for eligibility", `(n = ${flow.ftAssessed}) · ${flow.ftScreenedDecided} decided`, `Awaiting / unsure (n = ${flow.ftPending + flow.ftUnsure})`])}
  ${box(412, 322, 326, exclH, ["Reports excluded:", `Total (n = ${flow.ftExcluded})`, ...reasonLines], "#f5f8f6", "#9bb8ab", 10.5)}
  ${arrow(358, 359, 410, 359)}
  ${arrow(208, 396, 208, bottomY - 2)}

  ${box(58, bottomY, 300, 62, [`Studies included in review (n = ${flow.includedStudies})`, `Reports of included studies (n = ${flow.includedReports})`], "#edf7f2", "#12614f")}
  <text x="20" y="${svgH - 18}" font-size="9.5" fill="#64726e">${escXml(PRISMA_ATTRIBUTION)}</text>
</svg>`
}

function csvCell(value) {
  let s = String(value ?? "")
  if (/^\s*[=+\-@\t\r]/.test(s)) s = "'" + s
  return '"' + s.replaceAll('"', '""') + '"'
}

function csvString(headers, rows) {
  return "\uFEFF" + [headers, ...rows].map(r => r.map(csvCell).join(",")).join("\r\n")
}

export function exportSearchesCsv(review) {
  const headers = ["Search ID", "Source", "Query", "Filters", "Timestamp", "Provider Total", "Displayed", "Imported", "Method", "Partial", "Notes"]
  const rows = review.searches.map(s => [
    s.id, s.source, s.query, s.filters, s.at,
    s.totalFound ?? "Unknown", s.displayedCount ?? "Unknown", s.importedCount, s.importMethod,
    partialSearch(s) ? "Yes (partial/unknown)" : "No", s.notes
  ])
  return csvString(headers, rows)
}

export function exportScreeningCsv(review) {
  const headers = ["Record ID", "Title", "Authors", "Year", "Journal", "DOI", "PMID", "OpenAlex", "Source",
    "Duplicate Of", "Other Removed", "Title/Abstract Decision", "Retrieval Status", "Full-Text Decision",
    "Exclusion Reason", "Full-Text Note", "Study ID", "Screen Notes", "Review Flag"]
  const rows = review.records.map(r => [
    r.id, r.title, r.authors, r.year, r.journal, r.doi, r.pmid, r.openalex, r.source,
    r.duplicateOf || "", r.otherRemoved ? (r.otherRemovalReason || "Yes") : "",
    r.taDecision || "pending", r.retrievalStatus || "", r.ftDecision || "",
    r.ftReason || "", r.ftNote || "", r.studyId || "", r.screenNotes || "", r.reviewFlag || ""
  ])
  return csvString(headers, rows)
}

export function exportEvidenceCsv(review) {
  const included = review.records.filter(isIncludedReport)
  const cols = [...EVIDENCE_COLUMNS.filter(c => c.key !== "citation"), ...(review.customFields || [])]
  const headers = ["Record ID", "Study ID", "Title", "Authors", "Year", "Journal", "DOI", "PMID",
    "Source Location", "Verbatim Excerpt", "Interpretation", ...cols.map(c => c.label)]
  const rows = included.map(r => {
    const ev = review.evidence[r.id] || { fields: {} }
    const loc = ev.sourceType === "pdf" ? (ev.sourcePage ? `PDF Page ${ev.sourcePage}` : "PDF (page unspecified)")
      : ev.sourceType === "manual" ? (ev.sourceLabel || "Manual reference") : "Abstract"
    return [
      r.id, r.studyId || r.id, r.title, r.authors, r.year, r.journal, r.doi, r.pmid,
      loc, ev.excerpt || "", ev.interpretation || "",
      ...cols.map(c => ev.fields?.[c.key] ?? "")
    ]
  })
  return csvString(headers, rows)
}

export function exportReviewBackup(review) {
  return JSON.stringify({
    format: REVIEW_BACKUP_FORMAT,
    exportedAt: nowIso(),
    review
  })
}

// Validate & remap every internal ID when restoring a review backup into any account.
export function restoreReviewBackup(rawJson) {
  const parsed = typeof rawJson === "string" ? JSON.parse(rawJson) : rawJson
  if (!parsed || parsed.format !== REVIEW_BACKUP_FORMAT || !parsed.review || typeof parsed.review !== "object") {
    throw Error("Choose a valid Indexleaf review backup (.json).")
  }
  const src = parsed.review
  if (!String(src.title || "").trim()) throw Error("This review backup has no title.")

  const searchMap = new Map()
  const recMap = new Map()
  const studyMap = new Map()

  const newSearches = (Array.isArray(src.searches) ? src.searches : []).map(s => {
    const nextId = uid("srch")
    searchMap.set(s.id, nextId)
    return { ...s, id: nextId }
  })
  const newStudies = (Array.isArray(src.studies) ? src.studies : []).map(st => {
    const nextId = uid("std")
    studyMap.set(st.id, nextId)
    return { ...st, id: nextId }
  })
  for (const r of (Array.isArray(src.records) ? src.records : [])) {
    recMap.set(r.id, uid("rec"))
  }
  const newRecords = (Array.isArray(src.records) ? src.records : []).map(r => ({
    ...r,
    id: recMap.get(r.id),
    paperId: null, // Never trust foreign library paper IDs across accounts.
    ...(r.beforeMerge ? { beforeMerge: { ...r.beforeMerge, paperId: null,
      searchIds: r.beforeMerge.searchIds.map(sid => searchMap.get(sid)).filter(Boolean) } } : {}),
    searchIds: (Array.isArray(r.searchIds) ? r.searchIds : []).map(sid => searchMap.get(sid)).filter(Boolean),
    duplicateOf: r.duplicateOf ? (recMap.get(r.duplicateOf) || null) : null,
    studyId: r.studyId ? (studyMap.get(r.studyId) || null) : null
  }))
  const newOccurrences = (Array.isArray(src.occurrences) ? src.occurrences : []).map(o => ({
    ...o,
    id: uid("occ"),
    paperId: null,
    searchId: searchMap.get(o.searchId) || null,
    recordId: recMap.get(o.recordId) || null
  }))
  const newEvidence = {}
  for (const [oldId, ev] of Object.entries(src.evidence || {})) {
    const mapped = recMap.get(oldId)
    if (mapped) newEvidence[mapped] = { ...ev, paperId: null }
  }
  const remapDupRef = val => typeof val === "string" && val.startsWith("duplicate:")
    ? `duplicate:${recMap.get(val.slice("duplicate:".length)) || ""}` : val
  const histMap = new Map()
  const rawHistory = Array.isArray(src.decisionHistory) ? src.decisionHistory : []
  for (const h of rawHistory) histMap.set(h.id, uid("hist"))
  const newHistory = rawHistory.map(h => {
    const prevState = h.prevState && typeof h.prevState === "object"
      ? {
        ...h.prevState,
        studyId: h.prevState.studyId ? (studyMap.get(h.prevState.studyId) || null) : null,
        duplicateOf: h.prevState.duplicateOf ? (recMap.get(h.prevState.duplicateOf) || null) : null
      }
      : undefined
    return {
      ...h,
      id: histMap.get(h.id),
      recordId: recMap.get(h.recordId) || h.recordId,
      from: remapDupRef(h.from),
      to: remapDupRef(h.to),
      ...(h.undoneEntryId ? { undoneEntryId: histMap.get(h.undoneEntryId) || h.undoneEntryId } : {}),
      ...(prevState ? { prevState } : {})
    }
  })

  return {
    ...createReview({
      title: src.title,
      question: src.question,
      structured: src.structured,
      scope: src.scope,
      objectives: src.objectives,
      dateRange: src.dateRange,
      inclusion: src.inclusion,
      exclusion: src.exclusion,
      notes: src.notes,
      isExample: false
    }),
    questionMode: src.questionMode === "structured" ? "structured" : "plain",
    criteriaHistory: Array.isArray(src.criteriaHistory) ? src.criteriaHistory : [],
    dismissedPairs: (src.dismissedPairs || []).map(pair => pair.split("|").map(id => recMap.get(id)).sort().join("|")),
    searches: newSearches,
    occurrences: newOccurrences,
    records: newRecords,
    studies: newStudies,
    decisionHistory: newHistory,
    evidence: newEvidence,
    customFields: Array.isArray(src.customFields) ? src.customFields : [],
    hiddenColumns: Array.isArray(src.hiddenColumns) ? src.hiddenColumns : EVIDENCE_COLUMNS.filter(c => !c.defaultOn).map(c => c.key)
  }
}

// Reproducible fictional demo review matching the exact 12 -> 2 dupes -> 10 -> 3 excl -> 7 sought -> 1 unavail -> 6 assessed -> 2 excl -> 4 reports / 3 studies flow.
export function createExampleReview() {
  const ts = "2026-11-15T09:00:00.000Z"
  let rev = createReview({
    id: "example-review-reading-reminders",
    title: "Fictional demo: Reading reminders in university libraries",
    question: "Do reading reminders improve completion rates in university libraries?",
    structured: {
      population: "Undergraduate students using library reading lists",
      intervention: "Scheduled email or SMS reading reminders",
      comparator: "No reminders or standard syllabus schedule",
      outcome: "Reading completion rate or on-time assignment submission"
    },
    scope: "Fictional demonstration dataset — separate from your personal reviews and papers.",
    objectives: "Show how records, duplicates, screening stages, study links, and PRISMA counts stay connected.",
    dateRange: "2018–2026",
    inclusion: "Empirical evaluation of reading reminders among university students with a measurable completion outcome.",
    exclusion: "K–12 populations, opinion pieces without data, or conference abstracts without usable methods.",
    notes: "All 12 records in this review are fictional.",
    isExample: true
  })
  rev.questionMode = "structured"

  const seedPapers = [
    { title: "Weekly reading nudges and first-year biology completion", authors: "Patel, R.; Gomez, L.", year: "2023", journal: "Practice Ed. Research", doi: "10.9999/il-demo.01", abstract: "Randomised trial of 180 undergraduates comparing weekly email reminders with standard syllabus pacing." },
    { title: "Weekly reading nudges and first-year biology completion.", authors: "Patel, R.; Gomez, L.", year: "2023", journal: "Practice Ed. Research", doi: "10.9999/il-demo.01", abstract: "Duplicate export from a second fictional database." },
    { title: "SMS checklists before lab seminars: cohort study", authors: "Chen, M.; Okafor, T.", year: "2022", journal: "Demo Learning Journal", doi: "10.9999/il-demo.02", abstract: "Cohort of 140 lab students receiving short SMS reminders 24 hours prior to practicals." },
    { title: "Long-term follow-up of SMS checklists in lab seminars", authors: "Chen, M.; Okafor, T.", year: "2024", journal: "Demo Learning Journal", doi: "10.9999/il-demo.03", abstract: "Follow-up report on the same 140-student cohort described in Chen & Okafor (2022)." },
    { title: "SMS checklists before lab seminars — cohort study", authors: "Chen, M.; Okafor, T.", year: "2022", journal: "Demo Learning Journal", pmid: "99000002", doi: "10.9999/il-demo.02", abstract: "Duplicate record retrieved from second fictional database." },
    { title: "Digest emails for humanities seminar readings", authors: "Novak, E.", year: "2021", journal: "Fictional Higher Ed", doi: "10.9999/il-demo.04", abstract: "Quasi-experimental study measuring seminar reading logs after Monday digest emails." },
    { title: "Library app notifications for exam preparation", authors: "Singh, A.; Brooks, K.", year: "2025", journal: "Mock Campus Tech", doi: "10.9999/il-demo.05", abstract: "App-based reminder trial tracking full-chapter completion across two semesters." },
    { title: "Reading reminders in primary school classrooms", authors: "Weber, J.", year: "2020", journal: "Mock Pedagogy", doi: "10.9999/il-demo.06", abstract: "Elementary students receiving sticker charts and parent reminders." },
    { title: "Editorial: why students skip assigned chapters", authors: "Haddad, S.", year: "2019", journal: "Practice Commentary", doi: "10.9999/il-demo.07", abstract: "Opinion essay reflecting on reading habits without empirical data." },
    { title: "Automated overdue book fines in public libraries", authors: "Kim, D.", year: "2021", journal: "Mock Public Info", doi: "10.9999/il-demo.08", abstract: "Evaluated late-return fines in municipal libraries rather than reading completion." },
    { title: "Unpublished poster on library text alerts", authors: "Alvarez, P.", year: "2022", journal: "Mock Conf. Posters", doi: "10.9999/il-demo.09", abstract: "Full text unavailable from archive or authors." },
    { title: "Pilot checklist protocol for reading clubs", authors: "Foster, N.", year: "2024", journal: "Mock Protocols", doi: "10.9999/il-demo.10", abstract: "Study protocol describing planned reminder design without outcome results." }
  ]

  rev = addSearchRun(rev, {
    source: "Fictional Database A",
    query: '"reading reminders" AND "university"',
    filters: "2018–2026",
    totalFound: 8,
    displayedCount: 8,
    importMethod: "manual",
    notes: "Fictional run 1 for demo.",
    papers: seedPapers.slice(0, 8),
    at: ts
  })
  rev = addSearchRun(rev, {
    source: "Fictional Database B",
    query: 'reminders AND completion AND library',
    filters: "2018–2026",
    totalFound: 4,
    displayedCount: 4,
    importMethod: "manual",
    notes: "Fictional run 2 for demo.",
    papers: seedPapers.slice(8, 12),
    at: ts
  })

  // Confirm 2 duplicates (records 1->0 and 4->2)
  const r = rev.records
  rev = confirmDuplicate(rev, r[0].id, r[1].id, "DOI")
  rev = confirmDuplicate(rev, r[2].id, r[4].id, "DOI")

  // Screen 10 unique records: 7 included, 3 excluded at title/abstract
  for (const idx of [0, 2, 3, 5, 6, 10, 11]) {
    rev = decideTitleAbstract(rev, r[idx].id, "include", { reviewer: "Demo reviewer" })
  }
  rev = decideTitleAbstract(rev, r[7].id, "exclude", { reviewer: "Demo reviewer", note: "Primary school population" })
  rev = decideTitleAbstract(rev, r[8].id, "exclude", { reviewer: "Demo reviewer", note: "Opinion piece" })
  rev = decideTitleAbstract(rev, r[9].id, "exclude", { reviewer: "Demo reviewer", note: "Public library fines" })

  // Mark 1 unavailable, 6 retrieved
  rev = setRetrievalStatus(rev, r[10].id, "unavailable", { reviewer: "Demo reviewer", note: "Poster not archived" })
  for (const idx of [0, 2, 3, 5, 6, 11]) {
    rev = setRetrievalStatus(rev, r[idx].id, "retrieved", { reviewer: "Demo reviewer" })
  }

  // Full-text eligibility: 4 included, 2 excluded with different reasons
  rev = decideFullText(rev, r[0].id, "include", { reviewer: "Demo reviewer" })
  rev = decideFullText(rev, r[2].id, "include", { reviewer: "Demo reviewer" })
  rev = decideFullText(rev, r[3].id, "include", { reviewer: "Demo reviewer" })
  rev = decideFullText(rev, r[5].id, "include", { reviewer: "Demo reviewer" })
  rev = decideFullText(rev, r[6].id, "exclude", { reason: "Wrong outcome", note: "Measured app opens rather than completion", reviewer: "Demo reviewer" })
  rev = decideFullText(rev, r[11].id, "exclude", { reason: "Insufficient detail or protocol only", note: "Protocol without reported outcomes", reviewer: "Demo reviewer" })

  // Link 2 reports (r[2] and r[3]) to 1 study => 4 included reports representing 3 distinct studies!
  rev = linkReportsToStudy(rev, [r[2].id, r[3].id], "Chen & Okafor lab seminar cohort")

  // Populate fictional evidence entries
  rev = saveEvidence(rev, r[0].id, {
    sourceType: "abstract",
    excerpt: "Randomised trial of 180 undergraduates comparing weekly email reminders with standard syllabus pacing.",
    interpretation: "Fictional example showing a clear randomised design and completion outcome.",
    fields: { question: "Email nudges vs syllabus", design: "RCT", sample: "180 undergraduates", method: "Email reminder", outcome: "Reading completion", finding: "Higher weekly completion (fictional)", limitations: "Single course", notes: "Demo record" }
  })
  rev = saveEvidence(rev, r[2].id, {
    sourceType: "abstract",
    excerpt: "Cohort of 140 lab students receiving short SMS reminders 24 hours prior to practicals.",
    interpretation: "Initial report linked to the same study as the 2024 follow-up.",
    fields: { question: "Pre-lab SMS checklists", design: "Cohort", sample: "140 lab students", method: "SMS reminder", outcome: "Pre-lab readiness", finding: "Improved on-time prep (fictional)", limitations: "No randomisation", notes: "Report 1 of 2" }
  })
  rev = saveEvidence(rev, r[3].id, {
    sourceType: "abstract",
    excerpt: "Follow-up report on the same 140-student cohort described in Chen & Okafor (2022).",
    interpretation: "Linked report demonstrating 4 included reports = 3 distinct studies.",
    fields: { question: "Sustained SMS effect", design: "Cohort follow-up", sample: "140 lab students", method: "SMS reminder", outcome: "Retention / completion", finding: "Sustained across term (fictional)", limitations: "Same cohort", notes: "Report 2 of 2" }
  })
  rev = saveEvidence(rev, r[5].id, {
    sourceType: "abstract",
    excerpt: "Quasi-experimental study measuring seminar reading logs after Monday digest emails.",
    interpretation: "Humanities setting complements the STEM trials.",
    fields: { question: "Weekly digest emails", design: "Quasi-experimental", sample: "85 humanities students", method: "Email reminder", outcome: "Reading completion", finding: "Modest increase (fictional)", limitations: "Self-reported logs", notes: "Demo record" }
  })

  rev.lastStep = "report"
  rev.updatedAt = ts
  return rev
}
