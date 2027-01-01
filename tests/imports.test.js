import test from "node:test"
import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { parseReferences, toCsv, toRis, toBibtex, restoreBackup } from "../app/js/references.js"
import { duplicates } from "../app/js/analysis.js"
import { readBatch } from "../app/js/imports.js"

const practice = readFileSync(new URL("../examples/references.csv",import.meta.url),"utf8")
const {papers} = parseReferences(practice)
const entry = {...papers[0],authors:"Someone; Another",doi:"10.1234/test",pmid:"3456"}

test("practice file has exactly one candidate", () => {
  const rows = papers.map((p,i)=>({...p,id:String(i)}))
  assert.equal(rows.length,3)
  assert.equal(duplicates(rows).pairs.length,1)
})

test("CSV handles an embedded comma, escaped quotes, line breaks and one missing title", () => {
  const result = parseReferences('Title,Abstract\r\n"Path, east","A ""small""\ngarden"\r\n,missing')
  assert.equal(result.papers[0].title,"Path, east")
  assert.equal(result.papers[0].abstract,'A "small" garden')
  assert.equal(result.skipped,1)
})

test("reads tab-separated and semicolon-separated citations", () => {
  assert.equal(parseReferences("Title\tYear\nTest\t2008").papers[0].year,"2008")
  assert.equal(parseReferences("Title;Source title\nTest;Journal").papers[0].journal,"Journal")
})

test("PubMed text can wrap between lines and include several authors", () => {
  const data = parseReferences("PMID- 111\nTI  - A long\n      title\nFAU - A\nFAU - B\nAID - 10.1111/spot [doi]\nPMID- 222\nTI  - More")
  assert.equal(data.papers.length,2)
  assert.equal(data.papers[0].title,"A long title")
  assert.equal(data.papers[0].authors,"A; B")
  assert.equal(data.papers[0].doi,"10.1111/spot")
})

test("nested braces and quoted fields in basic BibTeX", () => {
  const p = parseReferences('@article{a,\n title={A {DNA} record},author="A and B",year=2025}').papers[0]
  assert.equal(p.title,"A DNA record")
  assert.equal(p.authors,"A; B")
  assert.equal(p.year,"2025")
})

test("RIS export and import retain PMID, abstract and authors", () => {
  const result = parseReferences(toRis([entry,papers[1]]))
  assert.equal(result.skipped,0)
  assert.deepEqual(result.papers,[entry,papers[1]])
})

test("spreadsheet formula prefixes get quoted, citation fields survive CSV export", () => {
  const csv = toCsv([{...entry, notes:"=1+1"}])
  assert.ok(csv.includes("'=1+1"))
  assert.deepEqual(parseReferences(csv).papers,[entry])
})

test("rejects text without a title field and malformed CSV", () => {
  assert.throws(()=>parseReferences('Year\n2021'),/titles/)
  assert.throws(()=>parseReferences('Title\n"missing'),/quote/)
})

test("a backup restores notes and page text without trusting attachment flags or IDs", () => {
  const paper = {...entry, pages:["Page"], notes:"a\nb", status:"Read", id:"x", pdf:true, star:true}
  const p = restoreBackup(JSON.stringify({format:"Indexleaf-1",papers:[paper]})).papers[0]
  assert.equal(p.id,undefined)
  assert.equal(p.pdf,undefined)
  assert.equal(p.status,"Read")
  assert.equal(p.notes,paper.notes)
  assert.deepEqual(p.pages,paper.pages)
  assert.equal(p.star,true)
  assert.throws(()=>restoreBackup("{}"),/backup/)
})

test("a bad file does not stop the next import", async () => {
  const batch = await readBatch([new File(["bad"],"empty.txt"),new File([practice],"demo.csv")],()=>{})
  assert.equal(batch.messages.length,1)
  assert.equal(batch.papers.length,3)
  assert.equal(new Set(batch.papers.map(p=>p.id)).size,3)
  assert.equal(batch.attachments.length,0)
})

test("oversized files and batches are reported before reading", async () => {
  const batch = await readBatch([{name:"huge", size:32*1024*1024}],()=>{})
  assert.match(batch.messages[0], /30 MB/)
  await assert.rejects(readBatch(Array(31),()=>{}),/30 files/)
})

test("BibTeX export escapes reserved characters, separates authors and excludes private notes", () => {
  const p = {...entry, title:"DNA & RNA_1: 50% {observed} #1", authors:"Singh, A.; Chen, B.",
    abstract:"A $5 result with ~ and ^ and a \\ slash", notes:"private draft"}
  const bib = toBibtex([p, p])
  assert.doesNotMatch(bib, /private draft/)
  assert.match(bib, /Singh, A\. and Chen, B\./)
  assert.equal(new Set([...bib.matchAll(/^@\w+\{([^,]+)/gm)].map(m => m[1])).size, 2)
  const {notes, ...expected} = p
  assert.deepEqual(parseReferences(bib).papers, [expected, expected])
})

test("older browsers can import references with a server-compatible id", async () => {
  const {newId} = await import("../app/js/ids.js")
  const legacy = { getRandomValues: bytes => crypto.getRandomValues(bytes) }
  const ids = new Set(Array.from({length:100}, () => newId(legacy)))
  assert.equal(ids.size, 100)
  for (const id of ids) assert.match(id, /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/)
})

test("mobile PDF selection recognises MIME-only documents and reports empty files", async () => {
  const { isPdf } = await import("../app/js/pdf.js")
  const empty = new File([], "Paper", { type: "application/pdf" })
  assert.ok(isPdf(empty))
  assert.ok(isPdf({name:"report.PDF"}))
  assert.ok(!isPdf({name:"references.csv",type:"text/csv"}))
  const batch = await readBatch([empty],()=>{})
  assert.match(batch.messages[0], /PDF is empty/)
  assert.equal(batch.attachments.length, 0)
})
