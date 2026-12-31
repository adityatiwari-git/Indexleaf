import { sampleLibrary } from "./storage.js"

// A guest uses the original IndexedDB library. Signed-in tabs use Django only.
const id = document.body.dataset.userId
export const email = document.body.dataset.email
let revision = 0

// Check only the revision on focus and while the tab is visible.
// Never replace an open form or a comparison with data from another tab.
export function watchSession(onChange) {
  if ("BroadcastChannel" in window) {
    const updates = new BroadcastChannel("indexleaf-session")
    updates.onmessage = event => {
      if (event.data !== id) location.reload()
    }
    updates.postMessage(id)
  }
  window.addEventListener("pageshow", event => {
    if (event.persisted) location.reload()
  })
  let busy = false
  async function check() {
    if (busy || document.hidden) return
    busy = true
    try {
      const response = await fetch("/api/session/", {cache:"no-store"})
      if (!response.ok) return
      const info = await response.json()
      if (String(info.id ?? "") !== id) return location.reload()
      if (id) onChange(info.revision > revision, info.plan, info.emailVerified)
    } catch {
      // A failed check leaves the current view untouched.
    } finally {
      busy = false
    }
  }
  window.addEventListener("focus", check)
  document.addEventListener("visibilitychange", check)
  if (id) window.setInterval(check, 45000)
}

async function request(path, options = {}) {
  const headers = {...options.headers, "X-Indexleaf-User":id}
  const response = await fetch(path, {...options, headers, mode:"same-origin", cache:"no-store"})
  if (response.status === 403 && path !== "/api/reports/comparison/" && !path.endsWith("/report/")) {
    location.replace("/")
    throw Error("Sign in again to continue.")
  }
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    const message = error?.detail || (Array.isArray(error) && error[0])
    const problem = Error(message || "Could not save or open this item. Check your connection and try again.")
    problem.status = response.status
    problem.code = error?.code
    throw problem
  }
  return response
}

export async function openLibrary() {
  const data = await (await request("/api/library/")).json()
  revision = data.revision
  if (revision === 0) {
    const initial = sampleLibrary(false)
    try {
      await save(initial)
      return initial
    } catch (error) {
      // A second tab can finish setting up the same library first.
      if (error.status === 409) return openLibrary()
      throw error
    }
  }
  // Empty-account ZIPs and older imports may predate one or more preferences.
  return {papers:data.papers, settings:{...sampleLibrary(false).settings, ...data.settings}}
}

export async function read(table, key) {
  if (table !== "files") throw Error("Expected a PDF.")
  return (await request("/api/documents/" + encodeURIComponent(key) + "/")).blob()
}

async function post(path, body, signal, method = "POST") {
  const token = document.querySelector("#logout-form input").value
  const headers = {"X-CSRFToken":token}
  if (typeof body === "string") headers["Content-Type"] = "application/json"
  return request(path, {method, body, signal, headers})
}

export async function searchPapersMeta(source, query, signal) {
  const body = new URLSearchParams({source, query})
  const response = await post("/api/search/", body, signal)
  const data = await response.json()
  return {
    papers: data.papers || [],
    total: Number.isInteger(data.total) ? data.total : null,
    partial: data.partial !== undefined ? !!data.partial : null
  }
}

export async function searchPapers(source, query, signal) {
  return (await searchPapersMeta(source, query, signal)).papers
}

export async function comparisonReport(ids, phrase) {
  const body = new FormData()
  for (const id of ids) body.append("paper", id)
  body.append("phrase", phrase)
  return (await post("/api/reports/comparison/", body)).blob()
}

export async function listReviews() {
  return (await (await request("/api/reviews/")).json()).reviews
}

export async function getReview(key) {
  const data = await (await request("/api/reviews/" + encodeURIComponent(key) + "/")).json()
  // Legacy ZIPs can omit optional arrays needed by the workspace.
  data.review = {searches:[], records:[], occurrences:[], studies:[], evidence:{}, decisionHistory:[],
    customFields:[], ...data.review}
  return data
}

export async function createReviewRemote(review) {
  const response = await post("/api/reviews/", JSON.stringify({review}))
  return response.json()
}

export async function saveReviewRemote(key, review, rev) {
  const response = await post("/api/reviews/" + encodeURIComponent(key) + "/", JSON.stringify({review, revision:rev}), undefined, "PUT")
  return response.json()
}

export async function deleteReviewRemote(key, revision) {
  const response = await post("/api/reviews/" + encodeURIComponent(key) + "/", JSON.stringify({revision}), undefined, "DELETE")
  return response.json()
}

export async function restoreReviewRemote(backupPayload) {
  const response = await post("/api/reviews/restore/", JSON.stringify(backupPayload))
  return response.json()
}

export async function reviewReport(key, revision) {
  const response = await post("/api/reviews/" + encodeURIComponent(key) + "/report/", JSON.stringify({revision}))
  return response.blob()
}

export async function save({files = [], ...changes}) {
  const body = new FormData()
  body.append("changes", JSON.stringify({...changes, revision}))
  for (const [key, file] of files) body.append(key, file)
  const response = await post("/api/library/", body)
  revision = (await response.json()).revision
}
