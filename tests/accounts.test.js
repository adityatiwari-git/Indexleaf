import test from "node:test"
import assert from "node:assert/strict"
import { active, sidebar, topbar } from "../app/js/library.js"
import { sampleLibrary } from "../app/js/storage.js"

test("guests see both account options and a guest label", () => {
  const guest = sampleLibrary()
  const controls = topbar({search:""})
  assert.match(controls, /href="\/login\/"/)
  assert.match(controls, /href="\/register\/"/)
  assert.doesNotMatch(controls, /logout-form/)
  assert.match(sidebar(guest), /Guest/)
})

test("the signed-in library shows the account link and uses the POST logout form", () => {
  const controls = topbar({email:"reader&lab@example.test", search:""})
  assert.match(controls, /<a class="user-email cut" href="\/account\/"/)
  assert.match(controls, /reader&amp;lab@example.test/)
  assert.match(controls, /type="submit" form="logout-form"/)
  assert.doesNotMatch(controls, /href="\/register\/"/)
})

test("new accounts start empty and keep the examples separate", () => {
  const guest = sampleLibrary()
  guest.papers.push({id:"private", title:"My own notes"})
  const account = sampleLibrary(false)
  assert.equal(active(account).length, 0)
  account.settings.sample = true
  assert.equal(active(account).length, 12)
  assert.ok(account.papers.every(p => p.sample))
  assert.equal(guest.papers.length, 13)
})
