import { doiKey, normalize } from "./analysis.js"
import { citationLinks, esc, icon } from "./ui.js"

const sources = {
  pubmed:  {name:"PubMed", hint:"Title, topic, DOI or PMID"},
  crossref:{name:"Crossref", hint:"Title, keywords or DOI"},
  openalex:{name:"OpenAlex", hint:"Title, topic, DOI or work ID"}
}

// A matching ID is conclusive. Two studies with the same title may be distinct.
export function reviewResults(results, library) {
  const known = new Map(), titles = new Set()
  function keys(p) {
    const ids = [doiKey(p.doi), p.pmid && "PMID:" + p.pmid, p.openalex]
    return ids.filter(Boolean)
  }
  function remember(p, message) {
    for (const id of keys(p)) known.set(id, message)
    const title = normalize(p.title)
    if (title.length >= 12) titles.add(title)
  }
  for (const p of library) {
    if (!p.sample) remember(p, p.trashed ? "In Trash" : "In library")
  }
  const rows = []
  for (const paper of results) {
    const match = keys(paper).map(id => known.get(id)).find(Boolean)
    if (match === "Repeated") continue
    const similar = !match && titles.has(normalize(paper.title))
    rows.push({paper, match, similar})
    remember(paper, match || "Repeated")
  }
  return rows
}

export function resultHtml({paper, match, similar}, i) {
  const authors = (paper.authors || "").split("; ").filter(Boolean)
  const byline = authors.length > 3 ? authors.slice(0,3).join(", ") + " et al." : authors.join(", ")
  const journal = [paper.year, paper.journal].filter(Boolean).join(" · ")
  const badge = match || (similar ? "Similar title" : "")
  return `<li>
    <label class="found-title">
      <input type="checkbox" value="${i}" ${match ? "disabled" : ""}>
      <span>${esc(paper.title)}</span>
      ${badge ? `<small class="found-badge">${esc(badge)}</small>` : ""}
    </label>
    <div class="found-meta">
      ${byline ? `<small>${esc(byline)}</small>` : ""}
      ${journal ? `<small>${esc(journal)}</small>` : ""}
      <div class="links">${citationLinks(paper)}</div>
      ${paper.abstract ? `<details><summary>Abstract</summary><p>${esc(paper.abstract)}</p></details>`
        : "<small>No abstract supplied</small>"}
    </div>
  </li>`
}

export function searchForm() {
  return `<form id="paper-search" autocomplete="off">
    <select name="source" aria-label="Database">${Object.entries(sources).map(([key, s]) =>
      `<option value="${key}">${s.name}</option>`).join("")}</select>
    <input name="query" type="search" aria-label="Search publications" maxlength="240" autofocus required>
    <button class="btn primary">${icon("Search",17)}Search</button>
  </form>
  <small class="search-privacy"></small>
  <div class="found-status" role="status"></div>
  <ul class="found-list" aria-label="Search results"></ul>
  <div class="found-actions" hidden>
    <small aria-live="polite"></small>
    <button class="btn primary" type="button" disabled>Add selected</button>
  </div>`
}

// All state here belongs to the open dialog. Closing or editing cancels pending results.
export function connectSearch(dialog, {library, remaining, destination, search, save}) {
  const find = selector => dialog.querySelector(selector)
  const form = find("#paper-search")
  const {source, query} = form.elements
  const submit = form.querySelector("button")
  const status = find(".found-status"), list = find(".found-list")
  const actions = find(".found-actions"), add = actions.querySelector("button")
  const info = actions.querySelector("small")
  let current, rows = [], saving = false, lastMeta = null

  function reset() {
    current?.abort()
    rows = []
    lastMeta = null
    list.replaceChildren()
    actions.hidden = true
    submit.disabled = false
    status.classList.remove("search-error")
    const database = sources[source.value]
    status.textContent = "Save citations and available abstracts. Attach PDFs separately."
    query.placeholder = database.hint
    const notice = source.value === "pubmed"
      ? ' <a href="https://www.ncbi.nlm.nih.gov/home/about/policies/" target="_blank" rel="noopener noreferrer">NCBI disclaimer and copyright</a>' : ""
    find(".search-privacy").innerHTML = `${database.name} receives your search terms. Your papers and notes stay here.${notice}`
  }

  function selection() {
    return [...list.querySelectorAll("input:checked")].map(el => rows[Number(el.value)].paper)
  }

  function updateCount() {
    const count = selection().length
    for (const box of list.querySelectorAll("input")) {
      box.disabled = saving || !!rows[Number(box.value)].match || (!box.checked && count >= remaining)
    }
    info.textContent = count >= remaining
      ? `${count} selected · Library limit reached`
      : `${destination} · ${remaining} ${remaining === 1 ? "slot" : "slots"} available`
    add.textContent = saving ? "Saving…" : count ? `Add ${count} ${count === 1 ? "paper" : "papers"}` : "Add selected"
    add.disabled = saving || !count
    source.disabled = query.disabled = submit.disabled = saving
  }

  form.addEventListener("submit", async event => {
    event.preventDefault()
    event.stopPropagation()
    if (saving || submit.disabled) return
    reset()
    if (!query.value.trim()) {
      status.textContent = "Enter a title, topic or identifier."
      query.focus()
      return
    }
    current = new AbortController()
    const {signal} = current
    const chosenSource = source.value
    const chosenQuery = query.value.trim()
    submit.disabled = true
    status.textContent = `Searching ${sources[chosenSource].name}…`
    try {
      const response = await search(chosenSource, chosenQuery, signal)
      if (signal.aborted || !dialog.open) return
      const papers = Array.isArray(response) ? response : (response.papers || [])
      const total = Array.isArray(response) ? null : response.total
      lastMeta = {
        source: sources[chosenSource].name,
        query: chosenQuery,
        totalFound: Number.isInteger(total) ? total : null,
        displayedCount: papers.length
      }
      rows = reviewResults(papers, library)
      const totalNote = lastMeta.totalFound !== null ? ` of ${lastMeta.totalFound} total` : ""
      status.textContent = rows.length ? `${rows.length} ${rows.length === 1 ? "result" : "results"}${totalNote} · ${sources[chosenSource].name}`
        : "No papers found. Try a shorter title or a different database."
      list.innerHTML = rows.map(resultHtml).join("")
      list.scrollTop = 0
      actions.hidden = !rows.length
      updateCount()
    } catch (error) {
      if (signal.aborted) return
      status.classList.add("search-error")
      status.textContent = error.status ? error.message : "Could not reach Indexleaf. Check your connection and try again."
    } finally {
      if (!signal.aborted) submit.disabled = false
    }
  })

  add.addEventListener("click", async () => {
    const papers = selection()
    if (saving || !papers.length || papers.length > remaining) return
    saving = true
    updateCount()
    try { await save(papers, lastMeta) }
    catch (error) {
      status.classList.add("search-error")
      status.textContent = error.message || "Could not add papers. Try again."
    }
    finally { saving = false; updateCount() }
  })
  dialog.addEventListener("close", () => current?.abort(), {once:true})
  query.addEventListener("input", reset)
  source.addEventListener("change", reset)
  list.addEventListener("change", updateCount)
  reset()
}
