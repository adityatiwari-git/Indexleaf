import * as guest from "./storage.js"
import * as account from "./account.js"
import { active, folders, results, sidebar, topbar, collectionPage, librarySections } from "./library.js"
import { comparePage, comparisonSet, duplicatePage, insightsPage, pickerList } from "./tools.js"
import { doiKey, statuses } from "./analysis.js"
import { toBibtex, toCsv, toRis } from "./references.js"
import { readBatch } from "./imports.js"
import { readPdf } from "./pdf.js"
import { connectSearch, searchForm } from "./discovery.js"
import { esc, button, download } from "./ui.js"
import * as modal from "./dialogs.js"
import { capacityMessage, copyCandidates, copyForm, hasReports, planPanel, projectForm, projectList, shouldShowVerifyNotice, usage, verifyDismissKey } from "./plans.js"
import { reviewsListPage, reviewWorkspacePage } from "./reviews.js"
import { canLeaveReview, hasUnsavedReview, persistReview, handleEvidenceCellChange, handleReviewAction, handleReviewImportFile, handleReviewSubmit, handleScreeningNoteChange, handleScreeningShortcut, loadReviewsList } from "./review-actions.js"

const $ = selector => document.querySelector(selector)
const access = JSON.parse($("#library-access").textContent)
const userId = document.body.dataset.userId || ""
const signedIn = access.current !== "guest"
const { openLibrary, read, save } = signedIn ? account : guest
const state = { access, plan:access.plans[access.current], email:account.email, section: "all", search: "", sort: "Date added", status: "", limit: 48,
  selected: [], selecting: false, compareIds: [], pickerSearch: "", phrase: "", scope: "",
  reviewsList: [], review: null, revRevision: 0, revTab: "overview", revStage: "ta", revFilter: "pending",
  revQueueIdx: 0, revSaveStatus: "saved", revConflict: false, revExcludeOpen: "", revStudyPick: [] }
const getPaper = id => state.papers.find(p => p.id === id)
const dialog = modal.dialog
let exporting = [], moving = [], importing = false, toastTimer, searchTimer
let guestChoices = []

function notify(message, isError = false) {
  clearTimeout(toastTimer)
  const toast = $("#toast")
  toast.classList.toggle("is-error", !!isError)
  toast.textContent = message
  toastTimer = setTimeout(() => {
    toast.textContent = ""
    toast.classList.remove("is-error")
  }, isError ? 5200 : 3700)
}

function showPlans(reason = "") {
  modal.show("Plans and usage", planPanel(state, reason), "plans-dialog")
}

function verifyStorage() {
  try { return sessionStorage } catch { return null }
}

function syncVerifyNotice(verified = access.emailVerified) {
  const notice = $("#verify-notice")
  if (!notice) return
  if (typeof verified === "boolean") access.emailVerified = verified
  const storage = verifyStorage()
  // Clear legacy shared dismissal key without copying it to any account.
  try { storage?.removeItem("indexleaf-verify-dismissed") } catch {}
  notice.hidden = !(signedIn && shouldShowVerifyNotice({
    userId,
    emailVerified: access.emailVerified,
    storage,
  }))
}

function checkUpdates(changed, plan = access.current, emailVerified = access.emailVerified) {
  syncVerifyNotice(emailVerified)
  if (!changed && plan === access.current) return
  const notice = $("#sync-notice")
  notice.querySelector("span").textContent = changed
    ? "Another session saved changes. Copy any unsaved edits before reloading."
    : "Your plan has changed. Reload to see your new limits."
  notice.hidden = false
}

function report(error) {
  if (error.status === 409) checkUpdates(true)
  if (error.code === "paper_limit") return showPlans(error.message)
  console.error(error)
  const message = error.name === "QuotaExceededError"
    ? "Browser storage is full. Export a backup before removing any papers." : error.message
  if (!dialog.open) return notify(message, true)
  dialog.querySelector(".warning")?.remove()
  const alert = document.createElement("p")
  alert.className = "warning"
  alert.role = "alert"
  alert.textContent = message
  $(".modal-body").prepend(alert)
  $(".modal-body").scrollTop = 0
}

function reviewCtx() {
  return {
    state, render, renderContent, notify, report, showPlans,
    addPapersToLibrary: rows => addPapers(rows, [], { navigate: false })
  }
}

function renderContent() {
  const views = {
    compare: comparePage,
    insights: insightsPage,
    duplicates: duplicatePage,
    reviews: s => s.review ? reviewWorkspacePage(s) : reviewsListPage(s)
  }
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
  // Keep the selection available to the New review dialog, even after a previous review.
  const selected = section === "reviews" ? state.selected : []
  if (selected.length) state.review = null
  Object.assign(state, {section, folder, search: "", status: "", limit: 48,
    selected, selecting: false, phrase: "", pickerSearch: "", scope: ""})
  if (section === "reviews" && !state.review) {
    render()
    loadReviewsList(state, renderContent, report)
  } else {
    render()
  }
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
  state.projectId = ""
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

async function addPapers(rows, files = [], { navigate = true } = {}) {
  if (!rows.length) throw Error("No papers to add.")
  const problem = capacityMessage(state, rows.length)
  if (problem) throw Object.assign(Error(problem), {code:"paper_limit"})
  const target = !state.settings.sample && state.section === "folder" ? state.folder : ""
  const time = Date.now()
  const papers = rows.map((row,i) => ({
    status:"Unread", star:false, ...row, id:row.id || crypto.randomUUID(),
    folder:row.folder || target, added:time - i, sample:false
  }))
  const myFolders = [...new Set([...state.settings.myFolders,...papers.map(p => p.folder).filter(Boolean)])]
  await update({papers, files, settings:{...state.settings, sample:false, myFolders}}, false)
  state.compareIds = []
  state.projectId = ""
  state.sort = "Date added"
  if (navigate) go()
  else render()
  notify("Added " + papers.length + (papers.length === 1 ? " paper" : " papers"))
  return papers
}

function findPapers() {
  if (!signedIn) return showPlans("Log in or create a free account to search PubMed, Crossref and OpenAlex.")
  const {remaining} = usage(state)
  if (!remaining) return showPlans(capacityMessage(state, 1))
  const destination = !state.settings.sample && state.section === "folder" ? state.folder : "My library"
  modal.show("Find papers", searchForm(), "discovery")
  connectSearch(dialog, {
    library:state.papers, remaining, destination, search:account.searchPapers,
    async save(papers) {
      importing = true
      try { await addPapers(papers) }
      catch (error) { report(error) }
      finally { importing = false }
    }
  })
}

async function attachPdf(paper, file) {
  if (!paper) throw Error("Paper not found.")
  if (paper.sample) throw Error("Attach PDFs to personal papers only.")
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
  if (!usage(state).remaining) return showPlans(capacityMessage(state, 1))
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
    if (error.code === "paper_limit") return showPlans(error.message)
    modal.show("Import stopped", button("add","Choose files","Upload"))
    report(error)
  } finally { importing = false }
}

async function chooseGuestPapers() {
  if (!signedIn) return showPlans()
  const {remaining} = usage(state)
  if (!remaining) return showPlans(capacityMessage(state, 1))
  const local = await guest.openLibrary(access.plans.guest.papers)
  guestChoices = copyCandidates(local.papers, state.papers)
  modal.show("Copy guest papers", copyForm(guestChoices, remaining, access.hosted))
}

async function copyGuestPapers(form) {
  if (!signedIn || importing) return
  const ids = new Set(new FormData(form).getAll("papers"))
  const papers = guestChoices.filter(p => ids.has(p.id))
  if (!papers.length) throw Error("Choose at least one paper.")
  if (papers.length > 30) throw Error("Copy up to 30 papers at a time.")
  const problem = capacityMessage(state, papers.length)
  if (problem) throw Error(problem)
  importing = true
  const submit = form.querySelector("button.primary")
  submit.disabled = true
  try {
    const files = []
    let bytes = 0
    for (const p of papers) {
      if (!p.pdf) continue
      const file = await guest.read("files", p.id)
      if (!file) throw Error("Missing PDF for " + p.title + ". No papers copied.")
      bytes += file.size
      if (bytes > 100 * 1024 * 1024) throw Error("Choose a smaller batch under 100 MB.")
      files.push([p.id, file])
    }
    const myFolders = [...new Set([...state.settings.myFolders, ...papers.map(p => p.folder).filter(Boolean)])]
    await update({papers, files, settings:{...state.settings, myFolders, sample:false}}, false)
    state.compareIds = []
    state.projectId = ""
    go()
    notify("Copied " + papers.length + (papers.length === 1 ? " paper" : " papers") + " to your account")
  } finally {
    importing = false
    submit.disabled = false
  }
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
  const formats = {
    csv:[toCsv, "text/csv"], ris:[toRis, "application/x-research-info-systems"],
    bib:[toBibtex, "application/x-bibtex"], json:[backup,"application/json"]
  }
  const [encode, mime] = formats[type]
  const data = encode(exporting)
  if (type === "json" && new Blob([data]).size > 30*1024*1024) throw Error("Export smaller groups. The backup limit is 30 MB.")
  download("Indexleaf." + type, data, mime)
  dialog.close()
}

function canCompare(count) {
  if (count <= state.plan.compare) return true
  showPlans(`Your ${state.plan.name} plan compares up to ${state.plan.compare} papers at once.`)
  return false
}

function chooseCompare(ids) {
  if (!canCompare(ids.length)) return
  state.projectId = ""
  state.compareIds = ids
  state.choosingCompare = ids.length < 2
  go("compare")
}

async function saveProject(name) {
  const projects = state.settings.projects || []
  if (!signedIn) return showPlans("Create a free account to save projects.")
  if (!name) throw Error("Give the project a name.")
  const id = state.projectId || crypto.randomUUID()
  const project = {id, name, paperIds:state.compareIds, phrase:state.phrase}
  await preference({projects:[project, ...projects.filter(p => p.id !== id)]}, false)
  state.projectId = id
  dialog.close()
  render()
  notify("Project saved")
}

async function openProject(id) {
  const project = state.settings.projects.find(p => p.id === id)
  if (!canCompare(project.paperIds.length)) return
  const ids = project.paperIds.filter(key => {
    const paper = getPaper(key)
    return paper && !paper.trashed
  })
  if (ids.length < 2) throw Error("Fewer than two papers remain. Check Trash for the missing papers.")
  const sample = !!getPaper(ids[0]).sample
  if (sample !== state.settings.sample) await preference({sample}, false)
  go("compare")
  Object.assign(state, {compareIds:ids, choosingCompare:false, projectId:id, phrase:project.phrase})
  renderContent()
  if (ids.length !== project.paperIds.length) notify("Some papers are missing or in Trash.")
}

async function downloadReport() {
  if (!hasReports(access)) return showPlans("Pro and Researcher plans include printable reports with your notes, sources and the first match for your search in each paper.")
  const report = await account.comparisonReport(state.compareIds, state.phrase)
  download("Indexleaf-comparison.html", report, "text/html")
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

function setupChanged() {
  const form = $("#rev-setup-form")
  if (!form) return false
  return [...form.elements].some(field => field.name && (field.tagName === "SELECT"
    ? !field.selectedOptions[0]?.defaultSelected : field.value !== field.defaultValue))
}

async function act(action, id) {
  if (importing) return
  if (state.section === "reviews" && ["nav", "all", "folder", "rev-back", "rev-tab", "rev-jump",
      "rev-demo-reset", "rev-delete-ask", "rev-retry-save", "rev-reload-one", "rev-copy-unsaved",
      "open-project", "examples", "personal", "add", "discover",
      "export", "rev-export-json", "copy-guest", "new-folder"].includes(action) && setupChanged()) {
    notify("Save or reset your review setup before continuing.")
    return
  }
  if (action === "load-demo-guest" || action.startsWith("rev-")) {
    return handleReviewAction(action, id, reviewCtx())
  }
  if (state.section === "reviews" && ["all", "nav", "folder", "reload-library"].includes(action)
      && !await canLeaveReview(state, notify)) return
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
    case "guide": return modal.guide(state)
    case "reload-library": return location.reload()
    case "dismiss-verify": {
      const key = verifyDismissKey(userId)
      const storage = verifyStorage()
      if (key && storage) {
        try { storage.setItem(key, "1") } catch {}
      }
      syncVerifyNotice()
      return
    }
    case "plans": return showPlans()
    case "copy-guest": return chooseGuestPapers()
    case "report": return downloadReport()
    case "projects":
      if (!signedIn) return showPlans("Save a comparison and its search phrase with a free account.")
      return modal.show("Saved projects", projectList(state))
    case "save-project":
      if (!signedIn) return showPlans(state.settings.sample
        ? "Register to save projects. You can reopen these examples from the Sample library."
        : "Register to save projects. After signing in, copy your guest papers and select them again.")
      return modal.show("Save project", projectForm(state))
    case "open-project": return openProject(id)
    case "remove-project": return ask("Remove project?", "Your papers and notes will stay in the library.", "confirm-project", id)
    case "confirm-project":
      if (state.projectId === id) state.projectId = ""
      await preference({projects:settings.projects.filter(project => project.id !== id)})
      return modal.show("Saved projects", projectList(state))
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
    case "discover": return findPapers()
    case "add": case "manual": case "paste":
      if (!usage(state).remaining) return showPlans(capacityMessage(state, 1))
      if (action === "manual") return modal.metadataDialog(state)
      if (action === "paste") return modal.pasteDialog()
      return modal.addDialog(state)
    case "open": return p && modal.detail(p)
    case "pdf": return p && openPdf(p)
    case "text": return p && modal.textDialog(p)
    case "edit": return p && modal.metadataDialog(state,p)
    case "notes": return p && modal.notesDialog(p, state.email)
    case "status": return p && modal.statusMenu(p)
    case "more": return p && showOptions(p)
    case "star": return p && update({papers:[{...p, star:!p.star}]})
    case "trash": case "restore":
      if (!p) return
      await update({papers:[{...p, trashed:action === "trash"}]}, false)
      state.compareIds = state.compareIds.filter(x => x !== id)
      state.selected = state.selected.filter(x => x !== id)
      dialog.close()
      render()
      return notify(action === "trash" ? "Moved to Trash. Restore it from the sidebar." : "Paper restored")
    case "erase": return ask("Delete permanently?", "This removes the paper, any attached PDF and your notes from this library.", "erase-confirm",id)
    case "erase-confirm": return update({remove:[id]})
    case "new-folder": return modal.folderDialog(state)
    case "edit-folder": return modal.folderDialog(state, state.folder)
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
      if (state.selected.length < 2) return notify("Select at least two papers.")
      return chooseCompare(state.selected)
    case "add-compare": return chooseCompare([id])
    case "choose": state.choosingCompare = true; return renderContent()
    case "make-table":
      if (state.compareIds.length < 2) return notify("Select at least two papers.")
      if (!canCompare(state.compareIds.length)) return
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
      if (state.section === "reviews") {
        if (!state.review) return notify("Open a review to export its backup.")
        return handleReviewAction("rev-export-json", "", reviewCtx())
      }
      if (state.section === "compare") return offerExport(comparisonSet(state))
      if (state.section === "insights" && state.scope) return offerExport(active(state).filter(x => x.folder === state.scope))
      return offerExport(results(state))
    }
    case "csv": case "json": case "ris": case "bib": return writeExport(action)
  }
}

async function submit(form) {
  if (form.id.startsWith("rev-")) {
    return handleReviewSubmit(form, reviewCtx())
  }
  const data = Object.fromEntries(new FormData(form))
  const p = getPaper(form.dataset.id)
  switch (form.id) {
    case "project-form": return saveProject(data.name.trim())
    case "copy-form": return copyGuestPapers(form)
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
      return notify(state.email ? "Notes saved to your account" : "Guest notes saved for this tab")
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
  if (state.section === "reviews" && (hasUnsavedReview(state) || setupChanged())) {
    input.value = ""
    return notify("Finish saving your review before searching the library.")
  }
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
  window.addEventListener("beforeunload", event => {
    const cell = document.activeElement
    const editing = state.email && (cell?.dataset.evRec || cell?.dataset.noteRec) && cell.value !== cell.defaultValue
    if (editing || hasUnsavedReview(state) || setupChanged()) {
      event.preventDefault()
      event.returnValue = true
    }
  })
  document.addEventListener("click", event => {
    const control = event.target.closest("[data-do]")
    if (control) act(control.dataset.do, control.dataset.id).catch(report)
    if (event.target === dialog && !importing) dialog.close()
  })
  document.addEventListener("reset", event => {
    if (event.target.id === "rev-setup-form") {
      $("#rev-pico").hidden = state.review.questionMode !== "structured"
    }
  })
  dialog.addEventListener("close", () => { guestChoices = [] })
  dialog.addEventListener("cancel", event => { if (importing) event.preventDefault() })
  document.addEventListener("submit",event => {
    if (event.target.id === "logout-form") {
      if (setupChanged()) {
        event.preventDefault()
        return notify("Save or reset your review setup before logging out.")
      }
      if (hasUnsavedReview(state)) {
        event.preventDefault()
        const form = event.target
        canLeaveReview(state, notify).then(ok => { if (ok) form.requestSubmit() }).catch(report)
      }
      return
    }
    event.preventDefault()
    submit(event.target).catch(report)
  })
  document.addEventListener("change", event => {
    const el = event.target
    if (el.id === "sort") { state.sort = el.value; renderContent() }
    if (el.id === "files") importFiles([...el.files])
    if (el.id === "attach") attachPdf(getPaper(el.dataset.id), el.files[0]).catch(report)
    if (el.id === "rev-import-file") handleReviewImportFile(el.files[0], reviewCtx()).catch(report)
    if (el.id === "rev-filter") { state.revFilter = el.value; state.revQueueIdx = 0; state.revExcludeOpen = ""; renderContent() }
    if (el.id === "rev-q-mode" && state.review) {
      // Keep the draft and all other form values intact until Save setup.
      $("#rev-pico").hidden = el.value !== "structured"
    }
    if (el.dataset.revCol && state.review) {
      const key = el.dataset.revCol
      const hidden = new Set(state.review.hiddenColumns || [])
      if (el.checked) hidden.delete(key)
      else hidden.add(key)
      persistReview(state, { ...state.review, hiddenColumns: [...hidden] },
        { renderContent, notify, showPlans, quiet: true }).catch(report)
      renderContent()
    }
    if (el.dataset.revStudy) {
      const sid = el.dataset.revStudy
      const picked = new Set(state.revStudyPick || [])
      if (el.checked) picked.add(sid)
      else picked.delete(sid)
      state.revStudyPick = [...picked]
      const btn = $('[data-do="rev-link-study"]')
      if (btn) btn.lastChild.textContent = `Link selected (${state.revStudyPick.length})`
    }
    if (el.dataset.noteRec) handleScreeningNoteChange(el, reviewCtx()).catch(report)
    if (el.dataset.evRec) handleEvidenceCellChange(el, reviewCtx()).catch(report)
    if (el.dataset.pick) {
      const id = el.dataset.pick
      if (el.checked && !canCompare(state.compareIds.length + 1)) {
        el.checked = false
        return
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
    if (handleScreeningShortcut(event, reviewCtx())) return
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
    if (state.section === "reviews" && (setupChanged() || hasUnsavedReview(state))) {
      return notify("Save review changes before dropping files into the library.")
    }
    if (!dialog.open || $("#drop")) importFiles([...event.dataTransfer.files])
  })
}

try {
  account.watchSession(checkUpdates)
  Object.assign(state, await openLibrary(state.plan.papers))
  listen()
  render()
  syncVerifyNotice()
} catch (error) {
  $("#content").innerHTML = state.email
    ? '<h1>Library unavailable</h1><p>Check your connection and reload the page.</p><button class="btn outline" form="logout-form">Log out</button>'
    : '<h1>Guest library unavailable</h1><p>Allow browser storage or <a href="/login/">log in</a> to open an account.</p>'
  console.error(error)
}
