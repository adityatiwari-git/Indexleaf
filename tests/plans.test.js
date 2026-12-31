import test from "node:test"
import assert from "node:assert/strict"
import { sampleLibrary } from "../app/js/storage.js"
import { topbar, sidebar, collectionPage } from "../app/js/library.js"
import { comparePage } from "../app/js/tools.js"
import { capacityMessage, copyCandidates, copyForm, planPanel, projectList, usage } from "../app/js/plans.js"

const plans = {
  guest:{name:"Guest", papers:3, compare:2},
  free:{name:"Free", papers:30, compare:4},
  pro:{name:"Pro", papers:500, compare:20}
}
function setup(current = "guest") {
  return {...sampleLibrary(), access:{current, plans}, plan:plans[current],
    email:current === "guest" ? "" : "student@example.test", search:"", section:"all", selected:[],
    status:"", limit:48, sort:"Date added", compareIds:[], pickerSearch:""}
}

test("twelve examples cost zero slots, Trash counts, oversized batches are rejected whole", () => {
  const state = setup()
  assert.deepEqual(usage(state), {used:0,total:3,remaining:3})
  state.papers.push({id:"a", trashed:true}, {id:"b"})
  assert.equal(capacityMessage(state,1),"")
  assert.match(capacityMessage(state,2),/Nothing was added/)
  state.papers.push({id:"c"}, {id:"old"})
  assert.equal(usage(state).remaining,0)
  assert.match(capacityMessage(state,1),/read, edit and export/)
})

test("the plans dialog explains the free account and previews Pro without a checkout", () => {
  const guest = setup()
  assert.match(sidebar(guest), /0 \/ 3 papers/)
  assert.match(collectionPage(guest), /View plans/)
  const html = planPanel(guest, "invalid <b>batch</b>")
  assert.match(html, /href="\/register\/"/)
  assert.match(html, /₹39/)
  assert.match(html, /US\$3/)
  assert.match(html, /&lt;b&gt;/)
  assert.doesNotMatch(html, /checkout/)
  const free = setup("free")
  assert.match(topbar(free), /href="\/account\/"/)
  assert.match(sidebar(free), /data-do="plans"/)
  assert.match(planPanel(free), /Copy guest papers/)
  assert.doesNotMatch(planPanel(free), /href="\/register\/"/)
})

test("comparison controls match guest, free and Pro limits and allow saving", () => {
  for (const kind of Object.keys(plans)) {
    const state = setup(kind)
    const picker = comparePage(state)
    assert.ok(picker.includes(kind === "guest" ? "Choose 2 papers." : "Choose 2 to " + plans[kind].compare))
    state.compareIds = ["example-1", "example-4"]
    assert.match(comparePage(state), /data-do="save-project"/)
    assert.match(comparePage(state), /data-do="report"/)
  }
})

test("guest copy excludes samples, trash and all IDs already in the account", () => {
  const personal = {id:"abc", title:"<img> paper", folder:"Reading", notes:"Mine", pdf:true}
  const local = [...sampleLibrary().papers, personal, {id:"b", trashed:true}, {id:"c"}]
  const papers = copyCandidates(local, [{id:"c", trashed:true}])
  assert.deepEqual(papers,[personal])
  assert.deepEqual(copyCandidates(papers,[personal]),[])
  assert.doesNotMatch(copyForm(papers, 1), /<img>/)
  assert.match(copyForm(papers, 1), /PDF/)
})

test("project names and search phrases are rendered as text", () => {
  const state = setup("free")
  state.settings.projects = [{id:"123", paperIds:["abc","cde"], name:"<a>Study</a>", phrase:"<i>term</i>"}]
  assert.doesNotMatch(projectList(state), /<a>|<i>/)
  assert.match(projectList(state), /&lt;i&gt;/)
})
