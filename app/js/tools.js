import { esc, icon, button, headline, blank, cite, cover } from "./ui.js"
import { active } from "./library.js"
import { filterPapers, findInText, noteFields, frequencies, duplicates } from "./analysis.js"
import { hasReports } from "./plans.js"

export function comparisonSet(state) {
  const papers = active(state)
  return state.compareIds.map(id => papers.find(p => p.id === id)).filter(Boolean)
}

export function pickerList(state) {
  const list = filterPapers(active(state), state.pickerSearch, "", "Date added")
  return (list.slice(0, 100).map(p => `<label class="pick">
      <input type="checkbox" data-pick="${esc(p.id)}" ${state.compareIds.includes(p.id) ? "checked" : ""}>
      ${cover(p)}<span><b>${esc(p.title)}</b><small>${esc(cite(p))}</small></span></label>`).join("") ||
      "<p>No matching papers.</p>") +
    (list.length > 100 ? "<p>Showing the first 100. Use search to narrow the list.</p>" : "")
}

function pickForComparison(state) {
  const count = state.compareIds.length
  return headline("Compare", "", button("make-table", "Compare " + count + (count === 1 ? " paper" : " papers"), "Columns2", "primary")) +
    `<p>${state.plan?.compare === 2 ? "Choose 2 papers." : "Choose 2 to " + (state.plan?.compare ?? 4) + " papers."}
      ${state.plan ? `<button class="plan-link" data-do="plans">${state.plan.name} plan</button>` : ""}</p>
    <input type="search" placeholder="Find a paper" aria-label="Find a paper to compare"
      id="picker-search" value="${esc(state.pickerSearch)}">
    <div class="picker">${pickerList(state)}</div>`
}

function phraseForm(state) {
  return `<form class="phrase" id="find-text">
    ${icon("TextSearch", 21)}<input aria-label="Word or phrase" type="search" name="term"
      placeholder="Find a phrase across papers" maxlength="160" required value="${esc(state.phrase)}">
    ${state.phrase ? button("clear-phrase", "Clear", "", "light") : ""}
    <button class="btn primary">Find</button></form>
    <p class="sub">Searches extracted PDF text, or just the title and abstract for references.</p>`
}

function evidence(p, { count, snippets }) {
  function sourceLink(s) {
    if (s.pageIndex === null) return s.source
    return `<button class="page-link" data-do="page-${s.pageIndex}" data-id="${esc(p.id)}">${s.source}</button>`
  }
  return `<b>${count} ${count === 1 ? "match" : "matches"}</b>
    ${snippets.map(s => `<div class="snippet"><small>${sourceLink(s)}</small>${esc(s.before)}<mark>${esc(s.match)}</mark>${esc(s.after)}</div>`).join("")}
    ${count > 4 ? "<small>First four matches shown</small>" : ""}`
}

export function comparePage(state) {
  const papers = comparisonSet(state)
  if (state.choosingCompare || papers.length < 2) return pickForComparison(state)
  const headers = papers.map(p => `<th scope="col">${cover(p)}
    <button class="title-link" data-do="open" data-id="${esc(p.id)}">${esc(p.title)}</button>
    <small>${esc(cite(p))}</small>${button("notes","Edit notes","NotebookPen","light", p.id)}</th>`)
  function row(label, value) {
    return `<tr><th scope="row">${esc(label)}</th>${papers.map(p => `<td>${value(p)}</td>`).join("")}</tr>`
  }
  const actions = `<div class="compare-actions">
    ${button("choose","Change papers","ListChecks")}
    ${button("report","Report",hasReports(state.access) ? "Download" : "Lock")}
    ${button("save-project",state.projectId ? "Update project" : "Save project",state.email ? "Save" : "Lock","primary")}
  </div>`
  return headline("Compare", papers.length, actions) +
    phraseForm(state) + `<div class="scroll"><table class="matrix">
    <thead><tr><th scope="col">Paper</th>${headers.join("")}</tr></thead>
    <tbody>
      ${state.phrase ? row(state.phrase, p => evidence(p, findInText(p, state.phrase))) : ""}
      ${row("Source", p => p.pages?.some(Boolean)
        ? button("text", p.pages.length + (p.pages.length === 1 ? " page" : " pages"), "ScanText", "light", p.id)
        : p.pdf ? "Scan without text" : p.abstract ? "Title and abstract" : "Title only")}
      ${row("Abstract", p => p.abstract ? `<details><summary>Show abstract</summary>${esc(p.abstract)}</details>` : "—")}
      ${Object.entries(noteFields).map(([key, label]) => row(label, p => esc(p[key] || "—"))).join("")}
      ${row("DOI", p => esc(p.doi || "—"))}
    </tbody></table></div>`
}

function chart(title, data, total) {
  return `<section class="chart"><h2>${title}</h2>
    ${data.slice(0, 6).map(([label, n]) => `<div class="stat">
      <span class="cut" title="${esc(label)}">${esc(label)}</span>
      <div class="track"><i style="width:${100*n/total}%"></i></div><b>${n}</b>
    </div>`).join("")}</section>`
}

export function insightsPage(state) {
  const list = active(state)
  const folders = [...new Set(list.map(p => p.folder).filter(Boolean))]
  const selected = state.scope && folders.includes(state.scope) ? state.scope : ""
  const set = selected ? list.filter(p => p.folder === selected) : list
  const years = frequencies(set,"year").sort((a,b) => (Number(b[0]) || 0) - (Number(a[0]) || 0))
  const heading = headline("Insights", set.length, button("scope",selected || "All collections","Folder"))
  if (!set.length) return heading + blank("Add papers to begin", "Your library counts will appear here.", button("add","Add papers","Plus"))
  let details = ""
  if (state.phrase) {
    const matches = []
    let total = 0
    for (const paper of set) {
      const result = findInText(paper, state.phrase)
      if (!result.count) continue
      total++
      if (matches.length < 30) matches.push({ paper, result })
    }
    details = `<section class="matches"><h2>${total} of ${set.length} papers contain “${esc(state.phrase)}”</h2>
      ${matches.map(({paper: p, result}) => `<article><button class="title-link" data-do="open" data-id="${esc(p.id)}">${esc(p.title)}</button>
      ${evidence(p, result)}</article>`).join("")}
      ${total > 30 ? "<p>Showing the first 30. Try a longer phrase.</p>" : ""}</section>`
  }
  return heading + phraseForm(state) + details + `<div class="charts">
    ${chart("Reading status", frequencies(set,"status"), set.length)}
    ${chart("Publication years", years, set.length)}
    ${chart("Journals", frequencies(set,"journal"), set.length)}
    ${chart("Terms in titles", frequencies(set,"terms"), set.length)}
    </div><p class="sub">Counts are papers. Each chart shows up to six entries. Common words are excluded from title terms.</p>`
}

function candidate(p) {
  return `<div><button class="title-link" data-do="open" data-id="${esc(p.id)}">${esc(p.title)}</button>
    <p>${esc(cite(p))}</p><small>${esc(p.source)} · ${esc(p.doi || "No DOI")}</small>
    ${button("trash","Move to trash","Trash2","light", p.id)}</div>`
}

export function duplicatePage(state) {
  const {pairs,capped} = duplicates(active(state), state.settings.ignored)
  const reset = state.settings.ignored.length ? button("reset-ignored","Show dismissed","RotateCcw") : ""
  return headline("Duplicates",pairs.length,reset) +
    `<p>Matches use a shared DOI, PubMed ID or normalized title. Check each pair before removing a copy.</p>
    ${capped ? "<p>Showing the first 300 pairs. Review these to see more.</p>" : ""}
    ${pairs.length ? pairs.slice(0, state.limit).map(pair => `<section class="pair">
      <div class="between"><b>Shared ${pair.reasons.join(" · ").replace("Title","title")}</b>
        ${button("ignore","Keep both","Check","outline",pair.id)}</div>
      <div class="twins">${candidate(pair.left)}${candidate(pair.right)}</div></section>`).join("")
        : blank("No matching pairs", "Different titles and missing identifiers can hide duplicates.", "", "CopyCheck")}
    ${pairs.length > state.limit ? button("more-results","Show more","Plus","outline load-more") : ""}`
}
