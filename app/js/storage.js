import { examples } from "./samples.js"

// Files are stored separately so that editing a note never rewrites the PDF.
let db
export async function openLibrary() {
  db = await new Promise((resolve, reject) => {
    const request = indexedDB.open("indexleaf", 1)
    request.onupgradeneeded = () => {
      for (const name of ["papers", "files", "settings"]) request.result.createObjectStore(name)
    }
    request.onerror = () => reject(request.error)
    request.onsuccess = () => resolve(request.result)
  })
  const settings = await read("settings", "preferences")
  if (!settings) {
    const data = examples()
    const initial = {
      sample: true, view: "grid", myFolders: [],
      sampleFolders: [...new Set(data.map(paper => paper.folder))], ignored: []
    }
    await save({ papers: data, settings: initial })
    return { settings: initial, papers: data }
  }
  return { settings, papers: await read("papers") }
}

export function read(table, key) {
  return new Promise((resolve, reject) => {
    const store = db.transaction(table).objectStore(table)
    const request = key === undefined ? store.getAll() : store.get(key)
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
  })
}

// Commit the metadata and any new files together, or save neither.
export function save({ papers = [], files = [], remove = [], settings } = {}) {
  const stores = []
  if (papers.length || remove.length) stores.push("papers")
  if (files.length || remove.length) stores.push("files")
  if (settings) stores.push("settings")
  if (!stores.length) return Promise.resolve()
  return new Promise((resolve, reject) => {
    const tx = db.transaction(stores, "readwrite")
    tx.oncomplete = resolve
    tx.onabort = () => reject(tx.error || new Error("Could not save changes"))
    for (const paper of papers) tx.objectStore("papers").put(paper, paper.id)
    for (const [id, file] of files) tx.objectStore("files").put(file, id)
    for (const id of remove) {
      tx.objectStore("papers").delete(id)
      tx.objectStore("files").delete(id)
    }
    if (settings) tx.objectStore("settings").put(settings, "preferences")
  })
}
