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

test("email verification reminder dismissal is scoped by internal user ID, not shared or keyed by email", async () => {
  const plans = await import("../app/js/plans.js")
  assert.equal(typeof plans.verifyDismissKey, "function")
  assert.equal(typeof plans.shouldShowVerifyNotice, "function")
  const store = new Map()
  const storage = {
    getItem: key => store.has(key) ? store.get(key) : null,
    setItem: (key, value) => store.set(key, String(value)),
    removeItem: key => store.delete(key),
  }
  const keyA = plans.verifyDismissKey("101")
  const keyB = plans.verifyDismissKey("202")
  assert.ok(keyA && keyB && keyA !== keyB)
  assert.equal(plans.verifyDismissKey(""), null)
  assert.doesNotMatch(keyA, /@/)
  // User A dismisses the reminder in this tab.
  storage.setItem(keyA, "1")
  assert.equal(plans.shouldShowVerifyNotice({userId:"101", emailVerified:false, storage}), false)
  // User B signs in on the same tab and must still see the reminder.
  assert.equal(plans.shouldShowVerifyNotice({userId:"202", emailVerified:false, storage}), true)
  // Once B verifies their email, the reminder disappears.
  assert.equal(plans.shouldShowVerifyNotice({userId:"202", emailVerified:true, storage}), false)
  // Guests never see the reminder.
  assert.equal(plans.shouldShowVerifyNotice({userId:"", emailVerified:false, storage}), false)
})

test("main.js imports per-user verification helpers, clears legacy key, and wires dismiss-verify safely", async () => {
  const { readFile } = await import("node:fs/promises")
  const source = await readFile(new URL("../app/js/main.js", import.meta.url), "utf8")
  assert.match(source, /import\s*\{[^}]*\bshouldShowVerifyNotice\b[^}]*\bverifyDismissKey\b[^}]*\}\s*from\s*"\.\/plans\.js"/)
  assert.match(source, /const userId = document\.body\.dataset\.userId/)
  assert.match(source, /removeItem\("indexleaf-verify-dismissed"\)/)
  assert.doesNotMatch(source, /getItem\("indexleaf-verify-dismissed"\)/)
  assert.doesNotMatch(source, /setItem\("indexleaf-verify-dismissed"/)
  assert.match(source, /case "dismiss-verify":[\s\S]*verifyDismissKey\(userId\)[\s\S]*syncVerifyNotice\(\)/)
  assert.match(source, /function verifyStorage\(\)[\s\S]*catch \{ return null \}/)
})
