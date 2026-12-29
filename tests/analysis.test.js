import test from "node:test"
import assert from "node:assert/strict"
import { doiKey, normalize, duplicates, frequencies, filterPapers, findInText } from "../app/js/analysis.js"
import { results } from "../app/js/library.js"
import { examples } from "../app/js/samples.js"
import { comparePage, insightsPage } from "../app/js/tools.js"

const first = { id:"A", title:"Light in a campus garden", year:"2023", authors:"López", status:"Read" }
const other = { id:"B", title:"A second garden", year:"2024", status:"Reading" }
const state = { section:"all", settings:{sample:false}, papers:[first,other], compareIds:["A","B"] }

test("normalize keeps non-English letters and digits", () => {
  assert.equal(normalize("LópEZ — 葉 2."), "lopez 葉 2")
})

test("DOI resolver, mixed case and final period", () => {
  assert.equal(doiKey(" https://dx.doi.org/10.1234/ExAmPle. "), "10.1234/example")
})

test("one pair can share three identifiers", () => {
  const a = { ...first, doi:"doi:10.1200/Sample", pmid:"001" }
  const b = { ...a, id:"B", title:"Light in a CAMPUS garden!", doi:"https://doi.org/10.1200/sample" }
  const { pairs } = duplicates([a,b])
  assert.equal(pairs.length, 1)
  assert.deepEqual(pairs[0].reasons, ["DOI","PMID","Title"])
  assert.equal(duplicates([b,a], [pairs[0].id]).pairs.length, 0)
})

test("no match based on blank identifiers or a very short title", () => {
  assert.equal(duplicates([{id:"A",title:"News"}, {id:"B",title:"News"}]).pairs.length, 0)
})

test("a pair is never inferred by transitivity", () => {
  const a = { ...first, pmid:"5" }
  const b = { ...other, pmid:"5" }
  const c = { ...other, id:"C" }
  assert.deepEqual(duplicates([a,b,c]).pairs.map(p=>p.id),["A|B","B|C"])
})

test("a very large duplicate group has an explicit ceiling", () => {
  const rows = Array.from({length:35}, (_,i) => ({...first,id:String(i)}))
  const {pairs,capped} = duplicates(rows)
  assert.equal(capped, true)
  assert.equal(pairs.length,300)
})

test("matches search terms across authors, notes and titles", () => {
  const a = {...first, notes:"check appendix"}
  assert.deepEqual(filterPapers([a,other],"garden lopez CHECK","Read","Title"),[a])
  assert.deepEqual(filterPapers([a,other],"","Reading","Title"),[other])
})

test("each title contributes at most one count per term", () => {
  const terms = frequencies([first, {title:"Garden garden"}],"terms")
  assert.deepEqual(terms[0],["garden",2])
})

test("page order, count, case and original wording survive search", () => {
  const p = { pages:["Only rain","Deep CANOPY. Canopy!"] }
  const result = findInText(p,"  canopy ")
  assert.equal(result.count,2)
  assert.equal(result.snippets[0].source,"Page 2")
  assert.equal(result.snippets[0].pageIndex,1)
  assert.equal(result.snippets[0].match,"CANOPY")
})

test("title and abstract are separate when no PDF is present", () => {
  const p = {title:"Sun light",abstract:"Shade after noon"}
  assert.equal(findInText(p,"light shade").count,0)
  assert.equal(findInText(p,"shade").snippets[0].source,"Abstract")
  assert.equal(findInText(p," ").count,0)
})

test("literal search counts all occurrences but keeps only four excerpts", () => {
  const result = findInText({pages:["C++ ".repeat(7)]},"c++")
  assert.equal(result.count,7)
  assert.equal(result.snippets.length,4)
})

test("sample records, personal records and trash stay separate", () => {
  const data = {...state, papers:[first, {...other,trashed:true}, ...examples()]}
  assert.deepEqual(results(data),[first])
  assert.equal(results({...data,settings:{sample:true}}).length,12)
  assert.equal(results({...data,section:"trash"})[0].id,"B")
})

test("only the requested folder contributes to counts", () => {
  const html = insightsPage({...state, papers:[{...first,folder:"Lab"}, other],scope:"Lab",phrase:"garden"})
  assert.match(html,/1 of 1 papers/)
})

test("the table treats imported markup as text and links to the matched page", () => {
  const a = {...first, pages:["","<img> tree"], notes:"<script>test</script>"}
  const html = comparePage({...state, papers:[a,other], phrase:"tree"})
  assert.match(html,/&lt;script&gt;/)
  assert.match(html,/&lt;img&gt;/)
  assert.doesNotMatch(html,/<script>/)
  assert.match(html,/data-do="page-1"/)
})

test("publication year sort places missing and empty years last", () => {
  const rows = [
    { id:"1", title:"A", year:"", added:1 },
    { id:"2", title:"B", year:"2025", added:2 },
    { id:"3", title:"C", added:3 },
    { id:"4", title:"D", year:"2010", added:4 }
  ]
  assert.deepEqual(filterPapers(rows, "", "", "Publication year").map(p => p.id), ["2", "4", "1", "3"])
})

test("duplicates trims whitespace around PubMed IDs", () => {
  const { pairs } = duplicates([
    { id:"A", title:"Short A", pmid:" 12345 " },
    { id:"B", title:"Short B", pmid:"12345" }
  ])
  assert.equal(pairs.length, 1)
  assert.deepEqual(pairs[0].reasons, ["PMID"])
})

test("search cache reflects updated paper objects", () => {
  const original = { ...first, notes:"old note" }
  assert.equal(filterPapers([original], "old note", "", "Title").length, 1)
  const updated = { ...original, notes:"revised note" }
  assert.equal(filterPapers([updated], "old note", "", "Title").length, 0)
  assert.equal(filterPapers([updated], "revised note", "", "Title").length, 1)
})

test("compare picker uses singular label for one selected paper", () => {
  const html = comparePage({ ...state, compareIds:["A"], pickerSearch:"" })
  assert.match(html, /Compare 1 paper\b/)
  assert.doesNotMatch(html, /Compare 1 papers/)
})
