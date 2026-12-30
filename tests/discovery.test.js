import test from "node:test"
import assert from "node:assert/strict"
import { duplicates, filterPapers } from "../app/js/analysis.js"
import { reviewResults, resultHtml, searchForm } from "../app/js/discovery.js"
import { sidebar } from "../app/js/library.js"
import { parseReferences, restoreBackup, toCsv } from "../app/js/references.js"
import { sampleLibrary } from "../app/js/storage.js"
import { citationLinks } from "../app/js/ui.js"

const paper = {title:"Two library surveys", doi:"10.1234/ABC", pmid:"82", openalex:"W1000", year:"2021"}

test("online search is labelled for guests and available to signed-in readers", () => {
  const state = sampleLibrary()
  assert.match(sidebar(state), /data-do="discover"[^]*?Find papers[^]*?#Lock/)
  assert.doesNotMatch(sidebar({...state,email:"reader@example.test"}), /#Lock/)
  for (const name of ["PubMed", "Crossref", "OpenAlex"]) assert.ok(searchForm().includes(name))
})

test("a saved paper is recognised by any of its identifiers, even in Trash", () => {
  for (const match of [{doi:"https://doi.org/10.1234/abc"}, {pmid:"82"}, {openalex:"W1000"}]) {
    const [row] = reviewResults([paper], [match])
    assert.equal(row.match, "In library")
    assert.match(resultHtml(row,0), /type="checkbox"[^>]*disabled/)
    assert.equal(reviewResults([paper], [{...match,trashed:true}])[0].match, "In Trash")
    assert.equal(reviewResults([paper], [{...match,sample:true}])[0].match, undefined)
  }
})

test("one batch collapses repeated identifiers and lets readers review similar titles", () => {
  const other = {title:"Two library surveys.", doi:"10.1234/other"}
  const rows = reviewResults([paper, {...paper, source:"OpenAlex"}, other], [])
  assert.equal(rows.length, 2)
  assert.equal(rows[1].similar, true)
  assert.match(resultHtml(rows[1],1), /Similar title/)
  assert.doesNotMatch(resultHtml(rows[1],1), /disabled/)
})

test("database fields are escaped, and links use validated identifiers on known domains", () => {
  const unsafe = {title:"<img>", authors:"<i>me", abstract:"</p><script>", journal:"A & B",
    pmid:'x">', openalex:"W12/other", doi:"javascript:alert(1)"}
  const html = resultHtml({paper:unsafe}, 0)
  assert.doesNotMatch(html, /<img>|<script>|<i>|javascript:|href=/)
  assert.match(html, /&lt;img&gt;/)
  assert.match(html, /A &amp; B/)
  const links = citationLinks({...paper,doi:"10.1234/Book#A?test"})
  assert.match(links, /https:\/\/doi.org\/10.1234\/book%23a%3Ftest/)
  assert.match(links, /https:\/\/pubmed.ncbi.nlm.nih.gov\/82\//)
  assert.match(links, /https:\/\/openalex.org\/W1000/)
  assert.match(resultHtml({paper},0), /No abstract supplied/)
})

test("OpenAlex IDs survive CSV and backup import, library search and the duplicates tool", () => {
  const restored = restoreBackup(JSON.stringify({format:"Indexleaf-1", papers:[paper]})).papers[0]
  assert.equal(restored.openalex, "W1000")
  const csv = parseReferences(toCsv([paper])).papers
  assert.equal(csv[0].openalex, "W1000")
  assert.equal(filterPapers(csv, "w1000", "", "Title").length, 1)
  const pair = duplicates([{...paper,id:"left"},{id:"right", title:"Other",openalex:"W1000"}])
  assert.deepEqual(pair.pairs[0].reasons,["OpenAlex"])
})

test("a search uses a cancellable same-origin POST without account data in the body", async t => {
  const before = globalThis.fetch
  const controller = new AbortController()
  globalThis.document = {
    body:{dataset:{userId:"7",email:"private@example.test"}},
    querySelector:() => ({value:"test-csrf"})
  }
  t.after(() => {
    globalThis.fetch = before
    delete globalThis.document
  })
  let called = false
  globalThis.fetch = async (path, options) => {
    called = true
    assert.equal(path, "/api/search/")
    assert.equal(options.method, "POST")
    assert.equal(options.mode, "same-origin")
    assert.equal(options.cache, "no-store")
    assert.equal(options.headers["X-CSRFToken"], "test-csrf")
    assert.equal(options.headers["X-Indexleaf-User"], "7")
    assert.deepEqual([...options.body], [["source","pubmed"], ["query","Reading & writing"]])
    assert.equal(options.signal, controller.signal)
    return Response.json({papers:[paper]})
  }
  const account = await import("../app/js/account.js")
  assert.deepEqual(await account.searchPapers("pubmed","Reading & writing",controller.signal),[paper])
  assert.equal(called, true)
})
