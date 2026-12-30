import * as guest from "./storage.js"
import * as account from "./account.js"
import { active, folders, results, sidebar, topbar, collectionPage, librarySections } from "./library.js"
import { comparePage, comparisonSet, duplicatePage, insightsPage, pickerList } from "./tools.js"
import { doiKey, statuses } from "./analysis.js"
import { toCsv, toRis } from "./references.js"
import { readBatch } from "./imports.js"
import { readPdf } from "./pdf.js"
import { esc, button, download } from "./ui.js"
import * as modal from "./dialogs.js"

const $ = selector => document.querySelector(selector)
const { openLibrary, read, save } = account.email ? account : guest
const state = { email: account.email, section: "all", search: "", sort: "Date added", status: "", limit: 48,
  selected: [], selecting: false, compareIds: [], pickerSearch: "", phrase: "", scope: "" }
const getPaper = id => state.papers.find(p => p.id === id)
const dialog = modal.dialog
let exporting = [], moving = [], importing = false, toastTimer, searchTimer

function notify(message) {
  clearTimeout(toastTimer)
  $("#toast").textContent = message
  toastTimer = setTimeout(() => $("#toast").textContent = "", 3700)
}

function report(error) {
  console.error(error)
  const message = error.name === "QuotaExceededError"
    ? "Browser storage is full. Export a backup before removing any papers." : error.message
  if (!dialog.open) return notify(message)
  dialog.querySelector(".warning")?.remove()
  const alert = document.createElement("p")
  alert.className = "warning"
  alert.role = "alert"
  alert.textContent = message
  $(".modal-body").prepend(alert)
  $(".modal-body").scrollTop = 0
}

function renderContent() {
  const views = { compare: comparePage, insights: insightsPage, duplicates: duplicatePage }
  const page = views[state.section] || collectionPage
  $("#content").innerHTML = page(state)
}

function render() {
  $("#sidebar").innerHTML = sidebar(state)
  $("#topbar").innerHTML = topbar(state)
  renderContent()
}

function go(section = "all", folder = "") {
  clearTimeout(searchTimer)
  dialog.close()
  document.body.classList.remove("drawer")
  Object.assign(state, {section, folder, search: "", status: "", limit: 48,
    selected: [], selecting: false, phrase: "", pickerSearch: "", scope: ""})
  render()
  window.scrollTo(0, 0)
}

// Reflect changes on screen only after the transaction succeeds.
async function update(changes, rerender = true) {
  await save(changes)
  if (changes.settings) state.settings = changes.settings
  if (changes.papers) {
    const map = new Map(state.papers.map(p => [p.id, p]))
    for (const p of changes.papers) map.set(p.id, p)
    state.papers = [...map.values()]
  }
  if (changes.remove) state.papers = state.papers.filter(p => !changes.remove.includes(p.id))
  if (rerender) {
    dialog.close()
    render()
  }
}

async function preference(values, rerender = true) {
  await update({settings: {...state.settings, ...values}}, rerender)
}

async function switchLibrary(sample) {
  await preference({sample}, false)
  state.compareIds = []
  go()
}

function folderSettings(names) {
  const key = state.settings.sample ? "sampleFolders" : "myFolders"
  return {...state.settings, [key]: names}
}

async function renameFolder(original, name) {
  const names = folders(state).filter(x => x !== original)
  if (name && names.includes(name)) throw Error("That collection already exists.")
  if (name) names.push(name)
  const papers = original ? state.papers.filter(p => !!p.sample === state.settings.sample && p.folder === original)
    .map(p => ({...p, folder: name})) : []
  await update({papers, settings: folderSettings(names)}, false)
  if (name) go("folder", name)
  else go()
}

async function addPapers(rows, files = []) {
  if (!rows.length) throw Error("No papers to add.")
  if (rows.length + state.papers.filter(p => !p.sample).length > 10000) throw Error("This library holds up to 10,000 papers, including trash.")
  const target = !state.settings.sample && state.section === "folder" ? state.folder : ""
  const time = Date.now()
  const papers = rows.map((row,i) => ({
    status:"Unread", star:false, ...row, id:row.id || crypto.randomUUID(),
    folder:row.folder || target, added:time - i, sample:false
  }))
  const myFolders = [...new Set([...state.settings.myFolders,...papers.map(p => p.folder).filter(Boolean)])]
  await update({papers, files, settings:{...state.settings, sample:false, myFolders}}, false)
  state.compareIds = []
  state.sort = "Date added"
  go()
  notify("Added " + papers.length + (papers.length === 1 ? " paper" : " papers"))
}

async function attachPdf(paper, file) {
  if (!paper) throw Error("Paper not found.")
  if (!file || !/\.pdf$/i.test(file.name)) throw Error("Choose a PDF.")
  if (file.size > 30 * 1024 * 1024) throw Error("File exceeds 30 MB.")
  importing = true
  modal.show("Importing", '<p id="progress" role="status">Reading PDF…</p>')
  try {
    const result = await readPdf(file, line => $("#progress").textContent = line)
    const updated = { ...paper, pages:result.papers[0].pages, pdf:true, attachment:file.name }
    await update({ papers:[updated], files:[[paper.id,file]] }, false)
    render()
    modal.detail(updated)
  } catch (error) {
    modal.show("Could not attach PDF", button("open", "Return to paper", "", "outline", paper.id))
    report(error)
  } finally { importing = false }
}

async function importFiles(files) {
  if (!files.length || importing) return
  importing = true
  modal.show("Importing", '<p id="progress" role="status">Reading files…</p>')
  try {
    const batch = await readBatch(files, line => $("#progress").textContent = line)
    if (batch.papers.length) await addPapers(batch.papers, batch.attachments)
    else dialog.close()
    if (batch.messages.length || !batch.papers.length) {
      modal.show("Import report", `<p>${batch.papers.length} added.</p>
        ${batch.messages.map(line => `<p>${esc(line)}</p>`).join("")}
        ${button("close", "Close", "", "primary")}`)
    }
  } catch (error) {
    modal.show("Import stopped", button("add","Choose files","Upload"))
    report(error)
  } finally { importing = false }
}

function offerExport(list) {
  if (!list.length) return notify("No papers to export.")
  exporting = list
  modal.exportDialog(list.length)
}

function writeExport(type) {
  const backup = () => JSON.stringify({
    format:"Indexleaf-1", papers:exporting.map(({pdf, attachment, id, sample, trashed, added, ...paper}) => paper)
  })
  const formats = {csv:[toCsv, "text/csv"], ris:[toRis, "application/x-research-info-systems"], json:[backup,"application/json"]}
  const [encode, mime] = formats[type]
  const data = encode(exporting)
  if (type === "json" && new Blob([data]).size > 30*1024*1024) throw Error("Export smaller groups. The backup limit is 30 MB.")
  download("Indexleaf." + type, data, mime)
  dialog.close()
}

function chooseCompare(ids) {
  state.compareIds = ids
  state.choosingCompare = ids.length < 2
  go("compare")
}

function showOptions(p) {
  const items = p.trashed ? [["restore","Restore","Undo2"],["erase","Delete permanently","Trash2"]] : [
    ["open","Paper details","FileText"], ["notes","Research notes","NotebookPen"], ["add-compare","Compare with…","Columns2"],
    ["move-one","Move to collection","FolderInput"], ["edit","Edit details","Pencil"], ["trash","Move to trash","Trash2"]]
  modal.choices("Paper options", items.map(item => [...item, p.id]))
}

async function openPdf(p) {
  const file = await read("files",p.id)
  if (!file) throw Error("The original PDF is missing.")
  const url = URL.createObjectURL(new Blob([file],{type:"application/pdf"}))
  modal.show("PDF", `<a href="${url}" target="_blank" rel="noopener">Open in a new tab</a>
    <iframe src="${url}" title="Original document"></iframe>`, "reader")
  dialog.addEventListener("close", () => URL.revokeObjectURL(url), {once:true})
}

function ask(title, message, confirmAction, id) {
  modal.show(title, `<p>${esc(message)}</p><div class="form-buttons">${button("close","Cancel","","light")}
    ${button(confirmAction, "Remove", "", "delete", id)}</div>`)
}

async function act(action, id) {
  if (importing) return
  const p = getPaper(id)
  const settings = state.settings
  if (action.startsWith("page-")) return p && modal.textDialog(p, Number(action.slice(5)))
  if (action.startsWith("status-")) return p && update({papers:[{...p, status:action.slice(7)}]})
  switch (action) {
    case "close": return dialog.close()
    case "menu": return document.body.classList.toggle(matchMedia("(max-width: 820px)").matches ? "drawer" : "collapsed")
    case "all": return go()
    case "nav": return go(id)
    case "folder": return go("folder", folders(state)[Number(id)])
    case "guide": return modal.guide(state.email)
    case "switch": return modal.choices("Choose library", [
      ["personal","My library","HardDrive","",!settings.sample],
      ["examples","Sample library","BookCopy","",settings.sample]])
    case "examples": return switchLibrary(true)
    case "personal": return switchLibrary(false)
    case "grid": case "list": return preference({view:action})
    case "filter": return modal.choices("Reading status", ["", ...statuses].map(s =>
      ["filter-by",s || "All statuses","BookOpen",s,s===state.status]))
    case "filter-by":
      state.status = id
      state.selected = []
      dialog.close()
      return renderContent()
    case "clear": state.status = state.search = ""; return render()
    case "more-results": state.limit += 48; return renderContent()
    case "add": return modal.addDialog(state)
    case "manual": return modal.metadataDialog(state)
    case "paste": return modal.pasteDialog()
    case "open": return p && modal.detail(p)
    case "pdf": return p && openPdf(p)
    case "text": return p && modal.textDialog(p)
    case "edit": return p && modal.metadataDialog(state,p)
    case "notes": return p && modal.notesDialog(p)
    case "status": return p && modal.statusMenu(p)
    case "more": return p && showOptions(p)
    case "star": return p && update({papers:[{...p, star:!p.star}]})
    case "trash": case "restore":
      if (!p) return
      await update({papers:[{...p, trashed:action === "trash"}]})
      state.compareIds = state.compareIds.filter(x => x !== id)
      return notify(action === "trash" ? "Moved to Trash. Restore it from the sidebar." : "Paper restored")
    case "erase": return ask("Delete permanently?", "This removes the paper, any attached PDF and your notes from this library.", "erase-confirm",id)
    case "erase-confirm": return update({remove:[id]})
    case "new-folder": return modal.folderDialog()
    case "edit-folder": return modal.folderDialog(state.folder)
    case "unfolder": return ask("Remove collection?", "The papers will stay in All papers.", "remove-folder")
    case "remove-folder": return renameFolder(state.folder, "")
    case "select":
      state.selecting = !state.selecting
      state.selected = []
      return renderContent()
    case "pick":
      state.selected = state.selected.includes(id) ? state.selected.filter(x => x !== id) : [...state.selected,id]
      return renderContent()
    case "move-one": case "move":
      moving = action === "move-one" ? [id] : state.selected
      if (!moving.length) return notify("Select at least one paper.")
      return modal.moveDialog(state)
    case "compare-picked":
      if (state.selected.length < 2 || state.selected.length > 4) return notify("Select two to four papers.")
      return chooseCompare(state.selected)
    case "add-compare": return chooseCompare([id])
    case "choose": state.choosingCompare = true; return renderContent()
    case "make-table":
      if (state.compareIds.length < 2) return notify("Select at least two papers.")
      state.choosingCompare = false
      return renderContent()
    case "scope": {
      const nonEmpty = [...new Set(active(state).map(x => x.folder).filter(Boolean))]
      return modal.choices("Collection",["",...nonEmpty].map(name =>
        ["scope-change",name || "All collections","Folder",name,name===state.scope]))
    }
    case "scope-change": state.scope = id; dialog.close(); return renderContent()
    case "clear-phrase": state.phrase = ""; return renderContent()
    case "ignore": return preference({ignored: [...new Set([...settings.ignored, id])]})
    case "reset-ignored": return preference({ignored:[]})
    case "export-picked": return offerExport(state.selected.map(getPaper).filter(Boolean))
    case "export": {
      if (state.section === "compare") return offerExport(comparisonSet(state))
      if (state.section === "insights" && state.scope) return offerExport(active(state).filter(x => x.folder === state.scope))
      return offerExport(results(state))
    }
    case "csv": case "json": case "ris": return writeExport(action)
  }
}

async function submit(form) {
  const data = Object.fromEntries(new FormData(form))
  const p = getPaper(form.dataset.id)
  switch (form.id) {
    case "folder-form":
      if (!data.name.trim()) throw Error("Enter a collection name.")
      return renameFolder(form.dataset.original,data.name.trim())
    case "move-form": {
      const folder = data.new.trim() || data.folder
      const names = [...new Set([...folders(state),folder].filter(Boolean))]
      await update({papers:moving.map(id=>({...getPaper(id),folder})),settings:folderSettings(names)}, false)
      moving = []
      state.selected = []
      state.selecting = false
      dialog.close()
      render()
      return notify("Collection updated")
    }
    case "paste-form": return importFiles([new File([data.raw],"Pasted references.txt")])
    case "metadata-form":
      if (!data.title.trim()) throw Error("Enter the paper title.")
      data.title = data.title.trim()
      data.doi = doiKey(data.doi)
      data.cover = data.cover === "" ? null : Number(data.cover)
      return p ? update({papers:[{...p,...data}]}) : addPapers([{...data,source:"Manual entry"}])
    case "notes-form":
      await update({papers:[{...p,...data}]})
      return notify(state.email ? "Notes saved to your account" : "Notes saved on this device")
    case "find-text":
      state.phrase = data.term.trim()
      return renderContent()
  }
}

function search(input) {
  if (input.id === "picker-search") {
    state.pickerSearch = input.value
    const list = $(".picker")
    if (list) list.innerHTML = pickerList(state)
    return
  }
  if (input.id !== "search") return
  if (!librarySections.includes(state.section)) {
    state.section = "all"
    $("#sidebar").innerHTML = sidebar(state)
  }
  state.selected = []
  state.search = input.value
  state.limit = 48
  clearTimeout(searchTimer)
  searchTimer = setTimeout(renderContent, 100)
}

function listen() {
  document.addEventListener("click", event => {
    const control = event.target.closest("[data-do]")
    if (control) act(control.dataset.do, control.dataset.id).catch(report)
    if (event.target === dialog && !importing) dialog.close()
  })
  dialog.addEventListener("cancel", event => { if (importing) event.preventDefault() })
  document.addEventListener("submit",event => {
    if (event.target.id === "logout-form") return
    event.preventDefault()
    submit(event.target).catch(report)
  })
  document.addEventListener("change", event => {
    const el = event.target
    if (el.id === "sort") { state.sort = el.value; renderContent() }
    if (el.id === "files") importFiles([...el.files])
    if (el.id === "attach") attachPdf(getPaper(el.dataset.id), el.files[0]).catch(report)
    if (el.dataset.pick) {
      const id = el.dataset.pick
      if (el.checked && state.compareIds.length >= 4) {
        el.checked = false
        return notify("Compare up to four papers at a time.")
      }
      state.compareIds = el.checked ? [...state.compareIds,id] : state.compareIds.filter(x=>x !== id)
      const count = state.compareIds.length
      const makeBtn = $('[data-do="make-table"]')
      if (makeBtn) makeBtn.lastChild.textContent = "Compare " + count + (count === 1 ? " paper" : " papers")
    }
  })
  document.addEventListener("input", event => search(event.target))
  document.addEventListener("keydown",event => {
    if (dialog.open) return
    if (event.key === "Escape") document.body.classList.remove("drawer")
    if (event.key === "/" && !event.target.matches("input,textarea,select")) {
      event.preventDefault()
      $("#search").focus()
    }
  })
  document.addEventListener("dragover",event => {
    if (event.dataTransfer.types.includes("Files")) event.preventDefault()
  })
  document.addEventListener("drop",event => {
    event.preventDefault()
    if (!dialog.open || $("#drop")) importFiles([...event.dataTransfer.files])
  })
}

try {
  account.watchSession()
  Object.assign(state, await openLibrary())
  listen()
  render()
} catch (error) {
  $("#content").innerHTML = state.email
    ? '<h1>Library unavailable</h1><p>Check the local server and reload the page.</p><button class="btn outline" form="logout-form">Log out</button>'
    : '<h1>Guest library unavailable</h1><p>Allow browser storage or <a href="/login/">log in</a> to open an account.</p>'
  console.error(error)
}
