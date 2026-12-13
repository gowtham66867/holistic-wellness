"use strict";
/* Holistic Wellness workspace: client, coach and admin views over /api/v1/workspace.
   All access rules are enforced by the server; this page only displays what it returns. */

const API = "/api/v1/workspace";
const FIELD_LABELS = { sleep: "Sleep", movement: "Movement", stress: "Stress", energy: "Energy",
  available_time: "Available time", context_text: "Notes" };
const FIELD_KEYS = { sleep: "sleep_hours", movement: "movement_minutes", stress: "stress", energy: "energy",
  available_time: "available_minutes", context_text: "context_text" };
const FIELD_UNITS = { sleep: "hours", movement: "minutes", stress: "/ 5", energy: "/ 5", available_time: "minutes" };
const SCOPE_INFO = {
  "coach_view:sleep": ["Sleep", "Your coach sees hours slept, e.g. “6.5 hours”."],
  "coach_view:movement": ["Movement", "Your coach sees minutes of movement, e.g. “20 minutes”."],
  "coach_view:stress": ["Stress", "Your coach sees your 1–5 stress rating."],
  "coach_view:energy": ["Energy", "Your coach sees your 1–5 energy rating."],
  "coach_view:available_time": ["Available time", "Your coach sees how many minutes you said you had."],
  "coach_view:context_text": ["Notes", "Your coach sees the short notes you write, in your own words."],
  "ai_draft": ["AI drafts for your coach", "The fields you share above may be sent to an AI provider so your coach can prepare a draft. Your coach reviews every draft; nothing is sent to you automatically."],
  "cohort_aggregate": ["Group reports", "Only counts of check-ins (never values) appear in group reports, and only when at least 10 members are included."],
};

const state = { token: null, me: null, home: null };
let googleAuth = null;
let googleModules = null;
let googleAuthPromise = null;

/* ── Utilities ─────────────────────────────────────────────────────────── */
const $ = (sel, root = document) => root.querySelector(sel);
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function fmtTime(ts) {
  if (!ts) return "—";
  const d = new Date(ts * 1000);
  return d.toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}
function fmtDate(ts) {
  if (!ts) return "—";
  return new Date(ts * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}
function storeGet(key) { try { return sessionStorage.getItem(key); } catch { return null; } }
function storeSet(key, value) { try { value == null ? sessionStorage.removeItem(key) : sessionStorage.setItem(key, value); } catch { /* private mode */ } }
function announce(text) { $("#live").textContent = text; }
let toastTimer;
function toast(text) {
  const el = $("#toast"); el.textContent = text; el.hidden = false; announce(text);
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { el.hidden = true; }, 3800);
}
function confirmDialog(title, html, okLabel = "Confirm") {
  const dialog = $("#dialog");
  $("#dialogTitle").textContent = title; $("#dialogText").innerHTML = html; $("#dialogOk").textContent = okLabel;
  dialog.showModal();
  return new Promise((resolve) => dialog.addEventListener("close", () => resolve(dialog.returnValue === "ok"), { once: true }));
}

class ApiError extends Error { constructor(status, message) { super(message); this.status = status; } }
async function api(path, { method = "GET", body } = {}) {
  const headers = { "Content-Type": "application/json" };
  if (state.token) headers.Authorization = "Bearer " + state.token;
  let response;
  try {
    response = await fetch(path.startsWith("/api/") ? path : API + path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  } catch {
    throw new ApiError(0, "Can't reach the server. Check that it is running, then try again.");
  }
  const text = await response.text();
  let data = {};
  try { data = text ? JSON.parse(text) : {}; } catch { data = { text }; }
  if (!response.ok) {
    let message = typeof data.detail === "string" ? data.detail : "Please check your entries and try again.";
    if (Array.isArray(data.detail)) message = "Some entries aren't valid: " + data.detail.map((d) => d.msg).join("; ");
    throw new ApiError(response.status, message);
  }
  return data;
}

function errorBox(error) {
  const kind = error.status === 503 ? "Not configured" : error.status === 403 ? "Not available to your account" : "Something went wrong";
  return `<div class="notice ${error.status === 503 ? "notice-info" : "notice-danger"}" role="alert"><strong>${esc(kind)}</strong>${esc(error.message)}</div>`;
}
function loading() { return `<p class="muted" aria-busy="true">Loading…</p>`; }
function render(html) { const main = $("#main"); main.innerHTML = html; }
function valueCell(checkin, field) {
  if (checkin.not_shared && checkin.not_shared.includes(field)) return `<span class="notprov">Not shared</span>`;
  const v = checkin[FIELD_KEYS[field]];
  if (v === null || v === undefined || v === "") return `<span class="notprov">Not provided</span>`;
  if (field === "context_text") return `<div class="quote">${esc(v)}</div>`;
  return `${esc(v)} <span class="muted small">${esc(FIELD_UNITS[field] || "")}</span>`;
}

/* ── Navigation ────────────────────────────────────────────────────────── */
const NAV = {
  client: [["Today", [["#/client", "Home"], ["#/client/plan", "My starting plan"], ["#/client/checkin", "New check-in"], ["#/client/history", "My check-ins"]]],
           ["Coaching", [["#/client/momentum", "My momentum"], ["#/client/coaches", "Find a coach"], ["#/client/chess", "Video coach & chess"]]],
           ["Privacy", [["#/client/sharing", "What I share"], ["#/client/access", "Who accessed my data"], ["#/client/delete", "Delete my coaching data"]]],
           ["Plans", [["#/plans", "Plans"]]]],
  coach: [["Coaching", [["#/coach", "My team"], ["#/coach/drafts", "Review queue"], ["#/coach/report", "Team summary"]]],
          ["Leadership", [["#/coach/leadership", "My leadership"]]],
          ["Marketplace", [["#/coach/marketplace", "Listings & enquiries"], ["#/coach/chess", "Chess coaching"]]],
          ["Plans", [["#/plans", "Plans"]]]],
  admin: [["Operations", [["#/admin", "Overview"], ["#/admin/coaches", "Coaches"], ["#/admin/clients", "Clients & assignments"], ["#/admin/cohorts", "Cohorts"]]],
          ["Oversight", [["#/admin/reports", "Program reports"], ["#/admin/issues", "Access issues"], ["#/admin/audit", "Audit log"], ["#/admin/settings", "Settings"]]],
          ["Plans", [["#/plans", "Plans"]]]],
};
function buildNav() {
  const nav = $("#nav");
  if (!state.me) { nav.hidden = true; $("#menuBtn").hidden = true; return; }
  const groups = NAV[state.me.role] || [];
  nav.innerHTML = groups.map(([title, links]) => `<div class="group">${esc(title)}</div>` +
    links.map(([href, label]) => `<a href="${href}">${esc(label)}</a>`).join("")).join("");
  const narrow = window.matchMedia("(max-width: 900px)").matches;
  $("#menuBtn").hidden = !narrow;
  nav.hidden = narrow;
  markNav();
}
function markNav() {
  const hash = location.hash || "#/";
  document.querySelectorAll("#nav a").forEach((a) => {
    const href = a.getAttribute("href");
    const match = hash === href || (href.split("/").length > 2 && hash.startsWith(href + "/"));
    a.toggleAttribute("aria-current", false);
    if (match) a.setAttribute("aria-current", "page");
  });
  if (!document.querySelector("#nav a[aria-current]")) {
    const base = document.querySelector(`#nav a[href="${hash.split("/").slice(0, 2).join("/")}"]`);
    if (base) base.setAttribute("aria-current", "page");
  }
}
$("#menuBtn").addEventListener("click", () => {
  const nav = $("#nav"); nav.hidden = !nav.hidden;
  $("#menuBtn").setAttribute("aria-expanded", String(!nav.hidden));
});
$("#nav").addEventListener("click", (e) => {
  if (e.target.closest("a") && window.matchMedia("(max-width: 900px)").matches) { $("#nav").hidden = true; $("#menuBtn").setAttribute("aria-expanded", "false"); }
});
window.addEventListener("resize", () => { if (state.me) buildNav(); });
$("#signOut").addEventListener("click", async () => {
  if (googleAuthPromise) await googleAuthPromise;
  if (googleAuth?.currentUser) await googleModules.signOut(googleAuth);
  state.token = null; state.me = null; storeSet("hw_token", null); location.hash = "#/"; await boot();
});

function publicToday() {
  document.body.classList.add("public-today");
  render('<div class="page-head"><div><h1>Today with Aayu</h1><p class="muted">Your daily wellbeing space</p></div><a class="btn" href="#/plans">Explore plans</a></div>' +
    '<section class="panel"><h2>How is today going?</h2><p class="small muted">This preview stays on this device and is not sent to the server.</p>' +
    '<form id="publicCheckin" class="stack"><div class="row"><label>Sleep last night <input id="guestSleep" type="number" min="0" max="24" step="0.5" placeholder="Hours"></label>' +
    '<label>Movement today <input id="guestMovement" type="number" min="0" max="600" placeholder="Minutes"></label>' +
    '<label>Energy <select id="guestEnergy"><option value="">Choose</option><option value="1">1 · Low</option><option value="2">2</option><option value="3">3 · Steady</option><option value="4">4</option><option value="5">5 · High</option></select></label></div>' +
    '<div class="row"><button class="btn btn-primary">Update today</button><button class="btn" type="button" id="guestClear">Clear</button></div></form>' +
    '<p id="guestSummary" class="muted" aria-live="polite">Add a few signals to see your day at a glance.</p></section>' +
    '<section class="panel"><h2>Explore Aayu</h2><div class="row"><button class="btn" type="button" data-preview="Food">Food</button><button class="btn" type="button" data-preview="Movement">Movement</button><button class="btn" type="button" data-preview="Focus">Focus</button><button class="btn" type="button" data-preview="Sleep">Sleep</button></div><p id="featurePreview" class="muted">Choose an area to see a practical starting point.</p></section>' +
    '<section class="panel"><h2>Coaching and billing</h2><p class="muted">Coach records require explicit sharing. Stripe checkout requires a verified account and is unavailable in this public preview.</p><a class="btn" href="#/plans">See plan details</a></section>');
  const summary = () => {
    const values = [$("#guestSleep").value && $("#guestSleep").value + " hours of sleep", $("#guestMovement").value && $("#guestMovement").value + " minutes of movement", $("#guestEnergy").value && "energy " + $("#guestEnergy").value + "/5"].filter(Boolean);
    $("#guestSummary").textContent = values.join(" · ") || "Add a few signals to see your day at a glance.";
  };
  $("#publicCheckin").addEventListener("submit", (event) => { event.preventDefault(); summary(); });
  $("#guestClear").addEventListener("click", () => { $("#publicCheckin").reset(); summary(); });
  const tips = { Food: "Start with a meal that feels satisfying and manageable today.", Movement: "A short walk or stretch can fit between busy moments.", Focus: "Choose one task to give your attention to next.", Sleep: "Notice what helped you wind down last night." };
  document.querySelectorAll("[data-preview]").forEach((button) => button.addEventListener("click", () => { $("#featurePreview").textContent = tips[button.dataset.preview]; }));
}

async function setupGoogleAuth() {
  if (googleAuthPromise) return googleAuthPromise;
  googleAuthPromise = (async () => {
    try {
      const config = await api("/api/v1/config");
      if (!config.firebase_api_key || !config.firebase_project_id) return;
      const [appModule, authModule] = await Promise.all([
        import("https://www.gstatic.com/firebasejs/13.4.0/firebase-app.js"),
        import("https://www.gstatic.com/firebasejs/13.4.0/firebase-auth.js")
      ]);
      googleModules = authModule;
      googleAuth = authModule.getAuth(appModule.initializeApp({
        apiKey: config.firebase_api_key,
        authDomain: `${config.firebase_project_id}.firebaseapp.com`,
        projectId: config.firebase_project_id
      }));
      await googleAuth.authStateReady();
      authModule.onIdTokenChanged(googleAuth, async (user) => {
        if (user && state.me) { state.token = await user.getIdToken(); storeSet("hw_token", state.token); }
      });
      if (!state.me && googleAuth.currentUser?.emailVerified) {
        state.token = await googleAuth.currentUser.getIdToken();
        storeSet("hw_token", state.token);
        await boot(true);
      }
      $("#googleBtn").hidden = !!state.me;
    } catch { $("#googleBtn").hidden = true; }
  })();
  return googleAuthPromise;
}
$("#googleBtn").addEventListener("click", async () => {
  const button = $("#googleBtn"); button.disabled = true;
  try {
    const result = await googleModules.signInWithPopup(googleAuth, new googleModules.GoogleAuthProvider());
    if (!result.user.emailVerified) throw new Error("This Google email is not verified.");
    state.token = await result.user.getIdToken();
    storeSet("hw_token", state.token);
    await boot(true);
  } catch (error) {
    if (error.code !== "auth/popup-closed-by-user") toast("Google sign-in did not finish. Please try again.");
  } finally { button.disabled = false; }
});

/* ── Client views ──────────────────────────────────────────────────────── */
async function clientHome() {
  render(loading());
  try {
    const [home, list] = await Promise.all([api("/client/home"), api("/checkins")]);
    state.home = home;
    const scopes = home.consent.scopes;
    const shared = scopes.filter((s) => s.startsWith("coach_view:")).map((s) => FIELD_LABELS[s.split(":")[1]]);
    const coach = home.coach
      ? `<h2>Your coach</h2><p><strong>${esc(home.coach.public_name)}</strong> <span class="tag ${home.coach.service_status === "not_staffed" ? "tag-warn" : "tag-ok"}">${esc(home.coach.service_status.replace("_", " "))}</span></p>
         ${home.coach.qualification_summary ? `<p class="small muted">${esc(home.coach.qualification_summary)}</p>` : ""}<p class="small">${esc(home.coach.note)}</p>`
      : `<h2>Your coach</h2><p class="muted">No coach is assigned to you. Your tracking works the same either way.</p>`;
    const latest = list.checkins[0];
    render(`<div class="page-head dashboard-head"><div><span class="eyebrow">Your space</span><h1>Hello${home.display_name ? ", " + esc(home.display_name) : ""}</h1>
      <p class="muted">Personal tracking is always free. Sharing with a coach is your choice.</p></div>
      <a class="btn btn-primary" href="#/client/checkin">New check-in</a></div>
      <div class="dashboard-summary" aria-label="Your overview"><div><span>Check-ins</span><strong>${list.checkins.length}</strong><small>Your recorded activity</small></div><div><span>Coach</span><strong>${home.coach ? "Connected" : "Not assigned"}</strong><small>${home.coach ? esc(home.coach.public_name) : "Find the right fit"}</small></div><div><span>Sharing</span><strong>${shared.length ? shared.length + " fields" : "Private"}</strong><small>You control access</small></div></div>
      <div class="dashboard-grid">
        <section class="panel dashboard-feature"><div class="section-heading"><span class="eyebrow">Next step</span><h2>Your starting plan</h2></div><p class="muted">A private, editable plan based on your preferences. Your answers are not sent to an AI provider.</p><a class="btn btn-primary" href="#/client/plan">Review my plan</a></section>
        <section class="panel dashboard-detail">${coach}</section>
        <section class="panel dashboard-detail"><h2>What you share</h2>
          ${shared.length ? `<p>${esc(shared.join(", "))}</p>` : `<p class="muted">You aren't sharing anything with a coach.</p>`}
          <p class="small muted">${scopes.includes("ai_draft") ? "AI drafts for your coach: on." : "AI drafts for your coach: off."}
          ${home.consent.updated_at ? " Last changed " + esc(fmtDate(home.consent.updated_at)) + "." : ""}</p>
          <a href="#/client/sharing">Change what you share</a></section>
        <section class="panel dashboard-detail"><h2>Latest check-in</h2>
          ${latest ? `<p class="small muted">Self-reported · ${esc(fmtTime(latest.submitted_at))}</p><div class="kv">${["sleep", "movement", "stress", "energy"].map((f) => `<div><span>${FIELD_LABELS[f]}</span>${valueCell(latest, f)}</div>`).join("")}</div>`
            : `<p class="muted">No check-ins yet.</p>`}</section>
      </div>`);
  } catch (error) { render(errorBox(error)); }
}

const GOAL_OPTIONS = [["more_energy", "More everyday energy"], ["strength", "Build strength"], ["consistency", "Build consistency"], ["better_sleep", "Support a steadier sleep routine"], ["stress_balance", "Make space for stress balance"]];
const FOOD_OPTIONS = [["vegetarian", "Vegetarian"], ["eggetarian", "Eggetarian"], ["mixed", "Mixed diet"], ["vegan", "Vegan"]];
const ACTIVITY_OPTIONS = [["walking", "Walking"], ["strength", "Strength training"], ["yoga", "Yoga"], ["sport", "Sport"], ["cycling", "Cycling"], ["other", "Other"]];
const SLEEP_OPTIONS = [["manual", "Manual logging"], ["wearable", "Wearable data"], ["not_tracking", "Not tracking yet"]];
function options(items, selected) { return items.map(([value, label]) => `<option value="${esc(value)}" ${selected === value ? "selected" : ""}>${esc(label)}</option>`).join(""); }
async function clientPlan() {
  render(loading());
  try {
    const [data, config] = await Promise.all([api("/client/wellness-profile"), api("/api/v1/config")]);
    const p = data.profile || { primary_goal: "consistency", food_pattern: "mixed", raw_produce: true,
      step_goal: 10000, strength_days: 2, favorite_activity: "walking", meditation_minutes: 5,
      sleep_tracking: "manual", allow_ai_personalization: false };
    const isSaved = Boolean(data.profile);
    const cards = data.plan ? data.plan.items.map((item) => `<article class="plan-item"><span class="tag">${esc(item.area)}</span><h3>${esc(item.suggestion)}</h3><p class="small muted">${esc(item.why)}</p></article>`).join("") : "";
    render(`<div class="page-head"><div><h1>Your starting plan</h1><p class="muted">Tell us what fits. You can change these choices or delete them any time.</p></div></div>
      <section class="panel"><h2>About this plan</h2><p>These are simple rules-based suggestions using only the preferences you enter here. This page does not send your answers to Gemini or another AI provider. Nothing here is a diagnosis, prescribed diet, or treatment plan.</p>
      <p class="small muted">You can leave any item at its default or skip tracking it. Your coach cannot see this profile; coach sharing controls apply separately to check-ins.</p></section>
      <form class="panel stack" id="wellnessProfileForm">
        <h2>Your preferences</h2>
        <div class="fields">
          <div class="field"><label for="planGoal">What would you like to focus on?</label><select id="planGoal" name="primary_goal">${options(GOAL_OPTIONS, p.primary_goal)}</select></div>
          <div class="field"><label for="foodPattern">Food pattern</label><select id="foodPattern" name="food_pattern">${options(FOOD_OPTIONS, p.food_pattern)}</select></div>
          <div class="field"><label for="stepsGoal">Optional daily step target</label><input id="stepsGoal" name="step_goal" type="number" min="0" max="50000" step="500" value="${esc(p.step_goal)}"><span class="hint">Editable suggestion, not a health requirement.</span></div>
          <div class="field"><label for="strengthDays">Strength days per week</label><input id="strengthDays" name="strength_days" type="number" min="0" max="7" value="${esc(p.strength_days)}"></div>
          <div class="field"><label for="activityChoice">Activity you enjoy</label><select id="activityChoice" name="favorite_activity">${options(ACTIVITY_OPTIONS, p.favorite_activity)}</select></div>
          <div class="field"><label for="meditationLength">Optional quiet or meditation break <span class="hint">minutes</span></label><input id="meditationLength" name="meditation_minutes" type="number" min="0" max="60" value="${esc(p.meditation_minutes)}"></div>
          <div class="field"><label for="sleepChoice">Sleep tracking preference</label><select id="sleepChoice" name="sleep_tracking">${options(SLEEP_OPTIONS, p.sleep_tracking)}</select></div>
        </div>
        <label class="row"><input type="checkbox" name="raw_produce" ${p.raw_produce ? "checked" : ""}> Include raw vegetables or fruit in meal ideas</label>
        <div class="notice notice-info"><strong>Optional AI personalization</strong><label class="row"><input type="checkbox" name="allow_ai_personalization" ${p.allow_ai_personalization ? "checked" : ""}> When I request paid AI ideas, send these saved preferences to Google Gemini: goal, food pattern, raw produce choice, step target, strength schedule, activity, meditation duration and sleep-tracking preference. This is separate from coach sharing; my coach cannot see this profile. I can revoke permission here.</label><p class="small">AI suggestions may be wrong and are not medical advice. We do not save the generated response in this workspace.</p></div>
        <div id="planFormMsg" aria-live="polite"></div><div class="row"><button class="btn btn-primary" type="submit">${isSaved ? "Save changes" : "Create my plan"}</button>${isSaved ? `<button class="btn btn-danger" type="button" id="deleteWellnessProfile">Delete these preferences</button>` : ""}</div>
      </form>
      ${data.plan ? `<section><div class="page-head"><div><h2>${esc(data.plan.label)}</h2><p class="muted">${esc(data.plan.disclaimer)}</p></div></div><div class="plan-items">${cards}</div>
        ${p.allow_ai_personalization ? `<section class="panel"><h2>AI ideas</h2><p class="small muted">Premium feature. Your request uses only the preferences listed in your consent and is checked before display.</p><button class="btn btn-primary" id="generateAiPlan" ${config.ai === "configured" ? "" : "disabled"}>Ask Gemini for ideas</button><div id="aiPlanMessage" aria-live="polite"></div></section>` : ""}</section>` : `<section class="panel"><h2>Your plan appears here</h2><p class="muted">Save your preferences to create an editable starter plan.</p></section>`}`);
    $("#wellnessProfileForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const form = e.currentTarget;
      const raw = Object.fromEntries(new FormData(form).entries());
      const body = { primary_goal: raw.primary_goal, food_pattern: raw.food_pattern,
        raw_produce: form.elements.raw_produce.checked, step_goal: Number(raw.step_goal),
        strength_days: Number(raw.strength_days), favorite_activity: raw.favorite_activity,
        meditation_minutes: Number(raw.meditation_minutes), sleep_tracking: raw.sleep_tracking,
        allow_ai_personalization: form.elements.allow_ai_personalization.checked };
      try { await api("/client/wellness-profile", { method: "PUT", body }); toast("Your preferences are saved."); await clientPlan(); }
      catch (error) { $("#planFormMsg").innerHTML = errorBox(error); }
    });
    if (isSaved) $("#deleteWellnessProfile").addEventListener("click", async () => {
      if (!(await confirmDialog("Delete your starting plan?", "<p>This removes your saved wellness preferences and plan from this account. Your tracking and check-ins are not affected.</p>", "Delete preferences"))) return;
      try { await api("/client/wellness-profile", { method: "DELETE" }); toast("Your saved preferences were deleted."); await clientPlan(); }
      catch (error) { $("#planFormMsg").innerHTML = errorBox(error); }
    });
    const aiButton = $("#generateAiPlan");
    if (aiButton) aiButton.addEventListener("click", async () => {
      aiButton.disabled = true; $("#aiPlanMessage").innerHTML = `<p class="muted" aria-busy="true">Preparing AI suggestions and checking their sources…</p>`;
      try {
        const result = await api("/api/v1/personalized-plan", { method: "POST", body: { consent: true } });
        $("#aiPlanMessage").innerHTML = `<div class="notice notice-info"><strong>${esc(result.summary)}</strong><p>${esc(result.notice)}</p></div>` +
          result.actions.map((a) => `<article class="plan-item"><h3>${esc(a.action)}</h3><p>${esc(a.reason)}</p><p class="small muted">Based on: ${esc(a.source_ids.join(", "))}</p></article>`).join("") +
          (result.follow_up ? `<p>${esc(result.follow_up)}</p>` : "");
      } catch (error) { $("#aiPlanMessage").innerHTML = errorBox(error) + (error.status === 403 ? `<p><a href="#/plans">Review paid plans</a></p>` : ""); }
      aiButton.disabled = false;
    });
  } catch (error) { render(errorBox(error)); }
}

function checkinForm(existing) {
  const v = (key) => (existing && existing[key] != null ? esc(existing[key]) : "");
  const max = (state.home && state.home.context_max) || 280;
  return `<form id="checkinForm" class="panel" novalidate>
    <p class="muted small">Every field is optional, but fill in at least one. Blank fields are saved as “not provided”, never as zero.</p>
    <div class="fields">
      <div class="field"><label for="f_sleep">Sleep <span class="hint">hours last night</span></label><input id="f_sleep" name="sleep_hours" type="number" min="0" max="24" step="0.25" value="${v("sleep_hours")}"></div>
      <div class="field"><label for="f_move">Movement <span class="hint">minutes</span></label><input id="f_move" name="movement_minutes" type="number" min="0" max="1440" step="1" value="${v("movement_minutes")}"></div>
      <div class="field"><label for="f_stress">Stress <span class="hint">1 low – 5 high</span></label><select id="f_stress" name="stress"><option value="">Not provided</option>${[1, 2, 3, 4, 5].map((n) => `<option ${existing && existing.stress == n ? "selected" : ""}>${n}</option>`).join("")}</select></div>
      <div class="field"><label for="f_energy">Energy <span class="hint">1 low – 5 high</span></label><select id="f_energy" name="energy"><option value="">Not provided</option>${[1, 2, 3, 4, 5].map((n) => `<option ${existing && existing.energy == n ? "selected" : ""}>${n}</option>`).join("")}</select></div>
      <div class="field"><label for="f_time">Time available today <span class="hint">minutes</span></label><input id="f_time" name="available_minutes" type="number" min="0" max="1440" step="5" value="${v("available_minutes")}"></div>
    </div>
    <div class="field"><label for="f_note">Note <span class="hint">optional, up to ${max} characters</span></label><textarea id="f_note" name="context_text" maxlength="${max}">${v("context_text")}</textarea></div>
    <div class="row"><button class="btn btn-primary" type="submit">${existing ? "Save new version" : "Save check-in"}</button>
    <a class="btn btn-quiet" href="#/client/history">Cancel</a></div>
  </form>`;
}
function readCheckin(form) {
  const data = {};
  for (const [key, raw] of new FormData(form).entries()) {
    const value = String(raw).trim();
    if (value === "") continue;
    data[key] = key === "context_text" ? value : Number(value);
  }
  return data;
}
async function clientCheckin(editId) {
  render(loading());
  try {
    if (!state.home) state.home = await api("/client/home");
    let existing = null;
    if (editId) existing = (await api("/checkins")).checkins.find((c) => c.id === editId);
    render(`<div class="page-head"><div><h1>${existing ? "Edit check-in" : "New check-in"}</h1>
      <p class="muted">${existing ? "Editing saves a new version and retires the old one." : "A quick, voluntary check-in."}</p></div></div>
      <div id="formMsg"></div>${checkinForm(existing)}`);
    $("#checkinForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = readCheckin(e.target);
      if (!editId) body.tz_offset_minutes = -new Date().getTimezoneOffset();
      try {
        const result = editId ? await api(`/checkins/${encodeURIComponent(editId)}`, { method: "PUT", body })
          : await api("/checkin", { method: "PUT", body });
        if (result.safety_message) {
          $("#formMsg").innerHTML = `<div class="notice notice-danger" role="alert"><strong>Your check-in was saved.</strong>${esc(result.safety_message)}</div>`;
          $("#formMsg").scrollIntoView(); announce(result.safety_message);
          return;
        }
        toast(result.shared ? "Saved. Shared fields are visible to your coach." : "Saved. Nothing is shared with a coach.");
        location.hash = "#/client/history";
      } catch (error) { $("#formMsg").innerHTML = errorBox(error); }
    });
  } catch (error) { render(errorBox(error)); }
}
async function clientHistory() {
  render(loading());
  try {
    const list = (await api("/checkins")).checkins;
    const rows = list.map((c) => `<tr>
      <td data-label="Submitted">${esc(fmtTime(c.submitted_at))}<div class="small muted">Self-reported</div></td>
      ${["sleep", "movement", "stress", "energy", "available_time"].map((f) => `<td data-label="${FIELD_LABELS[f]}">${valueCell(c, f)}</td>`).join("")}
      <td data-label="Note">${c.context_text ? `<span class="small">${esc(c.context_text)}</span>` : `<span class="notprov">Not provided</span>`}</td>
      <td data-label="Actions"><div class="row"><a class="btn" href="#/client/checkin/${encodeURIComponent(c.id)}">Edit</a>
      <button class="btn btn-danger" data-del="${esc(c.id)}">Delete</button></div></td></tr>`).join("");
    render(`<div class="page-head"><div><h1>My check-ins</h1><p class="muted">Deleting a check-in hides it from your coach at once and withdraws drafts that used it.</p></div>
      <a class="btn btn-primary" href="#/client/checkin">New check-in</a></div>
      <section class="panel">${list.length ? `<table class="stackable"><thead><tr><th>Submitted</th><th>Sleep</th><th>Movement</th><th>Stress</th><th>Energy</th><th>Time</th><th>Note</th><th><span class="sr-only">Actions</span></th></tr></thead><tbody>${rows}</tbody></table>`
        : `<div class="empty">No check-ins yet.</div>`}</section>`);
    document.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async () => {
      if (!(await confirmDialog("Delete this check-in?", "<p>It disappears from your coach's view immediately. Drafts that used it are withdrawn.</p>", "Delete"))) return;
      try { await api(`/checkins/${encodeURIComponent(b.dataset.del)}`, { method: "DELETE" }); toast("Check-in deleted."); clientHistory(); }
      catch (error) { toast(error.message); }
    }));
  } catch (error) { render(errorBox(error)); }
}
async function clientSharing() {
  render(loading());
  try {
    const home = await api("/client/home");
    state.home = home;
    const current = new Set(home.consent.scopes);
    const scopeRow = (scope) => `<div class="check"><input type="checkbox" id="s_${esc(scope)}" value="${esc(scope)}" ${current.has(scope) ? "checked" : ""}>
      <label for="s_${esc(scope)}">${esc(SCOPE_INFO[scope][0])}<div class="hint">${esc(SCOPE_INFO[scope][1])}</div></label></div>`;
    const ageBlock = home.age_confirmed ? "" : `<div class="notice notice-warn"><strong>Confirm your age first</strong>Sharing with a coach is for adults (18+). Your personal tracking isn't affected.
      <div class="row" style="margin-top:8px"><button class="btn" id="ageBtn">I am 18 or older</button></div></div>`;
    render(`<div class="page-head"><div><h1>What I share</h1><p class="muted">Nothing is ticked for you. Choose each item separately; changes apply to the next request.</p></div></div>
      ${ageBlock}
      <form class="panel" id="consentForm"><h2>With your coach</h2>
        ${Object.keys(SCOPE_INFO).filter((s) => s.startsWith("coach_view:")).map(scopeRow).join("")}
        <hr class="divider"><h2>Other uses</h2>${scopeRow("ai_draft")}${scopeRow("cohort_aggregate")}
        <details><summary class="small">Read the full consent notice (version ${esc(home.consent.notice_version)})</summary><p class="small muted">${esc(home.consent.notice_text)}</p></details>
        <div id="consentMsg"></div>
        <div class="row" style="margin-top:12px"><button class="btn btn-primary" type="submit">Save my choices</button>
        <button class="btn btn-danger" type="button" id="stopAll">Stop sharing everything</button></div>
        <p class="small muted">${home.consent.updated_at ? "Last changed " + esc(fmtTime(home.consent.updated_at)) : "Not shared yet."}</p>
      </form>
      <section class="panel"><h2>Display name</h2><p class="small muted">Shown to your coach instead of an account code.</p>
        <form id="nameForm" class="row"><label class="sr-only" for="dn">Display name</label><input id="dn" type="text" maxlength="40" value="${esc(home.display_name || "")}" style="max-width:280px"><button class="btn">Save name</button></form></section>`);
    const ageBtn = $("#ageBtn");
    if (ageBtn) ageBtn.addEventListener("click", async () => { try { await api("/age", { method: "PUT", body: { confirmed_18_or_over: true } }); toast("Thanks. You can now choose what to share."); clientSharing(); } catch (error) { toast(error.message); } });
    $("#consentForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const scopes = [...e.target.querySelectorAll("input[type=checkbox]:checked")].map((i) => i.value);
      try {
        if (!scopes.length) await api("/consent", { method: "PUT", body: { share_checkin: false } });
        else await api("/consent", { method: "PUT", body: { scopes, notice_version: home.consent.notice_version } });
        toast("Your choices were saved."); clientSharing();
      } catch (error) { $("#consentMsg").innerHTML = errorBox(error); }
    });
    $("#stopAll").addEventListener("click", async () => {
      if (!(await confirmDialog("Stop sharing everything?", "<p>Your coach loses access to your check-ins and drafts immediately. Your tracking is unchanged.</p>", "Stop sharing"))) return;
      try { await api("/consent", { method: "PUT", body: { share_checkin: false } }); toast("Sharing stopped."); clientSharing(); } catch (error) { toast(error.message); }
    });
    $("#nameForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      try { await api("/profile", { method: "PUT", body: { display_name: $("#dn").value } }); toast("Name saved."); } catch (error) { toast(error.message); }
    });
  } catch (error) { render(errorBox(error)); }
}
async function clientAccess() {
  render(loading());
  try {
    const events = (await api("/access-log")).events;
    render(`<div class="page-head"><div><h1>Who accessed my data</h1><p class="muted">Every time a coach or administrator opens or acts on your shared data, it's listed here.</p></div></div>
      <section class="panel">${events.length ? `<table class="stackable"><thead><tr><th>When</th><th>Who</th><th>What</th></tr></thead><tbody>
      ${events.map((e) => `<tr><td data-label="When">${esc(fmtTime(e.at))}</td><td data-label="Who">${esc(e.who)}</td><td data-label="What">${esc(e.what)}</td></tr>`).join("")}</tbody></table>`
        : `<div class="empty">Nobody has accessed your shared data yet.</div>`}</section>`);
  } catch (error) { render(errorBox(error)); }
}
async function clientDelete() {
  render(loading());
  try {
    const preview = await api("/account/deletion-preview");
    const r = preview.removed;
    render(`<div class="page-head"><div><h1>Delete my coaching data</h1><p class="muted">Review exactly what happens before you confirm.</p></div></div>
      <div class="grid-2"><section class="panel"><h2>Removed</h2><ul>
        <li>${r.checkins} check-ins</li><li>${r.drafts} coach drafts</li><li>${r.coach_notes_about_you} coach notes about you</li>
        <li>${r.consent_records} consent records</li><li>${r.coach_assignments} coach assignment records</li><li>${r.cohort_memberships} group memberships</li></ul></section>
      <section class="panel"><h2>Kept</h2><p>${esc(preview.kept.access_log)}</p><p class="small muted">${esc(preview.not_affected)}</p></section></div>
      <form class="panel" id="delForm"><label for="delText">Type <strong>DELETE MY COACHING DATA</strong> to confirm</label>
      <input id="delText" type="text" autocomplete="off" style="max-width:360px"><div id="delMsg"></div>
      <div class="row" style="margin-top:10px"><button class="btn btn-danger">Delete permanently</button></div></form>`);
    $("#delForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await api("/account/delete", { method: "POST", body: { confirm: $("#delText").value } });
        render(`<section class="panel"><h1>Your coaching data was deleted</h1><p>You've been signed out. Test accounts are recreated by running the seed script again.</p><p><a href="#/">Back to sign-in</a></p></section>`);
        state.token = null; state.me = null; storeSet("hw_token", null); buildNav(); $("#signOut").hidden = true;
      } catch (error) { $("#delMsg").innerHTML = errorBox(error); }
    });
  } catch (error) { render(errorBox(error)); }
}

/* ── Coach views ───────────────────────────────────────────────────────── */
let teamFilter = "all";
async function coachTeam() {
  render(loading());
  try {
    const data = await api(`/team?filter=${teamFilter}`);
    const filters = [["all", "All"], ["due", "Follow-up due"], ["recent", "Recent (7 days)"], ["inactive", "No check-in this period"]];
    const rows = data.members.map((m) => `<tr class="clickable" data-ref="${esc(m.ref)}" tabindex="0" aria-label="Open ${esc(m.name)}">
      <td data-label="Client"><strong>${esc(m.name)}</strong> ${m.safety_flag ? `<span class="tag tag-danger">Safety flag</span>` : ""}<div class="small muted">${esc(m.ref)}</div></td>
      <td data-label="Last check-in">${esc(fmtTime(m.last_checkin_at))}</td>
      <td data-label="Status">${m.due ? `<span class="tag tag-warn">Follow-up due</span>` : m.inactive ? `<span class="tag">No recent check-in</span>` : `<span class="tag tag-ok">Reviewed</span>`}<div class="small muted">${esc(m.status)}</div></td>
      <td data-label="Shared">${esc(m.shared_fields.map((f) => FIELD_LABELS[f]).join(", "))}${m.ai_consent ? `<div class="small muted">AI drafts allowed</div>` : ""}</td>
      <td data-label="Missing">${m.missing_fields.length ? esc(m.missing_fields.map((f) => FIELD_LABELS[f]).join(", ")) : `<span class="muted">None</span>`}</td></tr>`).join("");
    render(`<div class="page-head dashboard-head"><div><span class="eyebrow">Coach workspace</span><h1>My team</h1><p class="muted">Only assigned clients who chose to share appear here. Review cadence: about every ${data.cadence_days} days.</p></div><a class="btn" href="#/coach/leadership">My leadership</a></div>
      <div class="dashboard-summary" aria-label="Team overview"><div><span>Clients</span><strong>${data.total}</strong><small>Assigned and sharing</small></div><div><span>Follow-up due</span><strong>${data.members.filter(m => m.due).length}</strong><small>On this page</small></div><div><span>No recent check-in</span><strong>${data.members.filter(m => m.inactive).length}</strong><small>On this page</small></div></div>
      <div class="filters" role="group" aria-label="Filter clients">${filters.map(([key, label]) => `<button class="btn" aria-pressed="${teamFilter === key}" data-filter="${key}">${label}</button>`).join("")}</div>
      <section class="panel">${data.members.length ? `<table class="stackable"><thead><tr><th>Client</th><th>Last shared check-in</th><th>Status</th><th>Shared fields</th><th>Missing in latest</th></tr></thead><tbody>${rows}</tbody></table>
        <p class="small muted">${data.total} clients · page ${data.page} of ${data.pages}</p>` : `<div class="empty">No clients match this filter.</div>`}</section>`);
    document.querySelectorAll("[data-filter]").forEach((b) => b.addEventListener("click", () => { teamFilter = b.dataset.filter; coachTeam(); }));
    document.querySelectorAll("tr[data-ref]").forEach((tr) => {
      const open = () => { location.hash = "#/coach/client/" + encodeURIComponent(tr.dataset.ref); };
      tr.addEventListener("click", open); tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } });
    });
  } catch (error) { render(errorBox(error)); }
}
async function coachClient(ref) {
  render(loading());
  try {
    const [t, status] = await Promise.all([api(`/clients/${encodeURIComponent(ref)}/timeline`), api("/drafts/status")]);
    const fields = ["sleep", "movement", "stress", "energy", "available_time"];
    const safetyHtml = t.safety.map((s) => `<div class="notice notice-danger" role="alert"><strong>${esc(s.banner)}</strong>
      ${s.client_words ? `<div class="quote">${esc(s.client_words)}</div>` : `<p class="small">The client's note isn't shared with you.</p>`}
      <p class="small">${esc(s.procedure)}</p><p class="small">Flagged ${esc(fmtTime(s.at))}</p></div>`).join("");
    const items = t.checkins.map((c) => `<div class="timeline-item"><div class="row"><strong>${esc(c.local_date)}</strong><span class="small muted">Self-reported · submitted ${esc(fmtTime(c.submitted_at))}</span></div>
      <div class="kv">${fields.map((f) => `<div><span>${FIELD_LABELS[f]}</span>${valueCell(c, f)}</div>`).join("")}</div>
      ${t.consent.fields.includes("context_text") ? (c.context_text ? `<div class="quote">${esc(c.context_text)}</div>` : "") : ""}</div>`).join("");
    render(`<p><a href="#/coach">← My team</a></p>
      <div class="page-head"><div><h1>${esc(t.name)}</h1><p class="muted small">${esc(t.ref)} · Consent version ${esc(t.consent.version)}, updated ${esc(fmtDate(t.consent.updated_at))}</p></div>
      <div class="row"><button class="btn" id="reviewedBtn">Mark reviewed</button>
      <button class="btn btn-primary" id="draftBtn" ${t.consent.ai_draft && status.configured ? "" : "disabled"}>Prepare draft</button></div></div>
      ${safetyHtml}
      <p class="small muted">${t.consent.ai_draft ? esc(status.label) : "The client hasn't allowed AI drafts."}${t.last_reviewed_at ? " · Last reviewed " + esc(fmtTime(t.last_reviewed_at)) : ""}</p>
      <div id="clientMsg"></div>
      <div class="grid-2"><section class="panel"><h2>Shared check-ins</h2>
        <p class="small muted">Shared: ${esc(t.consent.fields.map((f) => FIELD_LABELS[f]).join(", "))}. Fields the client hasn't shared show as “Not shared”.</p>
        ${items || `<div class="empty">No shared check-ins yet.</div>`}</section>
      <section class="panel"><h2>My private notes</h2><p class="small muted">Only you can see these. They're deleted if the client deletes their data.</p>
        <form id="noteForm"><label class="sr-only" for="note">New note</label><textarea id="note" maxlength="2000"></textarea>
        <div class="row" style="margin-top:8px"><button class="btn">Add note</button></div></form>
        ${t.notes.map((n) => `<div class="timeline-item"><div class="small muted">${esc(fmtTime(n.at))}</div>${esc(n.text)}</div>`).join("")}</section></div>`);
    $("#reviewedBtn").addEventListener("click", async () => { try { await api(`/clients/${encodeURIComponent(ref)}/reviewed`, { method: "POST" }); toast("Marked as reviewed."); coachClient(ref); } catch (error) { toast(error.message); } });
    $("#noteForm").addEventListener("submit", async (e) => {
      e.preventDefault(); const text = $("#note").value.trim(); if (!text) return;
      try { await api(`/clients/${encodeURIComponent(ref)}/notes`, { method: "POST", body: { text } }); coachClient(ref); } catch (error) { toast(error.message); }
    });
    $("#draftBtn").addEventListener("click", async () => {
      $("#draftBtn").disabled = true; $("#clientMsg").innerHTML = `<p class="muted" aria-busy="true">Preparing draft and running checks…</p>`;
      try {
        const result = await api(`/clients/${encodeURIComponent(ref)}/drafts`, { method: "POST" });
        if (result.safety_flag) { $("#clientMsg").innerHTML = `<div class="notice notice-danger" role="alert">${esc(result.message)}</div>`; $("#draftBtn").disabled = false; return; }
        location.hash = "#/coach/draft/" + result.draft_id;
      } catch (error) { $("#clientMsg").innerHTML = errorBox(error); $("#draftBtn").disabled = false; }
    });
  } catch (error) { render(`<p><a href="#/coach">← My team</a></p>` + errorBox(error)); }
}
async function coachDrafts() {
  render(loading());
  try {
    const drafts = (await api("/drafts")).drafts;
    render(`<div class="page-head"><div><h1>Review queue</h1><p class="muted">Oldest first. Nothing reaches a client until you approve and share it yourself.</p></div></div>
      <section class="panel">${drafts.length ? `<table class="stackable"><thead><tr><th>Client</th><th>Prepared</th><th>State</th></tr></thead><tbody>
      ${drafts.map((d) => `<tr class="clickable" tabindex="0" data-id="${esc(d.id)}"><td data-label="Client">${esc(d.client_name)}</td><td data-label="Prepared">${esc(fmtTime(d.created_at))}</td>
      <td data-label="State"><span class="tag ${d.state === "approved" ? "tag-ok" : "tag-warn"}">${esc(d.state.replace("_", " "))}</span></td></tr>`).join("")}</tbody></table>`
        : `<div class="empty">No drafts waiting. Open a client and choose “Prepare draft”.</div>`}</section>`);
    document.querySelectorAll("tr[data-id]").forEach((tr) => {
      const open = () => { location.hash = "#/coach/draft/" + tr.dataset.id; };
      tr.addEventListener("click", open); tr.addEventListener("keydown", (e) => { if (e.key === "Enter") open(); });
    });
  } catch (error) { render(errorBox(error)); }
}
async function coachDraft(id) {
  render(loading());
  try {
    const d = await api(`/drafts/${encodeURIComponent(id)}`);
    if (!d.draft) { render(`<p><a href="#/coach/drafts">← Review queue</a></p><section class="panel"><h1>${esc(d.message)}</h1><p class="muted">This draft's content is no longer available.</p></section>`); return; }
    const content = d.edited || d.draft;
    const ev = d.evidence || {};
    const chips = (ids) => ids.map((sid) => {
      const r = ev[sid];
      return r ? `<details class="small" style="display:inline-block;margin-right:6px"><summary class="chip">${esc(FIELD_LABELS[r.field])} · ${esc(r.local_date)}</summary>
        <span class="muted">${esc(FIELD_LABELS[r.field])}: ${esc(r.value)} ${esc(r.unit)} · recorded ${esc(r.local_date)} · self-reported · ${esc(sid)}</span></details>` : `<span class="chip">${esc(sid)}</span>`;
    }).join("");
    const statementList = (items) => items.length ? `<ul>${items.map((s) => `<li>${esc(s.text)}<div>${chips(s.source_ids)}</div></li>`).join("")}</ul>` : `<p class="muted small">None.</p>`;
    const editable = ["pending_review", "edited"].includes(d.state);
    const v = d.verification || {};
    render(`<p><a href="#/coach/drafts">← Review queue</a> · <a href="#/coach/client/${encodeURIComponent(d.client_ref)}">Open client</a></p>
      <div class="page-head"><div><h1>Draft for review</h1><p class="muted small">${esc(d.client_ref)} · prepared ${esc(fmtTime(d.created_at))} · expires ${esc(fmtDate(d.expires_at))}</p></div>
      <span class="tag ${d.state === "approved" ? "tag-ok" : "tag-warn"}">${esc(d.state.replace("_", " "))}${d.edited ? " (edited)" : ""}</span></div>
      ${d.generator === "local_test" ? `<div class="notice notice-warn"><strong>Local test generator — not AI</strong>This draft was assembled by a fixed rule so you can try the review workflow. It is not a model output.</div>` : ""}
      <div class="notice notice-info"><strong>Missing and uncertain</strong>
        ${content.missing.length ? `<p>Missing: ${esc(content.missing.map((m) => FIELD_LABELS[m.field] || m.field).join(", "))}.</p>` : `<p>No shared fields were missing.</p>`}
        ${content.uncertainty.map((u) => `<div>• ${esc(u)}</div>`).join("")}</div>
      <div class="grid-2"><section class="panel"><h2>What the records show</h2>${statementList(content.observed)}
        <h2>Changes over time</h2>${statementList(content.changes)}
        <hr class="divider"><h2>Suggestions for you to consider (optional)</h2>
        ${content.habit_ideas.length ? `<ul>${content.habit_ideas.map((h) => `<li><strong>${esc(h.idea)}</strong><div class="small">${esc(h.reason)}</div><div>${chips(h.source_ids)}</div></li>`).join("")}</ul>` : `<p class="muted small">None.</p>`}
        <h2>Follow-up questions</h2>${content.follow_up_questions.length ? `<ul>${content.follow_up_questions.map((q) => `<li>${esc(q)}</li>`).join("")}</ul>` : `<p class="muted small">None.</p>`}</section>
      <section class="panel"><h2>Your decision</h2>
        <p class="small muted">Automated checks: ${esc(Object.entries(v).map(([k, val]) => k.replace(/_/g, " ") + ": " + val).join(" · "))}. These are automated and imperfect, not medical review.</p>
        ${editable ? `<form id="approveForm"><div class="check"><input type="checkbox" id="checked" required><label for="checked">I have checked this against the client's records.</label></div>
          <div class="row" style="margin-top:10px"><button class="btn btn-primary">Approve</button><button class="btn" type="button" id="editBtn">Edit text</button><button class="btn btn-danger" type="button" id="rejectBtn">Reject</button></div></form>` : ""}
        ${d.state === "approved" ? `<div class="notice notice-info"><strong>Ready to share</strong>There's no in-app messaging. Copy the text and send it through your usual channel.</div><button class="btn btn-primary" id="copyBtn">Copy text to share</button><div id="copyOut"></div>` : ""}
        <div id="draftMsg"></div></section></div>`);
    if (editable) {
      $("#approveForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        if (!$("#checked").checked) { $("#draftMsg").innerHTML = `<div class="notice notice-warn">Tick the box to confirm you've checked the draft.</div>`; return; }
        try { await api(`/drafts/${encodeURIComponent(id)}/approve`, { method: "POST", body: { checked_against_records: true } }); toast("Approved. Ready to share."); coachDraft(id); } catch (error) { $("#draftMsg").innerHTML = errorBox(error); }
      });
      $("#rejectBtn").addEventListener("click", async () => {
        if (!(await confirmDialog("Reject this draft?", "<p>It won't be shared and is deleted after the retention period.</p>", "Reject"))) return;
        try { await api(`/drafts/${encodeURIComponent(id)}/reject`, { method: "POST" }); toast("Draft rejected."); location.hash = "#/coach/drafts"; } catch (error) { toast(error.message); }
      });
      $("#editBtn").addEventListener("click", () => editDraft(id, content));
    }
    const copyBtn = $("#copyBtn");
    if (copyBtn) copyBtn.addEventListener("click", async () => {
      try {
        const { text } = await api(`/drafts/${encodeURIComponent(id)}/copy`, { method: "POST" });
        $("#copyOut").innerHTML = `<pre class="copy">${esc(text)}</pre>`;
        try { await navigator.clipboard.writeText(text); toast("Copied to clipboard."); } catch { toast("Select the text above to copy it."); }
      } catch (error) { toast(error.message); }
    });
  } catch (error) { render(`<p><a href="#/coach/drafts">← Review queue</a></p>` + errorBox(error)); }
}
function editDraft(id, content) {
  const block = (title, key, items, prop) => `<h3>${title}</h3>${items.map((item, i) => `<div class="field"><label class="sr-only" for="${key}${i}">${title} ${i + 1}</label>
    <textarea id="${key}${i}" data-key="${key}" data-i="${i}" data-prop="${prop}">${esc(prop ? item[prop] : item)}</textarea></div>`).join("") || `<p class="muted small">None.</p>`}`;
  render(`<p><a href="#/coach/draft/${encodeURIComponent(id)}">← Back to draft</a></p><h1>Edit draft</h1><p class="muted">Source links stay attached to each statement. The original is kept separately.</p>
    <form class="panel" id="editForm">${block("What the records show", "observed", content.observed, "text")}${block("Changes over time", "changes", content.changes, "text")}
    ${block("Suggestions", "habit_ideas", content.habit_ideas, "idea")}${block("Follow-up questions", "follow_up_questions", content.follow_up_questions, null)}
    <div id="editMsg"></div><div class="row"><button class="btn btn-primary">Save edits</button></div></form>`);
  $("#editForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const next = JSON.parse(JSON.stringify(content));
    e.target.querySelectorAll("textarea").forEach((t) => {
      const { key, i, prop } = t.dataset;
      if (prop) next[key][i][prop] = t.value.trim(); else next[key][i] = t.value.trim();
    });
    try { await api(`/drafts/${encodeURIComponent(id)}`, { method: "PUT", body: next }); toast("Edits saved."); location.hash = "#/coach/draft/" + id; }
    catch (error) { $("#editMsg").innerHTML = errorBox(error); }
  });
}
let reportBucket = "week";
function reportTable(report) {
  if (report.hidden) return `<div class="notice notice-info"><strong>Hidden to protect privacy</strong>${esc(report.reason)}</div>`;
  return `<p class="small muted">${esc(report.opted_in)} members opted in to group reports.</p><table class="stackable"><thead><tr><th>Period</th><th>Checked in at least once</th><th>Share</th></tr></thead><tbody>
    ${report.periods.map((p) => `<tr><td data-label="Period">${esc(p.period)}</td><td data-label="Checked in" class="num">${p.checked_in == null ? `<span class="muted">Fewer than ${report.min_group_size || 10} or hidden</span>` : esc(p.checked_in)}</td>
    <td data-label="Share">${p.share == null ? "—" : `<div class="bar" aria-hidden="true"><span style="width:${Number(p.share)}%"></span></div><span class="small">${esc(p.share)}%</span>`}</td></tr>`).join("")}</tbody></table>`;
}
function bucketPicker(onChange) {
  return `<div class="filters" role="group" aria-label="Period">${[["week", "Weekly"], ["month", "Monthly"], ["quarter", "Quarterly"]].map(([k, l]) => `<button class="btn" aria-pressed="${reportBucket === k}" data-bucket="${k}">${l}</button>`).join("")}</div>`;
}
function wireBuckets(fn) { document.querySelectorAll("[data-bucket]").forEach((b) => b.addEventListener("click", () => { reportBucket = b.dataset.bucket; fn(); })); }
async function coachReport() {
  render(loading());
  try {
    const r = await api(`/reports/team?bucket=${reportBucket}`);
    render(`<div class="page-head"><div><h1>Team summary</h1><p class="muted">Check-in participation for your team only. No individual is shown, and small counts are hidden.</p></div></div>
      ${bucketPicker()}<section class="panel">${reportTable({ ...r, min_group_size: r.min_group_size })}</section>`);
    wireBuckets(coachReport);
  } catch (error) { render(errorBox(error)); }
}

/* ── Admin views ───────────────────────────────────────────────────────── */
async function adminOverview() {
  render(loading());
  try {
    const o = await api("/admin/overview");
    const stat = (label, value, note) => `<section class="panel"><div class="muted small">${esc(label)}</div><div class="stat num">${value == null ? `<span class="small muted">Fewer than ${o.min_group_size}</span>` : esc(value)}</div>${note ? `<div class="small muted">${esc(note)}</div>` : ""}</section>`;
    render(`<div class="page-head"><div><h1>Overview</h1><p class="muted">${esc(o.note)}</p></div></div>
      <div class="grid">${stat("Active coaches", o.active_coaches)}${stat("Assigned clients", o.assigned_clients)}${stat("Unassigned clients", o.unassigned_clients)}${stat("Clients sharing with a coach", o.clients_sharing, "Hidden when under the minimum group size")}</div>
      <section class="panel"><h2>Coach capacity</h2><table class="stackable"><thead><tr><th>Coach</th><th>Assigned</th><th>Capacity</th><th>Load</th></tr></thead><tbody>
      ${o.capacity.map((c) => `<tr><td data-label="Coach">${esc(c.coach)}<div class="small muted">${esc(c.ref)}</div></td><td data-label="Assigned" class="num">${esc(c.assigned)}</td><td data-label="Capacity" class="num">${esc(c.capacity)}</td>
      <td data-label="Load"><div class="bar" aria-hidden="true"><span style="width:${Math.min(100, Math.round((100 * c.assigned) / c.capacity))}%"></span></div></td></tr>`).join("")}</tbody></table></section>`);
  } catch (error) { render(errorBox(error)); }
}
async function adminCoaches() {
  render(loading());
  try {
    const coaches = (await api("/admin/coaches")).coaches;
    render(`<div class="page-head"><div><h1>Coaches</h1><p class="muted">Coach accounts exist only by provisioning a verified account ID here.</p></div></div>
      <section class="panel"><table class="stackable"><thead><tr><th>Coach</th><th>Status</th><th>Service</th><th>Assigned / capacity</th><th><span class="sr-only">Actions</span></th></tr></thead><tbody>
      ${coaches.map((c) => `<tr><td data-label="Coach"><strong>${esc(c.public_name)}</strong> ${c.is_test ? `<span class="tag tag-test">Test</span>` : ""}<div class="small muted">${esc(c.ref)} · ${esc(c.qualification_summary || "No qualification summary")}</div></td>
        <td data-label="Status"><span class="tag ${c.status === "active" ? "tag-ok" : ""}">${esc(c.status)}</span></td><td data-label="Service">${esc(c.service_status.replace("_", " "))}</td>
        <td data-label="Assigned" class="num">${esc(c.assigned)} / ${esc(c.capacity)}</td>
        <td data-label="Actions">${c.status === "active" ? `<button class="btn btn-danger" data-deact="${esc(c.ref)}" data-name="${esc(c.public_name)}">Deactivate</button>` : ""}</td></tr>`).join("")}</tbody></table></section>
      <form class="panel" id="provForm"><h2>Provision a coach</h2><p class="small muted">Use the coach's verified sign-in account ID. Type it twice. New coaches start as “not staffed” until the owner approves a service.</p>
        <div class="fields"><div class="field"><label for="p_uid">Account ID</label><input id="p_uid" type="text" autocomplete="off" required></div>
        <div class="field"><label for="p_uid2">Account ID again</label><input id="p_uid2" type="text" autocomplete="off" required></div>
        <div class="field"><label for="p_name">Public name</label><input id="p_name" type="text" maxlength="80" required></div>
        <div class="field"><label for="p_cap">Capacity</label><input id="p_cap" type="number" min="1" max="500" value="25"></div></div>
        <div class="field"><label for="p_q">Qualification summary <span class="hint">shown to clients</span></label><input id="p_q" type="text" maxlength="280"></div>
        <div id="provMsg"></div><button class="btn btn-primary">Provision coach</button></form>`);
    $("#provForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await api("/admin/coaches", { method: "POST", body: { uid: $("#p_uid").value.trim(), uid_confirm: $("#p_uid2").value.trim(), public_name: $("#p_name").value.trim(), qualification_summary: $("#p_q").value.trim(), capacity: Number($("#p_cap").value || 25) } });
        toast("Coach provisioned."); adminCoaches();
      } catch (error) { $("#provMsg").innerHTML = errorBox(error); }
    });
    document.querySelectorAll("[data-deact]").forEach((b) => b.addEventListener("click", async () => {
      if (!(await confirmDialog(`Deactivate ${b.dataset.name}?`, "<p>They lose access immediately. Their clients move to the “needs a coach” list and their pending drafts are withdrawn.</p>", "Deactivate"))) return;
      try { const r = await api(`/admin/coaches/${encodeURIComponent(b.dataset.deact)}/deactivate`, { method: "POST", body: { confirm: true } }); toast(`Deactivated. ${r.clients_needing_coach} clients need a new coach.`); adminCoaches(); } catch (error) { toast(error.message); }
    }));
  } catch (error) { render(errorBox(error)); }
}
async function adminClients() {
  render(loading());
  try {
    const [clients, coaches] = await Promise.all([api("/admin/clients"), api("/admin/coaches")]);
    const active = coaches.coaches.filter((c) => c.status === "active");
    const options = active.map((c) => `<option value="${esc(c.ref)}">${esc(c.public_name)} (${c.assigned}/${c.capacity})</option>`).join("");
    render(`<div class="page-head"><div><h1>Clients & assignments</h1><p class="muted">Names and status only. Administrators can't open check-ins.</p></div></div>
      <section class="panel"><table class="stackable"><thead><tr><th>Client</th><th>Coach</th><th>Sharing</th><th>Assign</th></tr></thead><tbody>
      ${clients.clients.map((c) => `<tr><td data-label="Client"><strong>${esc(c.name)}</strong> ${c.is_test ? `<span class="tag tag-test">Test</span>` : ""}<div class="small muted">${esc(c.ref)}</div></td>
        <td data-label="Coach">${c.coach ? esc(c.coach) : `<span class="tag tag-warn">Unassigned</span>`}</td>
        <td data-label="Sharing">${c.sharing ? "Yes" : `<span class="muted">No</span>`}</td>
        <td data-label="Assign"><div class="row"><label class="sr-only" for="sel_${esc(c.ref)}">Coach for ${esc(c.name)}</label>
          <select id="sel_${esc(c.ref)}" style="max-width:220px"><option value="">Choose coach…</option>${options}</select>
          <button class="btn" data-assign="${esc(c.ref)}" data-name="${esc(c.name)}" data-current="${esc(c.coach || "")}">Assign</button>
          ${c.coach ? `<button class="btn btn-quiet" data-unassign="${esc(c.ref)}" data-name="${esc(c.name)}">Unassign</button>` : ""}</div></td></tr>`).join("")}</tbody></table></section>`);
    document.querySelectorAll("[data-assign]").forEach((b) => b.addEventListener("click", async () => {
      const select = document.getElementById("sel_" + b.dataset.assign);
      if (!select.value) { toast("Choose a coach first."); return; }
      const to = select.options[select.selectedIndex].text;
      const text = b.dataset.current ? `<p>Move ${esc(b.dataset.name)} from ${esc(b.dataset.current)} to ${esc(to)}? ${esc(b.dataset.current)} will lose access immediately.</p>` : `<p>Assign ${esc(b.dataset.name)} to ${esc(to)}? Assignment doesn't share any data; the client decides that.</p>`;
      if (!(await confirmDialog("Confirm assignment", text, "Assign"))) return;
      try { await api("/admin/assignments", { method: "PUT", body: { client_ref: b.dataset.assign, coach_ref: select.value, confirm: true } }); toast("Assignment saved."); adminClients(); } catch (error) { toast(error.message); }
    }));
    document.querySelectorAll("[data-unassign]").forEach((b) => b.addEventListener("click", async () => {
      if (!(await confirmDialog("Unassign client?", `<p>${esc(b.dataset.name)}'s coach will lose access immediately.</p>`, "Unassign"))) return;
      try { await api(`/admin/assignments/${encodeURIComponent(b.dataset.unassign)}`, { method: "DELETE" }); toast("Unassigned."); adminClients(); } catch (error) { toast(error.message); }
    }));
  } catch (error) { render(errorBox(error)); }
}
async function adminCohorts() {
  render(loading());
  try {
    const [cohorts, clients] = await Promise.all([api("/admin/cohorts"), api("/admin/clients")]);
    const options = clients.clients.map((c) => `<option value="${esc(c.ref)}">${esc(c.name)}</option>`).join("");
    render(`<div class="page-head"><div><h1>Cohorts</h1><p class="muted">Groups for participation reports. Members appear in reports only if they opted in, and only in groups of at least 10.</p></div></div>
      ${cohorts.cohorts.map((c) => `<section class="panel"><div class="row"><h2 style="margin:0">${esc(c.name)}</h2>${c.is_test ? `<span class="tag tag-test">Test</span>` : ""}<span class="tag">${c.members.length} members</span></div>
        <p class="small" style="margin-top:8px">${c.members.map((m) => esc(m.name)).join(", ") || `<span class="muted">No members.</span>`}</p>
        <div class="row"><label class="sr-only" for="add_${esc(c.id)}">Add member to ${esc(c.name)}</label><select id="add_${esc(c.id)}" style="max-width:260px"><option value="">Add a client…</option>${options}</select>
        <button class="btn" data-addto="${esc(c.id)}">Add</button></div></section>`).join("") || `<div class="empty">No cohorts yet.</div>`}
      <form class="panel" id="cohortForm"><h2>New cohort</h2><div class="row"><label class="sr-only" for="cname">Cohort name</label><input id="cname" type="text" maxlength="80" style="max-width:320px" placeholder="Cohort name"><button class="btn btn-primary">Create</button></div></form>`);
    document.querySelectorAll("[data-addto]").forEach((b) => b.addEventListener("click", async () => {
      const ref = document.getElementById("add_" + b.dataset.addto).value; if (!ref) return;
      try { await api(`/admin/cohorts/${b.dataset.addto}/members`, { method: "POST", body: { client_ref: ref } }); adminCohorts(); } catch (error) { toast(error.message); }
    }));
    $("#cohortForm").addEventListener("submit", async (e) => {
      e.preventDefault(); const name = $("#cname").value.trim(); if (!name) return;
      try { await api("/admin/cohorts", { method: "POST", body: { name } }); adminCohorts(); } catch (error) { toast(error.message); }
    });
  } catch (error) { render(errorBox(error)); }
}
async function adminReports() {
  render(loading());
  try {
    const r = await api(`/reports/program?bucket=${reportBucket}`);
    render(`<div class="page-head"><div><h1>Program reports</h1><p class="muted">${esc(r.rules)}</p></div>
      <a class="btn" id="csvBtn" href="#">Export CSV</a></div>${bucketPicker()}
      <div class="grid"><section class="panel"><div class="muted small">Follow-ups due</div><div class="stat num">${r.followups_due == null ? `<span class="small muted">Fewer than ${r.min_group_size}</span>` : esc(r.followups_due)}</div></section>
      <section class="panel"><div class="muted small">Median days from check-in to review</div><div class="stat num">${r.median_review_days == null ? `<span class="small muted">Not enough reviews to show</span>` : esc(r.median_review_days)}</div><div class="small muted">A service measure, not a ranking.</div></section>
      <section class="panel"><div class="muted small">Attendance</div><div class="stat small">${esc(r.attendance)}</div></section>
      <section class="panel"><div class="muted small">Member feedback</div><div class="stat small">${esc(r.member_feedback)}</div></section></div>
      ${r.cohorts.map((c) => `<section class="panel"><div class="row"><h2 style="margin:0">${esc(c.cohort)}</h2>${c.is_test ? `<span class="tag tag-test">Test</span>` : ""}</div>${reportTable({ ...c, min_group_size: r.min_group_size })}</section>`).join("")}`);
    wireBuckets(adminReports);
    $("#csvBtn").addEventListener("click", async (e) => {
      e.preventDefault();
      try {
        const response = await fetch(`${API}/reports/program.csv?bucket=${reportBucket}`, { headers: { Authorization: "Bearer " + state.token } });
        if (!response.ok) throw new Error("Export failed");
        const blob = new Blob([await response.text()], { type: "text/csv" });
        const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `program-report-${reportBucket}.csv`; a.click();
        toast("Exported. Small counts are hidden in the file too.");
      } catch (error) { toast(error.message); }
    });
  } catch (error) { render(errorBox(error)); }
}
async function adminIssues() {
  render(loading());
  try {
    const i = await api("/admin/issues");
    render(`<div class="page-head"><div><h1>Access issues</h1><p class="muted">Items that need an administrator's attention.</p></div></div>
      ${i.escalation_procedure_configured ? "" : `<div class="notice notice-warn"><strong>No escalation procedure configured</strong>Coaches who see a safety flag are told to contact the program administrator. Add an approved procedure before any real clients join.</div>`}
      <div class="grid"><section class="panel"><h2>Unresolved safety flags</h2>${i.unresolved_safety_flags.length ? `<ul>${i.unresolved_safety_flags.map((f) => `<li>${esc(f.client)} · ${esc(fmtTime(f.at))}</li>`).join("")}</ul>` : `<p class="muted">None.</p>`}<p class="small muted">The note itself isn't shown here.</p></section>
      <section class="panel"><h2>Clients needing a new coach</h2>${i.clients_needing_new_coach.length ? `<ul>${i.clients_needing_new_coach.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : `<p class="muted">None.</p>`}</section>
      <section class="panel"><h2>Consent on an outdated notice</h2><div class="stat num">${esc(i.consents_on_outdated_notice)}</div></section>
      <section class="panel"><h2>Drafts withdrawn (30 days)</h2><div class="stat num">${esc(i.drafts_withdrawn_last_30_days)}</div><p class="small muted">Withdrawn because a client changed consent or a coach was deactivated.</p></section></div>`);
  } catch (error) { render(errorBox(error)); }
}
let auditFilter = "";
async function adminAudit() {
  render(loading());
  try {
    const data = await api(`/audit?limit=100${auditFilter ? "&outcome=" + auditFilter : ""}`);
    render(`<div class="page-head"><div><h1>Audit log</h1><p class="muted">Every access decision, allowed or denied. No health values are stored here. Viewing this page is itself logged.</p></div></div>
      <div class="filters" role="group" aria-label="Outcome">${[["", "All"], ["allowed", "Allowed"], ["denied", "Denied"]].map(([k, l]) => `<button class="btn" aria-pressed="${auditFilter === k}" data-out="${k}">${l}</button>`).join("")}</div>
      <section class="panel"><table class="stackable"><thead><tr><th>When</th><th>Who</th><th>Action</th><th>Subject</th><th>Outcome</th></tr></thead><tbody>
      ${data.events.map((e) => `<tr><td data-label="When" class="small">${esc(fmtTime(e.at))}</td><td data-label="Who" class="small">${esc(e.actor)}<div class="muted">${esc(e.actor_role)}</div></td>
      <td data-label="Action"><code>${esc(e.action)}</code>${e.detail && Object.keys(e.detail).length ? `<div class="small muted">${esc(JSON.stringify(e.detail))}</div>` : ""}</td>
      <td data-label="Subject" class="small">${esc(e.subject || "—")}</td><td data-label="Outcome"><span class="tag ${e.outcome === "denied" ? "tag-danger" : "tag-ok"}">${esc(e.outcome)}</span></td></tr>`).join("")}</tbody></table></section>`);
    document.querySelectorAll("[data-out]").forEach((b) => b.addEventListener("click", () => { auditFilter = b.dataset.out; adminAudit(); }));
  } catch (error) { render(errorBox(error)); }
}
async function adminSettings() {
  render(loading());
  try {
    const s = await api("/admin/settings");
    const d = s.defaults;
    render(`<div class="page-head"><div><h1>Settings</h1><p class="muted">Owner decisions in effect on this server.</p></div></div>
      <form class="panel" id="cadForm"><h2>Review cadence</h2><label for="cad">Days between coach reviews <span class="hint">shown to clients with a coach</span></label>
        <div class="row"><input id="cad" type="number" min="1" max="90" value="${esc(s.followup_days)}" style="max-width:120px"><button class="btn btn-primary">Save</button></div><div id="cadMsg"></div></form>
      <section class="panel"><h2>Service terms and escalation contacts</h2><p class="muted">${esc(s.service_terms.note)}</p>
        <div class="field"><label for="st">Response target</label><input id="st" type="text" disabled placeholder="Requires owner approval"></div></section>
      <section class="panel"><h2>Defaults (D1–D13)</h2><table class="stackable"><tbody>${Object.entries(d).map(([k, v]) => `<tr><td data-label="Setting"><code>${esc(k)}</code></td><td data-label="Value">${esc(v)}</td></tr>`).join("")}</tbody></table></section>`);
    $("#cadForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      try { const r = await api("/admin/settings", { method: "PUT", body: { followup_days: Number($("#cad").value) } }); $("#cadMsg").innerHTML = `<div class="notice notice-info">${esc(r.notice)}</div>`; } catch (error) { $("#cadMsg").innerHTML = errorBox(error); }
    });
  } catch (error) { render(errorBox(error)); }
}

/* ── Plans (public) ────────────────────────────────────────────────────── */
async function plansPage() {
  render(loading());
  try {
    const config = await api("/api/v1/config");
    const stripe = await api("/api/v1/stripe/status");
    render(`<div class="page-head"><div><h1>Aayu Wellness</h1><p class="muted">A calmer way to build everyday wellbeing.</p></div>${state.me ? "" : '<a class="btn" href="#/">Back to Today</a>'}</div>
      <p class="muted">All tracking, history, goals, corrections, export and deletion are free forever.</p>
      <section class="panel"><div class="row"><h2>Go further with Aayu Plus</h2><span class="tag tag-warn">Stripe Sandbox</span></div>
      <p>For busy professionals, wherever work takes you. Keep your daily tracking free; add flexible meal ideas, movement sessions, meditation scripts and daily reflections with Plus.</p>
      <p><strong>₹999 INR per month, recurring.</strong> Test payments only. Pro and Max remain unavailable until human-coach services are staffed. AI and voice depend on connected providers and your plan allowance.</p>
      <label class="row small"><input id="stripeConsent" type="checkbox" ${stripe.ready && state.me?.role === "client" ? "" : "disabled"}> I agree to the recurring Sandbox subscription. I will use a Stripe test card, not a real card.</label>
      <div class="row"><button class="btn btn-primary" id="stripeBuy" ${stripe.ready && state.me?.role === "client" ? "" : "disabled"}>Subscribe with Stripe</button><button class="btn" id="stripeCancel" disabled>Stop Stripe renewal</button><button class="btn" id="stripePortal" disabled>Manage billing</button></div>
      <p id="stripeSummary" class="small muted" aria-live="polite"></p>
      <div id="stripeMessage" aria-live="polite">${!stripe.ready ? '<p class="muted">Stripe Sandbox setup is incomplete. Checkout is disabled; no payment can be taken.</p>' : !state.me ? '<p class="muted">Checkout is unavailable in the public preview. No payment can be taken.</p>' : ''}</div></section>
      <div class="plans">${config.plans.map((p) => `<section class="panel plan"><h2>${esc(p.name)}</h2>
        <span class="tag ${p.id === "free" ? "tag-ok" : p.available || (p.id === "plus" && stripe.ready) ? "tag-warn" : ""}">${esc(p.id === "plus" && stripe.ready ? "Stripe test checkout available" : p.id === "plus" && config.razorpay_checkout ? "Razorpay test checkout available" : p.comparison.status)}</span>
        <div class="price">${esc(p.id === "plus" && stripe.ready ? "₹999 per month · Sandbox" : p.price_label)}</div>
        <dl><dt>What you get</dt><dd>${esc(p.comparison.what_you_get)}</dd><dt>AI and voice</dt><dd>${esc(p.comparison.ai_voice)}</dd>
        <dt>Human involvement</dt><dd>${esc(p.comparison.human)}</dd><dt>Review frequency</dt><dd>${esc(p.comparison.review_frequency)}</dd>
        <dt>Privacy</dt><dd>${esc(p.comparison.privacy)}</dd></dl>
        ${p.id === "plus" ? `<label class="row small"><input id="recurringConsent" type="checkbox" ${config.razorpay_checkout && state.me?.role === "client" && !state.me?.is_test ? "" : "disabled"}> I understand this is a recurring ₹999/month test subscription and will use the test payment method. The live service is not enabled.</label>
          <button class="btn btn-primary" id="buyPlus" ${config.razorpay_checkout && state.me?.role === "client" && !state.me?.is_test ? "" : "disabled"}>Continue with Razorpay test checkout</button>
          <p class="small muted">${config.razorpay_checkout ? (state.me?.role === "client" && !state.me?.is_test ? "Test mode only. No live payment will be taken." : "Checkout is unavailable in the public preview.") : "Razorpay test checkout is disabled until test credentials, a test plan, account storage, and owner-approved limits are configured."}</p><div id="billingMessage" aria-live="polite"></div>` : ""}</section>`).join("")}</div>
      <section class="panel"><h2>Billing and cancellation</h2><p>Stripe Sandbox checkout is ${stripe.ready ? "configured for test transactions" : "disabled"}; Razorpay test checkout is ${config.razorpay_checkout ? "configured" : "disabled"}. Neither provider takes live payments here. Paid access is granted only after the server verifies a completed payment, and renewal is tracked through signed provider webhooks.
        Pro and Max are planned human services and cannot be bought until coaches are staffed and the service is defined. Stop a Stripe renewal above; paid access continues until the current period ends.</p>
        <p class="small muted">No clinical oversight is offered on any plan. Wellness guidance is not a substitute for medical care.</p></section>`);
    if (config.razorpay_checkout && state.me?.role === "client" && !state.me?.is_test) {
      $("#buyPlus").disabled = true;
      $("#recurringConsent").addEventListener("change", (e) => { $("#buyPlus").disabled = !e.target.checked; });
      $("#buyPlus").addEventListener("click", () => startRazorpayCheckout(config));
    }
    $("#stripeConsent").addEventListener("change", (e) => { $("#stripeBuy").disabled = !e.target.checked; });
    $("#stripeBuy").addEventListener("click", async () => {
      $("#stripeBuy").disabled = true;
      try {
        let idem = storeGet("stripeCheckoutKey");
        if (!idem) { idem = crypto.randomUUID(); storeSet("stripeCheckoutKey", idem); }
        const checkout = await api("/api/v1/stripe/checkout", {method: "POST", body: {plan_id: "plus", idempotency_key: idem, consent: true}});
        const url = new URL(checkout.url);
        if (checkout.environment !== "test" || url.protocol !== "https:" || url.hostname !== "checkout.stripe.com") throw new Error("Untrusted checkout address");
        location.assign(url.href);
      } catch (error) { $("#stripeMessage").innerHTML = errorBox(error); $("#stripeBuy").disabled = false; }
    });
    $("#stripeCancel").addEventListener("click", async () => {
      if (!await confirmDialog("Stop renewal?", "Keep Plus until the paid period ends. Free tracking and records remain available.", "Stop renewal")) return;
      try { const result = await api("/api/v1/stripe/cancel", {method: "POST"}); $("#stripeMessage").textContent = result.notice; }
      catch (error) { $("#stripeMessage").innerHTML = errorBox(error); }
    });
    $("#stripePortal").addEventListener("click", async () => {
      $("#stripePortal").disabled = true;
      try {
        const result = await api("/api/v1/stripe/portal", {method: "POST"});
        const url = new URL(result.url);
        if (result.environment !== "test" || url.protocol !== "https:" || url.hostname !== "billing.stripe.com") throw new Error("Untrusted billing address");
        location.assign(url.href);
      } catch (error) { $("#stripeMessage").innerHTML = errorBox(error); $("#stripePortal").disabled = false; }
    });
    if (stripe.ready && state.me?.role === "client") {
      try {
        const bill = await api("/api/v1/stripe/billing");
        $("#stripeSummary").textContent = `${bill.status} · ${bill.active ? "Plus access" : "Free access"} · Paid through ${new Date(bill.paid_until * 1000).toLocaleDateString()}${bill.cancel_at_period_end ? " · Renewal stopped" : ""}`;
        $("#stripeCancel").disabled = bill.cancel_at_period_end || !bill.active;
        $("#stripePortal").disabled = !bill.portal_available;
        if (bill.active) { $("#stripeConsent").disabled = true; $("#stripeBuy").disabled = true; }
      } catch (error) { $("#stripeSummary").textContent = error.status === 404 ? "No Stripe subscription on this account." : "Billing status could not be refreshed. No access changes were made."; }
    }
    const params = new URLSearchParams(location.search);
    if (params.has("stripe_cancelled")) $("#stripeMessage").textContent = "Checkout closed. No paid access was activated. You can resume checkout or keep tracking free.";
    if (params.has("stripe_session") && state.me) {
      try {
        const result = await api(`/api/v1/stripe/sessions/${encodeURIComponent(params.get("stripe_session"))}/reconcile`, {method: "POST"});
        $("#stripeMessage").textContent = result.active ? "Payment verified by Stripe. Aayu Plus is active on your account." : "Payment is not yet confirmed. Premium access remains locked. Refresh to check again.";
        if (result.active || result.status === "expired") storeSet("stripeCheckoutKey", null);
      } catch (error) { $("#stripeMessage").innerHTML = errorBox(error); }
    }
  } catch (error) { render(errorBox(error)); }
}

async function startRazorpayCheckout(config) {
  const target = $("#billingMessage");
  const button = $("#buyPlus"); button.disabled = true;
  target.innerHTML = `<p class="muted" aria-busy="true">Creating a Razorpay test subscription…</p>`;
  try {
    const idem = crypto.randomUUID().replaceAll("-", "");
    const checkout = await api("/api/v1/razorpay/subscriptions", { method: "POST", body: { plan_id: "plus", idempotency_key: idem, consent: true } });
    if (checkout.environment !== "test" || checkout.key_id !== config.razorpay_key_id) throw new Error("Checkout environment could not be confirmed.");
    const script = document.createElement("script"); script.src = "https://checkout.razorpay.com/v1/checkout.js";
    script.onload = () => {
      const modal = new Razorpay({ key: checkout.key_id, subscription_id: checkout.subscription_id,
        name: "Holistic Wellness", description: "Aayu Plus · ₹999/month · test mode",
        handler: async (response) => {
          try {
            const verified = await api(`/api/v1/razorpay/subscriptions/${encodeURIComponent(checkout.order_id)}/verify`, {
              method: "POST", body: { subscription_id: response.razorpay_subscription_id,
                payment_id: response.razorpay_payment_id, signature: response.razorpay_signature }
            });
            target.innerHTML = `<div class="notice notice-info"><strong>Checkout response verified</strong>${esc(verified.message)} Paid features stay locked until the signed charge event arrives.</div>`;
          } catch (error) { target.innerHTML = errorBox(error); }
          button.disabled = false;
        }, modal: { ondismiss: () => { target.innerHTML = `<p class="muted">Checkout closed. No paid access was activated.</p>`; button.disabled = false; } },
        theme: { color: "#1A6B61" } });
      modal.on("payment.failed", () => { target.innerHTML = `<div class="notice notice-danger" role="alert"><strong>Test payment did not complete</strong>No paid access was activated. You can try again later.</div>`; button.disabled = false; });
      modal.open();
    };
    script.onerror = () => { target.innerHTML = `<div class="notice notice-danger">Razorpay Checkout could not be loaded. No payment was started.</div>`; button.disabled = false; };
    document.head.appendChild(script);
  } catch (error) { target.innerHTML = errorBox(error); button.disabled = false; }
}

/* ── Router and start-up ───────────────────────────────────────────────── */
async function route() {
  const hash = location.hash || "#/";
  const parts = hash.slice(2).split("/");
  markNav();
  if (parts[0] === "signin") { location.hash = "#/"; return; }
  if (parts[0] === "plans") return plansPage();
  if (!state.me) {
    document.querySelectorAll("#publicNav a").forEach(link => {
      if (link.getAttribute("href") === (parts[0] === "today" ? "#/today" : "#/"))
        link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    });
    return parts[0] === "today" ? publicToday() : publicDirectoryPage();
  }
  const role = state.me.role;
  const home = { client: "#/client", coach: "#/coach", admin: "#/admin" }[role];
  if (parts[0] === "" || parts[0] !== role) { if (parts[0] === "") { location.hash = home; return; } }
  const sub = parts[1] || "";
  const views = {
    client: { "": clientHome, plan: clientPlan, checkin: () => clientCheckin(parts[2] ? decodeURIComponent(parts[2]) : null), history: clientHistory, sharing: clientSharing, access: clientAccess, delete: clientDelete, chess: () => chessPage(parts[2]), coaches: marketplaceClientPage, momentum: momentumPage },
    coach: { "": coachTeam, client: () => coachClient(decodeURIComponent(parts[2] || "")), drafts: coachDrafts, draft: () => coachDraft(parts[2] || ""), report: coachReport, chess: () => chessPage(parts[2]), marketplace: marketplaceCoachPage, leadership: leadershipPage },
    admin: { "": adminOverview, coaches: adminCoaches, clients: adminClients, cohorts: adminCohorts, reports: adminReports, issues: adminIssues, audit: adminAudit, settings: adminSettings },
  };
  if (parts[0] !== role) { render(`<div class="notice notice-danger"><strong>Not available to your account</strong>This page is for a different role.</div><p><a href="${home}">Go to your workspace</a></p>`); return; }
  const view = views[role][sub];
  if (!view) { render(`<p>Page not found. <a href="${home}">Go to your workspace</a></p>`); return; }
  await view();
  $("#main").focus({ preventScroll: true });
}
async function boot(fromSignIn = false) {
  state.token = state.token || storeGet("hw_token");
  state.me = null; state.home = null;
  if (state.token) {
    try { state.me = await api("/me"); } catch (error) {
      state.token = null; storeSet("hw_token", null);
      if (error.status !== 401) toast(error.message);
    }
  }
  $("#signOut").hidden = !state.me;
  $("#publicNav").hidden = !!state.me;
  document.body.classList.toggle("is-public", !state.me);
  $("#testTag").hidden = !(state.token && state.token.startsWith("test:"));
  $("#who").textContent = state.me ? { client: "Client", coach: "Coach", admin: "Administrator" }[state.me.role] : "";
  $("#googleBtn").hidden = !!state.me || !googleAuth;
  buildNav();
  if (fromSignIn && state.me) location.hash = { client: "#/client", coach: "#/coach", admin: "#/admin" }[state.me.role];
  await route();
  if (!googleAuthPromise) void setupGoogleAuth();
}
window.addEventListener("hashchange", route);
boot();
