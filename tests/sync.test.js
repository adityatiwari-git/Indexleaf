import test from "node:test"
import assert from "node:assert/strict"

test("the revision check signals changes without reloading an active account", async t => {
  const listeners = {}
  const original = globalThis.fetch
  let reloads = 0
  globalThis.location = {reload(){reloads++}}
  globalThis.document = {body:{dataset:{userId:"15",email:"reader@example.test"}}, hidden:false,
    addEventListener(name,callback){listeners[name] = callback}}
  globalThis.window = {
    addEventListener(name,callback){listeners[name] = callback},
    setInterval(callback){listeners.tick = callback}
  }
  t.after(() => {
    globalThis.fetch = original
    delete globalThis.window
    delete globalThis.location
    delete globalThis.document
  })
  let session = {id:15, plan:"free", revision:1}
  globalThis.fetch = async path => Response.json(path === "/api/session/" ? session : {revision:1, papers:[], settings:{}})
  const account = await import("../app/js/account.js")
  await account.openLibrary()
  let notice
  account.watchSession((changed,plan) => {notice = {changed,plan}})
  await listeners.focus()
  assert.deepEqual(notice, {changed:false,plan:"free"})
  session = {id:15, plan:"pro", revision:2}
  document.hidden = true
  await listeners.tick()
  assert.equal(notice.changed,false)
  document.hidden = false
  await listeners.visibilitychange()
  assert.deepEqual(notice, {changed:true,plan:"pro"})
  assert.equal(reloads,0)
  session = {id:null}
  await listeners.focus()
  assert.equal(reloads,1)
})
