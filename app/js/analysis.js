export const statuses = ["Unread", "Reading", "Read"]
export const noteFields = { question: "Question", method: "Method", findings: "Findings", limits: "Limitations", notes: "Notes" }

export function normalize(value = "") {
  return value.normalize("NFKD").toLowerCase().replace(/\p{M}/gu, "")
    .replace(/[^\p{L}\p{N}]+/gu, " ").trim()
}

export function doiKey(doi = "") {
  return doi.toLowerCase().trim().replace(/^(https?:\/\/(dx\.)?doi\.org\/|doi:\s*)/, "").replace(/[.,]$/, "")
}

const titleCollator = new Intl.Collator()
const searchTextCache = new WeakMap()

function searchText(p) {
  let text = searchTextCache.get(p)
  if (text === undefined) {
    text = normalize([p.title, p.year, p.journal, p.doi, p.pmid, p.openalex, p.authors,
      p.folder, p.abstract, ...Object.keys(noteFields).map(key => p[key])].join(" "))
    searchTextCache.set(p, text)
  }
  return text
}

export function filterPapers(papers, search, status, sort) {
  const words = normalize(search).split(" ").filter(Boolean)
  const selected = papers.filter(p => {
    if (status && p.status !== status) return false
    if (!words.length) return true
    const text = searchText(p)
    return words.every(word => text.includes(word))
  })
  if (sort === "Title") return selected.sort((a, b) => titleCollator.compare(a.title, b.title))
  if (sort === "Publication year") return selected.sort((a, b) => (Number(b.year) || 0) - (Number(a.year) || 0))
  return selected.sort((a, b) => b.added - a.added)
}

// Count each word once per paper, even if the author repeats it.
const common = new Set("a an the on in of as via by at from for under their is and or to how with into during are which was who it based using has this were not that its over more between among have use we these our they through across can than also without".split(" "))

export function frequencies(papers, field) {
  const counts = new Map()
  for (const p of papers) {
    const items = field === "terms"
      ? new Set(normalize(p.title).split(" ").filter(x => x.length > 2 && !common.has(x)))
      : [p[field] || "Unspecified"]
    for (const item of items) counts.set(item, (counts.get(item) || 0) + 1)
  }
  return [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
}

// Direct matches only. Indexing avoids comparing each paper with every other one.
// Very large groups are capped, with an explicit warning to the reviewer.
export function duplicates(papers, ignored = []) {
  const index = new Map(), pairs = new Map(), dismissed = new Set(ignored)
  for (const p of papers) {
    const title = normalize(p.title)
    const pmid = String(p.pmid ?? "").trim()
    const keys = [["DOI", doiKey(p.doi)], ["PMID", pmid], ["OpenAlex", p.openalex], ["Title", title.length >= 12 && title]]
    for (const [reason, value] of keys) {
      if (!value) continue
      const key = reason + "|" + value
      const previous = index.get(key) || []
      for (const other of previous) {
        const id = p.id < other.id ? p.id + "|" + other.id : other.id + "|" + p.id
        if (dismissed.has(id)) continue
        let pair = pairs.get(id)
        if (!pair) {
          pair = { id, left: other, right: p, reasons: [] }
          pairs.set(id, pair)
        }
        pair.reasons.push(reason)
        if (pairs.size === 300) return { pairs: [...pairs.values()], capped: true }
      }
      previous.push(p)
      index.set(key, previous)
    }
  }
  return { pairs: [...pairs.values()], capped: false }
}

// Show each match in context. Keep the original wording and page number.
export function findInText(paper, query) {
  const needle = query.trim().toLowerCase()
  const snippets = []
  let count = 0
  if (!needle) return { count, snippets }
  const pages = paper.pages?.length ? paper.pages : [paper.title, paper.abstract || ""]
  pages.forEach((page, i) => {
    const lower = page.toLowerCase()
    let start = lower.indexOf(needle)
    while (start >= 0) {
      count++
      if (snippets.length < 4) snippets.push({
        pageIndex: paper.pages?.length ? i : null,
        source: paper.pages?.length ? "Page " + (i + 1) : ["Title", "Abstract"][i],
        before: (start > 65 ? "…" : "") + page.slice(Math.max(0, start - 65), start),
        match: page.slice(start, start + needle.length),
        after: page.slice(start + needle.length, start + needle.length + 82) +
          (page.length > start + needle.length + 82 ? "…" : "")
      })
      start = lower.indexOf(needle, start + needle.length)
    }
  })
  return { count, snippets }
}
