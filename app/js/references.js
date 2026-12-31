import { doiKey, noteFields, statuses } from "./analysis.js"

const tidy = value => String(value ?? "").replace(/\s+/g, " ").trim()

// Convert different database field names to the same small paper object.
export function citation(source) {
  const pick = (...names) => names.map(name => tidy(source[name])).find(Boolean) || ""
  const title = pick("title", "articletitle", "ti", "t1", "documenttitle")
  if (!title) return null
  const year = pick("year", "py", "publicationyear", "dp", "date", "y1")
  const tagged = [source.aid, source.lid].map(tidy).join(" ")
  const doi = pick("doi", "do") || tagged.match(/10\.\d{4,9}\/\S+/)?.[0]
  return {
    title, authors: pick("authors", "author", "fau", "au", "a1"),
    year: year.match(/\b(?:1[5-9]|20|21)\d{2}\b/)?.[0] || "",
    journal: pick("journal", "sourcetitle", "journalbook", "publication", "jt", "jo", "jf", "ta", "t2", "booktitle"),
    doi: doiKey(doi), pmid: pick("pmid", "pubmedid"),
    openalex: pick("openalex", "openalexid").toUpperCase().match(/^W[0-9]{1,20}$/)?.[0] || "",
    abstract: pick("abstract", "ab", "n2")
  }
}

// CSV fields may contain line breaks, delimiters and doubled quotes.
function table(text) {
  const first = text.split("\n", 1)[0]
  const delimiter = first.includes("\t") ? "\t" : first.includes(",") ? "," : ";"
  const rows = []
  let quoted = false, value = "", row = []
  for (let i = 0; i <= text.length; i++) {
    const ch = text[i] ?? "\n"
    if (ch === '"') {
      if (quoted && text[i + 1] === '"') { value += '"'; i++ }
      else quoted = !quoted
    } else if (!quoted && (ch === delimiter || ch === "\n")) {
      row.push(value)
      value = ""
      if (ch === "\n") {
        if (row.some(cell => cell.trim())) rows.push(row)
        row = []
      }
    } else value += ch
  }
  if (quoted) throw Error("An opening quote has no closing quote.")
  const header = (rows.shift() || []).map(k => k.toLowerCase().replace(/\W/g, ""))
  return rows.map(values => Object.fromEntries(header.map((key, i) => [key, values[i]])))
}

function taggedRecords(text) {
  const results = []
  // PMID can also occur inside a RIS record. Only the record header starts a new paper.
  const header = /^TY\s*-/m.test(text) ? "ty" : "pmid"
  let row = {}, last = ""
  for (const line of text.split("\n")) {
    const tag = line.match(/^([A-Z0-9]{2,4})\s*-\s?(.*)$/)
    if (!tag) {
      if (last && /^\s/.test(line)) row[last] += " " + line.trim()
      continue
    }
    const key = tag[1].toLowerCase()
    if (key === header && Object.keys(row).length) {
      results.push(row)
      row = {}
    }
    if (key === "er") { last = ""; continue }
    row[key] = row[key] ? row[key] + "; " + tag[2] : tag[2]
    last = key
  }
  if (Object.keys(row).length) results.push(row)
  return results
}

// Common BibTeX records. Respect nested braces in protected titles.
function bibtex(text) {
  const rows = []
  for (const entry of text.split(/^\s*@\w+\s*[{(]/m).slice(1)) {
    const fields = /(\w+)\s*=\s*/g
    const row = {}
    let match
    while ((match = fields.exec(entry))) {
      let i = fields.lastIndex
      const open = entry[i]
      const start = i + Number(open === "{" || open === '"')
      i = start
      let depth = 1
      for (; i < entry.length; i++) {
        if (entry[i] === "\\") { i++; continue }
        if (open === "{") {
          if (entry[i] === "{") depth++
          if (entry[i] === "}" && --depth === 0) break
        } else if (open === '"' ? entry[i] === '"' : /[,})]/.test(entry[i])) break
      }
      row[match[1].toLowerCase()] = entry.slice(start, i)
        .replace(/\\textbackslash\{\}|\\textasciitilde\{\}|\\textasciicircum\{\}|\\[{}%$&#_]|[{}]/g,
          token => ({"\\textbackslash{}":"\\", "\\textasciitilde{}":"~", "\\textasciicircum{}":"^"})[token]
            ?? (token.startsWith("\\") ? token.slice(1) : ""))
      fields.lastIndex = i + 1
    }
    if (row.author) row.author = row.author.split(/\s+and\s+/i).join("; ")
    rows.push(row)
  }
  return rows
}

export function parseReferences(raw) {
  const text = raw.replace(/\r\n?/g, "\n").trim()
  let rows
  if (/^(TY|PMID)\s*-/m.test(text)) rows = taggedRecords(text)
  else if (/^\s*@\w+\s*[{(]/m.test(text)) rows = bibtex(text)
  else rows = table(text)
  const papers = rows.map(citation).filter(Boolean)
  if (!papers.length) throw Error("No titles found. Check the file or add a Title column.")
  return { papers, skipped: rows.length - papers.length }
}

export function toCsv(papers) {
  const fields = ["title", "authors", "year", "journal", "doi", "pmid", "openalex", "source", "folder",
    "status", "star", "abstract", ...Object.keys(noteFields)]
  function cell(value) {
    let s = String(value ?? "")
    if (/^\s*[=+@-]/.test(s)) s = "'" + s
    return '"' + s.replaceAll('"', '""') + '"'
  }
  return "\uFEFF" + [fields, ...papers.map(p => fields.map(key => p[key]))]
    .map(row => row.map(cell).join(",")).join("\r\n")
}

export function toRis(papers) {
  return papers.map(p => {
    const lines = ["TY  - JOUR", "TI  - " + tidy(p.title)]
    for (const name of (p.authors || "").split(";").filter(tidy)) lines.push("AU  - " + tidy(name))
    for (const [tag, field] of Object.entries({ PY:"year", JO:"journal", DO:"doi", PMID:"pmid", AB:"abstract" })) {
      if (p[field]) lines.push(tag + "  - " + tidy(p[field]))
    }
    return lines.join("\r\n") + "\r\nER  -\r\n"
  }).join("\r\n")
}

// Derive citation keys from metadata and number repeated keys within each export.
// Use only bibliographic fields, never notes, storage keys or local filenames.
export function toBibtex(papers) {
  const used = new Map()
  const special = { "\\": "\\textbackslash{}", "~": "\\textasciitilde{}", "^": "\\textasciicircum{}" }
  const escape = value => tidy(value).replace(/[\\{}%$&#_~^]/g, c => special[c] || "\\" + c)
  return papers.map(p => {
    const author = String(p.authors || "").split(/[;,]/)[0].trim().split(/\s+/).at(-1)
    const slug = [author, p.year, p.title].join("").normalize("NFKD").replace(/[^a-zA-Z0-9]/g, "").slice(0, 40)
    const base = slug || "Indexleaf"
    const count = (used.get(base) || 0) + 1
    used.set(base, count)
    const key = count === 1 ? base : `${base}-${count}`
    const fields = {
      title: p.title, author: (p.authors || "").split(";").map(tidy).filter(Boolean).join(" and "),
      journal: p.journal, year: p.year, doi: p.doi, pmid: p.pmid, openalex: p.openalex, abstract: p.abstract
    }
    const lines = Object.entries(fields).filter(([, value]) => tidy(value))
      .map(([name, value]) => `  ${name} = {${escape(value)}}`)
    return `@${p.journal ? "article" : "misc"}{${key},\n${lines.join(",\n")}\n}`
  }).join("\n\n") + "\n"
}

// Recreate only recognized fields. Imported IDs and file references are never reused.
export function restoreBackup(text) {
  const data = JSON.parse(text)
  if (!["Indexleaf-1", "Indexleaf-Account-Export-1"].includes(data.format) || !Array.isArray(data.papers)) throw Error("Choose an Indexleaf backup.")
  const papers = data.papers.map(input => {
    const p = citation(input)
    if (!p) throw Error("A record in this backup has no title.")
    p.status = statuses.includes(input.status) ? input.status : "Unread"
    p.star = input.star === true
    p.folder = tidy(input.folder).slice(0, 64)
    p.source = tidy(input.source) || "Backup"
    for (const field in noteFields) p[field] = String(input[field] ?? "")
    if (Array.isArray(input.pages)) p.pages = input.pages.map(String)
    if (Number.isInteger(input.cover) && input.cover >= 0 && input.cover < 12) p.cover = input.cover
    return p
  })
  return { papers, skipped: 0 }
}
