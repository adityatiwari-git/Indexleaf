import { doiKey } from "./analysis.js"

// Everything imported from files or typed into a form passes through esc().
export function esc(value) {
  return String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#39;")
}

export const icon = (name, size = 18) =>
  `<svg class="icon" width="${size}" height="${size}" aria-hidden="true"><use href="#${name}"/></svg>`

export function tool(action, symbol, label, id = "", extra = "") {
  return `<button class="tool ${extra}" type="button" data-do="${action}" data-id="${esc(id)}"
    title="${esc(label)}" aria-label="${esc(label)}">${icon(symbol)}</button>`
}

export function button(action, text, symbol, extra = "outline", id = "") {
  return `<button type="button" class="btn ${extra}" data-do="${action}" data-id="${esc(id)}">
    ${symbol ? icon(symbol) : ""}${esc(text)}</button>`
}

export function options(items, current) {
  return items.map(item => `<option ${item === current ? "selected" : ""} value="${esc(item)}">${esc(item)}</option>`).join("")
}

export function cover(p) {
  if (!Number.isInteger(p.cover)) return `<div class="cover plain" aria-hidden="true">${icon(p.pdf ? "FileText" : "BookOpen", 46)}</div>`
  return `<div aria-hidden="true" class="cover"><i style="--x:${p.cover % 3};--y:${Math.floor(p.cover / 3)}"></i></div>`
}

export function headline(title, count = "", actions = "") {
  return `<div class="heading"><div class="row"><h1>${esc(title)}</h1>${count !== "" ? `<span class="count">${count}</span>` : ""}</div>${actions}</div>`
}

export function blank(title, line, action = "", symbol = "BookOpen") {
  return `<div class="blank">${icon(symbol, 36)}<h2>${esc(title)}</h2><p>${esc(line)}</p>${action}</div>`
}

export function cite(p) {
  return [p.authors, p.year, p.journal].filter(Boolean).join(" · ") || "Details not entered"
}

// Never use a link supplied by a paper. Build it from the identifier.
export function citationLinks(p) {
  const link = (url, label) => `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)} ${icon("ExternalLink",14)}</a>`
  const doi = doiKey(p.doi)
  const links = []
  if (/^10\.\d{4,9}\/\S+$/.test(doi)) {
    links.push(link("https://doi.org/" + doi.split("/").map(encodeURIComponent).join("/"), doi))
  }
  if (/^[0-9]+$/.test(p.pmid)) links.push(link(`https://pubmed.ncbi.nlm.nih.gov/${p.pmid}/`, "PubMed"))
  if (/^W[0-9]{1,20}$/.test(p.openalex)) links.push(link("https://openalex.org/" + p.openalex, "OpenAlex"))
  return links.join(" ")
}

export function download(filename, contents, type) {
  const link = document.createElement("a")
  link.href = URL.createObjectURL(new Blob([contents], { type }))
  link.download = filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 30000)
}
