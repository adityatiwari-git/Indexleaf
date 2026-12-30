import { esc, icon, tool, button, cover, headline, blank, options } from "./ui.js"
import { planMeter } from "./plans.js"
import { filterPapers } from "./analysis.js"

export const colors = ["#478975", "#8a71c4", "#d9953f", "#d27383", "#5397b4", "#7c9351"]
const sections = {
  all: ["LibraryBig", "All papers"], stars: ["Bookmark", "Bookmarks"],
  reading: ["BookOpen", "Reading"], trash: ["Trash2", "Trash"],
  reviews: ["ListChecks", "Reviews"],
  compare: ["Columns2", "Compare"], insights: ["ChartColumn", "Insights"],
  duplicates: ["CopyCheck", "Duplicates"]
}
export const librarySections = ["all", "stars", "reading", "trash", "folder"]

export function library(state) {
  return state.papers.filter(p => !!p.sample === state.settings.sample)
}
export function folders(state) {
  return state.settings.sample ? state.settings.sampleFolders : state.settings.myFolders
}
export function active(state) {
  return library(state).filter(p => !p.trashed)
}
export function results(state) {
  const { section, folder, search, status, sort } = state
  let list = active(state)
  if (section === "trash") list = library(state).filter(p => p.trashed)
  if (section === "stars") list = list.filter(p => p.star)
  if (section === "reading") list = list.filter(p => p.status === "Reading")
  if (section === "folder") list = list.filter(p => p.folder === folder)
  return filterPapers(list, search, status, sort)
}

export function sidebar(state) {
  const list = active(state)
  const counts = { all: list.length, stars: list.filter(p => p.star).length,
    reading: list.filter(p => p.status === "Reading").length }
  function nav(key) {
    const [symbol, label] = sections[key]
    return `<button data-do="nav" data-id="${key}" class="nav-item ${key === state.section ? "current" : ""}">
      ${icon(symbol, 19)}${label}<span class="total">${counts[key] ?? ""}</span>
    </button>`
  }
  const collections = folders(state).map((name, i) =>
    `<button data-do="folder" data-id="${i}" class="nav-item ${state.section === "folder" && state.folder === name ? "current" : ""}">
      <i class="dot" style="background:${colors[i % colors.length]}"></i><span class="cut">${esc(name)}</span>
    </button>`).join("")
  return `<div class="brand"><img src="./icons/leaf.svg" width="34" height="34" alt="">Indexleaf
    ${tool("menu","X","Close sidebar","","mobile")}</div>
    <nav>
      <h3>Library</h3>${nav("all")}${nav("stars")}${nav("reading")}
      <button class="nav-item" data-do="projects">${icon("Files",19)}Saved projects
        <span class="total">${state.email ? state.settings.projects?.length || "" : icon("Lock",14)}</span></button>
      <h3>Tools</h3>
      <button class="nav-item" data-do="discover">${icon("Search",19)}Find papers
        ${state.email ? "" : `<span class="total">${icon("Lock",14)}</span>`}</button>
      ${nav("reviews")}${nav("compare")}${nav("insights")}${nav("duplicates")}
      <h3>Collections ${collections ? tool("new-folder", "Plus", "New collection") : ""}</h3>
      ${collections || button("new-folder", "New collection", "Plus", "light")}
    </nav>
    <footer>${nav("trash")}
      <button class="nav-item" data-do="guide">${icon("CircleHelp",19)}Quick guide</button>
      ${state.plan ? planMeter(state) : ""}
      <button class="switch" data-do="switch">
        <span class="tile">${icon(state.settings.sample ? "BookCopy" : "HardDrive", 20)}</span>
        <span>${state.settings.sample ? "Sample library" : "My library"}<small>${state.email ? "Account library" : "Guest · This browser"}</small></span>
        ${icon("ChevronsUpDown", 16)}
      </button>
    </footer>`
}

function accountLinks(email) {
  if (!email) return `<div class="account-links">
    <a href="/login/">Log in</a>
    <a class="register" href="/register/">Register</a></div>`
  return `<div class="account-links">
    <button class="user-email cut" data-do="plans" title="${esc(email)} · Plans and usage">${esc(email)}</button>
    <button type="submit" form="logout-form">Log out</button></div>`
}

export function topbar(state) {
  return `<div class="row barleft">${tool("menu", "PanelLeft", "Toggle sidebar")}
    <span class="phone-brand"><img src="./icons/leaf.svg" width="26" height="26" alt="">Indexleaf</span>
    <label class="searchbox">${icon("Search", 19)}
      <input type="search" placeholder="Search papers, authors, DOI…" id="search"
        aria-label="Search your library" value="${esc(state.search)}" autocomplete="off">
      <kbd>/</kbd>
    </label></div>
    <div class="row actions">
      ${button("export", "Export", "Download", "outline export")}
      ${button("add", "Add papers", "Plus", "primary")}
    </div>
    ${accountLinks(state.email)}`
}

function paperCard(p, state, selectedSet) {
  const { id, status } = p
  const choosing = state.selecting
  const selected = selectedSet.has(id)
  const source = [p.journal, p.year].filter(Boolean).join("  ·  ") || (p.pdf ? "PDF" : "Reference")
  return `<article class="paper ${selected ? "selected" : ""}">
    ${cover(p)}
    <div class="info">
      <div class="source cut">${esc(source)}</div>
      <h2><button class="open" data-do="${choosing ? "pick" : "open"}" data-id="${esc(id)}"
        title="${esc(p.title)}">${esc(p.title)}</button></h2>
      <p class="authors cut">${esc(p.authors?.split(";")[0] || "No author") }${p.authors?.includes(";") ? " et al." : ""}</p>
    </div>
    <div class="foot">
      ${state.section === "trash" ? button("restore", "Restore", "Undo2", "light", id)
        : `<button class="status ${status.toLowerCase()}" data-do="status" data-id="${esc(id)}"
          title="Change reading status"><i></i>${status}${icon("ChevronDown", 13)}</button>`}
      ${tool("more", "Ellipsis", "Paper options", id)}
    </div>
    ${choosing ? `<span class="marker">${icon(selected ? "SquareCheck" : "Square")}</span>` :
      tool("star", "Bookmark", p.star ? "Remove bookmark" : "Bookmark paper", id, "mark " + (p.star ? "on" : ""))}
  </article>`
}

export function collectionPage(state) {
  const { section, settings, status, selected } = state
  const title = section === "folder" ? state.folder : sections[section][1]
  const items = results(state)
  const folderEdit = section === "folder" ? tool("edit-folder","Pencil","Edit collection") : ""
  const view = settings.view
  const actions = `<div class="controls">
    ${section !== "trash" ? button("select", state.selecting ? "Done" : "Select", "SquareCheck", state.selecting ? "soft" : "light") : ""}
    ${section !== "reading" ? button("filter", status || "Filter", "SlidersHorizontal", status ? "soft" : "outline") : ""}
    <label class="sort">${icon("ArrowUpDown", 16)}
      <select aria-label="Sort papers" id="sort">${options(["Date added", "Publication year", "Title"], state.sort)}</select>${icon("ChevronDown", 14)}
    </label>
    <div class="toggle">${tool("grid","LayoutGrid","Grid view","",view === "grid" ? "active" : "")}
      ${tool("list","List","List view","",view === "list" ? "active" : "")}</div>
  </div>`
  const selection = state.selecting ? `<div class="selection">
    <span>${selected.length} selected</span>
    ${button("compare-picked","Compare","Columns2","light")}
    ${button("move","Move","FolderInput","light")}
    ${button("export-picked","Export","Download","light")}
  </div>` : ""
  const empty = state.search || status
    ? blank("No matches", "Try a different title or clear your filters.", button("clear","Clear filters","X"))
    : section === "trash"
      ? blank("Trash is empty", "Removed papers will appear here.", "", "Trash2")
      : section === "stars" || section === "reading"
        ? blank("Nothing here yet", section === "stars" ? "Bookmark a paper to find it here." : "Set a paper’s status to Reading.", button("all", "All papers", "LibraryBig"))
        : section === "folder" ? blank("This collection is empty", "Select papers in your library, then choose Move.", button("all", "All papers", "LibraryBig"))
          : blank("Add your first paper", "Choose PDFs or import references from a database.",
            button("add", "Add papers", "Plus", "primary") + (state.email ? button("copy-guest","Copy guest papers","Files","light") : ""))
  const selectedSet = new Set(selected)
  const cards = items.slice(0, state.limit).map(p => paperCard(p, state, selectedSet)).join("")
  const guest = !state.email && state.plan && section === "all" && !state.selecting && !state.search
  const hint = guest ? `<p class="guest-line">
    <span>${settings.sample ? `<b>Sample library</b> · Try up to ${state.plan.papers} of your own papers.`
      : "Your guest notes last until you close this tab."}</span>
    <button class="plan-link" data-do="plans">View plans</button></p>` : ""
  return headline(title, items.length, folderEdit + actions) + hint + selection +
    (cards ? `<div class="papers ${view}">${cards}</div>` : empty) +
    (items.length > state.limit ? button("more-results","Show more papers","Plus","outline load-more") : "")
}
