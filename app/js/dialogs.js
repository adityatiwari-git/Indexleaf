import { esc, tool, icon, cover, button, options, cite, citationLinks } from "./ui.js"
import { statuses, noteFields } from "./analysis.js"
import { folders } from "./library.js"
import { usage } from "./plans.js"

export const dialog = document.querySelector("dialog")
const artwork = ["Protein", "Neuron", "DNA", "Cell", "Fern", "Network", "Coral", "Butterfly", "Brain", "Diatoms", "Blood cells", "Glacier"]

export function show(title, contents, size = "") {
  dialog.className = size
  dialog.innerHTML = `<div class="between modal-head"><h2 id="modal-title">${esc(title)}</h2>
    ${title === "Importing" ? "" : tool("close","X","Close")}</div><div class="modal-body">${contents}</div>`
  if (!dialog.open) dialog.showModal()
  dialog.querySelector(".modal-body").scrollTop = 0
  dialog.querySelector("[autofocus]")?.focus()
}

function action(text) {
  return `<div class="form-buttons">${button("close","Cancel", "", "light")}<button class="btn primary">${esc(text)}</button></div>`
}

export function choices(title, items) {
  const links = items.map(([key,label,symbol,id,selected]) =>
    `<button class="option ${key === "erase" ? "danger" : ""}" data-do="${key}" data-id="${esc(id)}">
      ${icon(symbol)}<span>${esc(label)}</span>${selected ? icon("Check") : ""}</button>`)
  show(title, links.join(""), "narrow")
}

export function statusMenu(p) {
  choices("Reading status",statuses.map(s => ["status-" + s,s,"BookOpen",p.id,s === p.status]))
}

function folderHint(state) {
  return state.email ? "" : "<small>Guest collection changes last until this tab closes.</small>"
}

export function folderDialog(state, name = "") {
  show(name ? "Edit collection" : "New collection",
    `<form id="folder-form" data-original="${esc(name)}">
      <label>Collection name<input name="name" maxlength="64" value="${esc(name)}" autofocus required></label>
      ${name ? button("unfolder","Remove collection","Trash2","light danger") : ""}
      ${folderHint(state)}${action(name ? "Save" : "Create collection")}</form>`)
}

export function moveDialog(state) {
  show("Move papers",`<form id="move-form">
    <label>Collection<select name="folder"><option value="">No collection</option>${options(folders(state))}</select></label>
    <label>Or create one<input name="new" maxlength="64"></label>${folderHint(state)}${action("Move")}</form>`)
}

export function addDialog(state) {
  const {remaining, total} = usage(state)
  show("Add papers", `<div class="plan-summary"><span>${state.plan.name} plan</span>
      <button class="plan-link" data-do="plans">${remaining} of ${total} slots available</button></div>
    <p>${state.email ? (state.access.hosted ? "Papers and PDFs will be uploaded to your account." + (state.access.privatePreview ? " Use practice files only." : "") : "New papers go to My library on this computer.") : "Papers stay in this browser. Notes and collection changes last for this tab."}</p>
    <label class="drop" id="drop">
      ${icon("Upload", 28)}<b>Choose files or drop them here</b>
      <small>PDF, RIS, NBIB, BibTeX, CSV, TSV or Indexleaf backup</small>
      <input type="file" multiple id="files" accept="application/pdf,.pdf,.ris,.nbib,.bib,.bibtex,.csv,.tsv,.txt,.json">
    </label>
    ${button("discover",state.email ? "Find papers online" : "Find papers online · Log in",state.email ? "Search" : "Lock","option")}
    ${button("manual","Enter paper details","Pencil","option")}
    ${button("paste","Paste references","ClipboardList","option")}
    <small>Up to 30 files per batch and 30 MB per file. Scans need a text layer for search.</small>`)
}

export function pasteDialog() {
  show("Paste references", `<form id="paste-form">
    <label>RIS, NBIB, BibTeX or a table with a Title column
      <textarea name="raw" rows="9" required autofocus placeholder="Title,Authors,Year,Journal,DOI"></textarea>
    </label>${action("Import")}</form>`)
}

export function metadataDialog(state, p = {}) {
  const list = p.id ? folders(state) : state.settings.myFolders
  show(p.id ? "Edit paper" : "Add a paper", `<form id="metadata-form" data-id="${esc(p.id)}">
    <label>Title<textarea name="title" rows="2" maxlength="1500" required autofocus>${esc(p.title)}</textarea></label>
    <label>Authors<input name="authors" placeholder="Separate names with a semicolon" value="${esc(p.authors)}"></label>
    <div class="field-pair"><label>Journal<input name="journal" value="${esc(p.journal)}"></label>
    <label>Year<input inputmode="numeric" pattern="[0-9]{4}" maxlength="4" name="year" value="${esc(p.year)}"></label></div>
    <div class="field-pair"><label>DOI<input name="doi" value="${esc(p.doi)}"></label>
    <label>PubMed ID<input name="pmid" inputmode="numeric" pattern="[0-9]+" value="${esc(p.pmid)}"></label></div>
    <div class="field-pair">
      <label>Collection<select name="folder"><option value="">No collection</option>${options(list,p.folder)}</select></label>
      <label>Cover<select name="cover"><option value="">Plain</option>
        ${artwork.map((name,i) => `<option value="${i}" ${p.cover === i ? "selected" : ""}>${name}</option>`).join("")}
      </select></label>
    </div>
    <label>Abstract<textarea name="abstract" rows="3">${esc(p.abstract)}</textarea></label>
    ${action(p.id ? "Save changes" : "Add to My library")}</form>`)
}

export function notesDialog(p, email) {
  show("Research notes", `<form id="notes-form" data-id="${p.id}">
    <p>${esc(p.title)}</p>
    ${email ? "" : `<small class="draft-note">Guest edits last for this tab. ${p.sample ? "Export your notes to keep them." : "Save before registering, then copy the paper into your account."}</small>`}
    ${Object.entries(noteFields).map(([field,label]) => `<label>${label}
      <textarea rows="2" name="${field}">${esc(p[field])}</textarea></label>`).join("")}
    ${action(email ? "Save notes" : "Save for this tab")}</form>`)
}

export function detail(p) {
  const notes = Object.entries(noteFields).filter(([key]) => p[key])
  const text = p.pages?.some(Boolean)
  show("Paper details", `<div class="detail">
    ${cover(p)}<h2>${esc(p.title)}</h2><p>${esc(cite(p))}</p>
    <div class="links">${citationLinks(p)}</div>
    <div class="detail-actions">
      ${p.pdf ? button("pdf","Open PDF","FileText","primary",p.id)
        : p.sample ? "" : `<label class="btn outline attach">${icon("FilePlus2")}Attach PDF
          <input type="file" id="attach" accept="application/pdf,.pdf" data-id="${esc(p.id)}"></label>`}
      ${text ? button("text","Read text","ScanText","outline",p.id) : ""}
      ${button("notes","Notes","NotebookPen", p.pdf ? "outline" : "primary",p.id)}
      ${button("edit","Edit","Pencil","outline",p.id)}
      ${!p.trashed ? button("add-compare","Compare","Columns2","outline",p.id) : ""}
      ${tool("star","Bookmark",p.star ? "Remove bookmark" : "Bookmark paper",p.id,p.star ? "on" : "")}
    </div>
    <small>${esc([p.folder, p.status, p.source, p.attachment].filter(Boolean).join(" · "))}</small>
    ${p.sample ? "<small>Sample reference. Cover art is illustrative.</small>" : ""}
    ${p.pdf && !text ? "<p>No searchable text found. This may be a scan.</p>" : ""}
    ${p.abstract ? `<h3>Abstract</h3><p>${esc(p.abstract)}</p>` : ""}
    ${notes.map(([field,label]) => `<h3>${label}</h3><p class="retain">${esc(p[field])}</p>`).join("")}
    </div>`,"wide")
}

export function textDialog(p, index = 0) {
  const next = index + 1
  show("Extracted text", `<div class="between page-toolbar">
    ${index ? button("page-" + (index-1),"Previous","","outline",p.id) : "<span></span>"}
    <b>Page ${next} of ${p.pages.length}</b>
    ${next < p.pages.length ? button("page-" + next,"Next","","outline",p.id) : "<span></span>"}</div>
    <p class="reading-text">${esc(p.pages[index] || "No text on this page.")}</p>
    ${button("open","Paper details","FileText","outline",p.id)}`,"wide")
}

export function exportDialog(count) {
  show("Export " + count + (count === 1 ? " paper" : " papers"), `
    ${button("csv", "CSV with notes", "Table2", "option")}
    ${button("ris", "RIS references", "FileStack", "option")}
    ${button("bib", "BibTeX references", "FileStack", "option")}
    ${button("json", "Indexleaf backup", "Braces", "option")}
    <p class="sub">A backup includes notes, paper details and extracted text. Keep your original PDFs separately.</p>`)
}

export function guide(state) {
  show("Quick guide", `<div class="detail">
    <h3>Start a library</h3><p>Add a PDF or import references. Your first import opens My library. Switch back to the examples from the bottom of the sidebar.</p>
    <h3>Find papers online</h3><p>Log in and choose Find papers. Search one database by title or DOI and tick the papers you want. This saves citations and available abstracts. You can attach a PDF later.</p>
    <h3>Match a PDF to a reference</h3><p>Open the reference and choose Attach PDF. Check the title first. This keeps your citation and notes.</p>
    <h3>Read and compare</h3><p>Open a paper to correct its details and take notes. Choose Select, mark up to ${state.plan.compare} papers and click Compare. Use Find to check a phrase against the source text.</p>
    <h3>Check before removing</h3><p>Two records can share a title and still describe different publications. Review both originals first. You can restore papers from Trash.</p>
    <h3>Keep a copy</h3><p>${state.email ? "Account papers are saved on the computer running Indexleaf. Other sessions can reload your changes." : "Guest papers stay in this browser. New notes and collection changes last for this tab. Register, then copy guest papers to keep them with your notes."} Export a backup regularly and keep your original PDFs.</p>
    <h3>Shortcuts</h3><p>Press / to search. Press Esc to close a window.</p>
  </div>`)
}
