// This temporary desk never writes to the guest or account library.
import { findInText, noteFields } from "./analysis.js"
import { readPdf, isPdf } from "./pdf.js"
import { toCsv } from "./references.js"
import { download, esc } from "./ui.js"

const byId = id => document.getElementById("quick-" + id)
const panel = document.getElementById("quick")
const picker = byId("files"), demo = byId("demo"), term = byId("term")
const list = byId("papers"), message = byId("message")
let dirty = false
let papers = []
let busy = false

function status(text, error = false) {
  message.classList.toggle("error", error)
  message.textContent = text
}

function controls() {
  const full = papers.length === 2
  byId("desk").hidden = !papers.length
  panel.querySelector(".quick-top").classList.toggle("full", full)
  byId("heading").textContent = ["Choose two PDFs", "Add a second PDF", "Two papers ready"][papers.length]
  picker.multiple = !papers.length
  byId("label").textContent = papers.length ? "Choose a second PDF" : "Choose PDFs or drop them here"
  panel.querySelector(".quick-pick").hidden = full
  demo.hidden = !!papers.length
  picker.disabled = full || busy
  demo.disabled = byId("clear").disabled = busy
}

function excerpts(paper, query) {
  const first = paper.pages.findIndex(page => page.trim())
  if (first < 0) return "<p>No searchable text. Run OCR on the original scan to search it.</p>"
  if (!query) {
    const page = paper.pages[first]
    return '<p><small>Page ' + (first + 1) + '</small>' + esc(page.slice(0, 300)) + (page.length > 300 ? "…" : "") + "</p>"
  }
  const { count, snippets } = findInText(paper, query)
  if (!count) return "<p>No exact matches. Try a shorter phrase.</p>"
  return "<small>" + count + (count === 1 ? " match" : " matches") + (count > 4 ? " · first four shown" : "") + "</small>" +
    snippets.map(s => '<p><small>' + s.source + '</small>' + esc(s.before) + "<mark>" + esc(s.match) +
      "</mark>" + esc(s.after) + "</p>").join("")
}

function search() {
  const query = term.value.trim()
  papers.forEach((paper, index) => {
    list.children[index].querySelector(".excerpts").innerHTML = excerpts(paper, query)
  })
}

function append(paper) {
  const article = document.createElement("article")
  const letter = papers.length ? "B" : "A"
  article.innerHTML = '<span class="eyebrow">Paper ' + letter + ' · ' + paper.pages.length +
    (paper.pages.length === 1 ? " page" : " pages") + '</span><h3>' + esc(paper.title) +
    '</h3><div class="excerpts" tabindex="0" aria-live="polite"></div>' +
    Object.entries(noteFields).map(([key, label]) =>
      '<label>' + label + '<textarea aria-label="Paper ' + letter + ' ' + label +
      '" data-field="' + key + '" rows="2" autocomplete="off"></textarea></label>').join("")
  list.append(article)
  papers.push(paper)
}

async function exampleFiles() {
  return Promise.all(["Field-A.pdf", "Field-B.pdf"].map(async name => {
    const response = await fetch("/examples/" + name)
    if (!response.ok) throw Error("Example unavailable. Try your own PDFs.")
    return new File([await response.blob()], name, { type: "application/pdf" })
  }))
}

async function load(files, example = false) {
  if (busy) return
  if (files.length > 2 - papers.length) {
    return status(papers.length === 2 ? "Download your notes and clear files before starting again." :
      "Choose " + (2 - papers.length) + " more PDF" + (papers.length ? "." : "s at most."), true)
  }
  busy = true
  controls()
  const errors = []
  try {
    if (example) {
      status("Opening the two fictional reports…")
      files = await exampleFiles()
      term.value = "canopy"
    }
    for (const file of files) {
      try {
        if (!isPdf(file)) throw Error("Choose a PDF file.")
        status("Opening " + file.name)
        const result = await readPdf(file, line => status(file.name + " · " + line))
        append(result.papers[0])
      } catch (error) {
        errors.push(file.name + " — " + error.message)
      }
    }
    search()
    status(errors.join(" ") || (example ? "Fictional reports · Showing matches for “canopy”." :
      papers.length === 1 ? "First paper ready. Choose another to compare." : "Search below or enter your own notes."), !!errors.length)
  } catch (error) {
    status(error.message, true)
  } finally {
    busy = false
    controls()
  }
}

picker.addEventListener("change", () => {
  const files = [...picker.files]
  picker.value = ""
  if (files.length) load(files)
})
demo.addEventListener("click", () => load([], true))
document.addEventListener("dragover", event => {
  if (!event.dataTransfer.types.includes("Files")) return
  event.preventDefault()
  panel.classList.add("dragging")
})
document.addEventListener("dragleave", event => {
  if (!event.relatedTarget) panel.classList.remove("dragging")
})
document.addEventListener("drop", event => {
  panel.classList.remove("dragging")
  if (!event.dataTransfer.files.length) return
  event.preventDefault()
  load([...event.dataTransfer.files])
  panel.scrollIntoView({block: "start"})
})
byId("search").addEventListener("submit", event => {
  event.preventDefault()
  search()
  status(term.value.trim() ? "Showing matches for “" + term.value.trim() + "”." : "Showing the first passage in each paper.")
})
byId("export").addEventListener("click", () => {
  const rows = papers.map((paper, index) => {
    const row = {...paper}
    for (const field of list.children[index].querySelectorAll("textarea")) row[field.dataset.field] = field.value
    return row
  })
  download("indexleaf-comparison.csv", toCsv(rows), "text/csv;charset=utf-8")
  dirty = false
})
byId("clear").addEventListener("click", () => {
  if (dirty &&
      !confirm("Clear these files and notes? Download your CSV first if you need a copy.")) return
  papers = []
  dirty = false
  list.replaceChildren()
  term.value = ""
  controls()
  status("")
  picker.focus()
})
list.addEventListener("input", () => { dirty = true })
window.addEventListener("beforeunload", event => {
  if (!dirty) return
  event.preventDefault()
  event.returnValue = true
})
controls()
