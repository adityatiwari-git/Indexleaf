import { examples } from "./samples.js"
import { noteFields } from "./analysis.js"

export function sampleLibrary(sample = true) {
  const papers = examples()
  const sampleFolders = [...new Set(papers.map(paper => paper.folder))]
  const settings = {sample, view:"grid", myFolders:[], sampleFolders, ignored:[]}
  return {settings, papers}
}

// Guest PDFs stay in IndexedDB. New notes and collection edits last for this tab.
// Remember earlier annotations separately so an upgrade never clears old notes.
const draftKey = "indexleaf.guest.notes"
const fields = [...Object.keys(noteFields), "folder"]
const annotations = paper => Object.fromEntries(fields.map(key => [key, paper?.[key] || ""]))
const folders = settings => ({myFolders:settings.myFolders, sampleFolders:settings.sampleFolders})
let db, limit, originals, originalFolders

export async function openLibrary(maxPapers) {
  limit = maxPapers
  if (!db) db = await new Promise((resolve, reject) => {
    const request = indexedDB.open("indexleaf", 1)
    request.onupgradeneeded = () => {
      for (const name of ["papers", "files", "settings"]) request.result.createObjectStore(name)
    }
    request.onerror = () => reject(request.error)
    request.onsuccess = () => resolve(request.result)
  })
  let settings = await read("settings", "preferences")
  if (!settings) {
    const initial = sampleLibrary()
    await commit(initial)
    settings = initial.settings
  }
  const papers = await read("papers")
  originals = new Map(papers.map(p => [p.id, annotations(p)]))
  originalFolders = folders(settings)
  const drafts = readDrafts()
  for (const p of papers) {
    if (drafts.papers[p.id]) Object.assign(p, annotations(drafts.papers[p.id]))
  }
  return {settings:{...settings, ...drafts.folders}, papers}
}

function readDrafts() {
  return JSON.parse(sessionStorage.getItem(draftKey) || '{"papers":{}}')
}

export function read(table, key) {
  return new Promise((resolve, reject) => {
    const store = db.transaction(table).objectStore(table)
    const request = key === undefined ? store.getAll() : store.get(key)
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
  })
}

export async function save({papers = [], files = [], remove = [], settings}) {
  const before = sessionStorage.getItem(draftKey)
  const drafts = readDrafts()
  const records = papers.map(p => {
    drafts.papers[p.id] = annotations(p)
    return {...p, ...(originals.get(p.id) || annotations())}
  })
  for (const id of remove) delete drafts.papers[id]
  if (settings) drafts.folders = folders(settings)
  sessionStorage.setItem(draftKey, JSON.stringify(drafts))
  try {
    await commit({papers:records, files, remove, settings:settings && {...settings, ...originalFolders}})
  } catch (error) {
    if (before === null) sessionStorage.removeItem(draftKey)
    else sessionStorage.setItem(draftKey, before)
    throw error
  }
}

// Check the current keys in the write transaction so two tabs cannot both take the last slot.
function commit({papers = [], files = [], remove = [], settings}) {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(["papers","files","settings"], "readwrite")
    const records = tx.objectStore("papers")
    tx.oncomplete = resolve
    tx.onabort = () => reject(tx.error || Error("Could not save changes."))
    const check = records.getAllKeys()
    check.onsuccess = () => {
      const existing = new Set(check.result.filter(key => !key.startsWith("example-")))
      for (const id of remove) existing.delete(id)
      const additions = papers.filter(p => !p.sample && !existing.has(p.id)).length
      if (additions && existing.size + additions > limit) {
        reject(Error("Your guest library is full. Reload to see the latest papers."))
        return tx.abort()
      }
      for (const paper of papers) records.put(paper, paper.id)
      for (const [id, file] of files) tx.objectStore("files").put(file, id)
      for (const id of remove) {
        records.delete(id)
        tx.objectStore("files").delete(id)
      }
      if (settings) tx.objectStore("settings").put(settings, "preferences")
    }
  })
}
