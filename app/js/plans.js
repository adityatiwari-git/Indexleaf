import { esc, button, tool, icon, cite } from "./ui.js"

// Django supplies the same limits used to check account writes.
export function usage(state) {
  const used = state.papers.filter(p => !p.sample).length
  const total = state.plan.papers
  return {used, total, remaining:Math.max(0, total - used)}
}

export function verifyDismissKey(userId) {
  const clean = String(userId ?? "").trim()
  if (!clean) return null
  return "indexleaf-verify-dismissed:" + clean
}

export function shouldShowVerifyNotice({ userId, emailVerified, storage } = {}) {
  const key = verifyDismissKey(userId)
  if (!key || emailVerified !== false) return false
  try {
    return storage?.getItem(key) !== "1"
  } catch {
    return true
  }
}

export function hasReports(access) {
  const current = access?.current
  const plan = access?.plans?.[current]
  if (typeof plan?.reports === "boolean") return plan.reports
  return current === "pro" || current === "researcher"
}

export function planMeter(state) {
  const {used, total} = usage(state)
  return `<button class="plan-meter" data-do="plans" title="View plans and library usage">
    <span class="between"><b>${esc(state.plan.name)}</b><span>${used} / ${total} papers ${icon("ChevronDown",14)}</span></span>
    <span class="meter-track"><i style="width:${Math.min(100, used / total * 100)}%"></i></span>
  </button>`
}

export function capacityMessage(state, count) {
  const {used, total, remaining} = usage(state)
  if (count <= remaining) return ""
  if (!remaining) return `Your library has ${used} personal papers. Your limit is ${total}, including Trash. You can still read, edit and export everything.`
  return `You tried to add ${count} papers, but only ${remaining} more will fit. Nothing was added. Choose a smaller batch.`
}

export function planPanel(state, reason = "") {
  const {current, plans} = state.access
  const {used, total} = usage(state)
  const names = ["guest","free","starter","pro","researcher"].filter(n => plans[n])
  const paid = names.filter(n => n !== "guest" && n !== "free")
  const row = (label, values) => `<tr><th scope="row">${label}</th>${values.map((value,i) =>
    `<td class="${current === names[i] ? "this-plan" : ""}">${value}</td>`).join("")}</tr>`
  const priceLabel = n => {
    const p = plans[n]
    if (!p.priceInr) return "Free"
    return `₹${p.priceInr}`
  }
  const summaryPrices = paid.map(n => `${plans[n].name} ₹${plans[n].priceInr} ($${plans[n].priceUsd})`).join(" · ")
  return `${reason ? `<p class="limit-message" role="status">${esc(reason)}</p>` : ""}
    <div class="plan-summary">
      <span>${esc(state.plan.name)} plan</span>
      <b>${used} of ${total} personal papers</b>
    </div>
    <div class="plans-scroll"><table class="plans">
      <thead><tr><th scope="col">Library</th>${names.map(name =>
        `<th scope="col" class="${current === name ? "this-plan" : ""}">${esc(plans[name].name)}</th>`).join("")}</tr></thead>
      <tbody>
        ${row("Price / 30 days", names.map(priceLabel))}
        ${row("Personal papers", names.map(n => plans[n].papers))}
        ${row("Compare at once", names.map(n => plans[n].compare))}
        ${row("Notes & collections", names.map(n => n === "guest" ? "This tab" : "Saved"))}
        ${row("Online search", names.map(n => n === "guest" ? "—" : "Yes"))}
        ${row("Saved projects", names.map(n => n === "guest" ? "—" : "Yes"))}
        ${row("Printable reports", names.map(n => (typeof plans[n].reports === "boolean" ? plans[n].reports : (n === "pro" || n === "researcher")) ? "Yes" : "—"))}
      </tbody>
    </table></div>
    <small>Samples are free. Papers in Trash count until you delete them permanently.</small>
    <div class="pro-preview">
      <b>30-day plans${state.access.checkoutEnabled ? "" : " · Preview"}</b>
      <span>${esc(summaryPrices)} per 30 days</span>
      <small>${state.email ? "Check Account settings for your current subscription status." :
        state.access.checkoutEnabled ? "See Pricing for available plans." : "New subscriptions are currently closed."}</small>
    </div>
    ${state.email
      ? (used < total ? button("copy-guest","Copy guest papers","Files","outline") : button("close","Back to library","","outline"))
      : `<div class="plan-actions"><a class="btn primary" href="/register/">Create free account</a><a href="/login/">Log in</a></div>
         <small>After signing in, choose which guest papers to copy into your account.</small>`}
    <small style="margin-top:14px;display:flex;flex-wrap:wrap;gap:10px;justify-content:center">
      ${state.email ? `<a href="/account/">Account settings</a>` : `<a href="/welcome/">About</a>`}
      <a href="/pricing/">Pricing</a>
      <a href="/privacy/">Privacy</a>
      <a href="/terms/">Terms</a>
    </small>`
}

export function copyCandidates(guestPapers, accountPapers) {
  const seen = new Set(accountPapers.map(p => p.id))
  return guestPapers.filter(p => !p.sample && !p.trashed && !seen.has(p.id))
}

export function copyForm(papers, remaining, hosted = false) {
  if (!papers.length) return "<p>No new guest papers in this browser. Samples, Trash and papers already copied are skipped.</p>"
  const max = Math.min(remaining, 30)
  return `<form id="copy-form">
    <p>Copy papers, attached PDFs and notes ${hosted ? "to your hosted account" : "into this local account"}. The originals stay in this browser.</p>
    <div class="copy-list">${papers.map(p => `<label>
      <input type="checkbox" name="papers" value="${esc(p.id)}" ${papers.length <= max ? "checked" : ""}>
      <span>${esc(p.title)}<small>${p.pdf ? "PDF · " : ""}${esc(cite(p))}</small></span></label>`).join("")}</div>
    <small>Choose up to ${Math.min(papers.length, max)} at a time. The file limit is 100 MB per batch.</small>
    <div class="form-buttons">${button("close","Cancel","","light")}<button class="btn primary">Copy selected</button></div>
  </form>`
}

export function projectForm(state) {
  const project = state.settings.projects?.find(p => p.id === state.projectId)
  return `<form id="project-form">
    <label>Project name<input name="name" value="${esc(project?.name)}" maxlength="90" required autofocus></label>
    <p>${state.compareIds.length} papers${state.phrase ? ` · “${esc(state.phrase)}”` : ""}</p>
    <small>Reopen this comparison with your latest notes.</small>
    <div class="form-buttons">${button("close","Cancel","","light")}
    <button class="btn primary">${project ? "Update project" : "Save project"}</button></div>
  </form>`
}

export function projectList(state) {
  const projects = state.settings.projects || []
  if (!projects.length) return `<p>Compare papers and choose Save project to keep them together.</p>
    ${button("nav","Compare papers","Columns2","primary","compare")}`
  return projects.map(p => `<div class="saved-project">
    <button data-do="open-project" data-id="${esc(p.id)}">
      ${icon("Files",21)}<span>${esc(p.name)}
      <small>${p.paperIds.length} papers · ${p.paperIds[0].startsWith("example-") ? "Samples" : "My library"}${p.phrase ? " · " + esc(p.phrase) : ""}</small></span>
    </button>${tool("remove-project", "Trash2", "Remove " + p.name, p.id)}</div>`).join("")
}
