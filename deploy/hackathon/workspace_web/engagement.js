"use strict";

function progressRows(items) {
  return items.map(item => `<div class="progress-row"><div class="progress-label"><strong>${esc(item.label)}</strong><span class="small muted">${item.current} / ${item.target}</span></div><progress value="${Math.min(item.current, item.target)}" max="${item.target}" aria-label="${esc(item.label)}"></progress></div>`).join("");
}

async function momentumPage() {
  render(loading());
  try {
    const [me, board] = await Promise.all([
      api("/engagement/me"), api("/engagement/leaderboard")]);
    render(`<div class="page-head dashboard-head"><div><span class="eyebrow">Your week · ${esc(me.week_start_utc)} UTC</span><h1>My momentum</h1><p class="muted">Every small step counts. A new week starts fresh.</p></div><a class="btn btn-primary" href="#/client/checkin">New check-in</a></div>
      <div class="engagement-layout"><div><section class="panel progress-panel"><div class="section-heading"><span class="eyebrow">Weekly activity</span><h2>Your progress</h2></div><div class="points-total"><strong>${me.points}</strong><span>points this week</span></div>
      ${progressRows(me.goals)}<p class="small muted">Points count activity, never health values or purchases. One check-in per day and two guided practices count toward the weekly total. Goals reset without penalties.</p></section>
      <section class="panel"><h2>Community board</h2><p class="small muted">Optional. Only aliases and weekly points appear. The board stays hidden until five non-test members opt in.${state.me.is_test ? " Test accounts do not appear on the board." : ""}</p>
      <form id="engagementPreference" class="stack"><label class="row"><input type="checkbox" name="opt_in" ${me.leaderboard_opt_in ? "checked" : ""}> Show my alias on the board</label>
      <label>Board alias<input type="text" name="alias" minlength="3" maxlength="24" pattern="[A-Za-z0-9 _-]{3,24}" value="${esc(me.alias || "")}" placeholder="Choose a nickname"></label>
      <button class="btn btn-primary">Save preference</button></form><hr class="divider">
      ${board.available ? `<table class="stackable"><thead><tr><th>Rank</th><th>Alias</th><th>Points</th></tr></thead><tbody>${board.leaders.map((leader, i) => `<tr><td data-label="Rank">${i + 1}</td><td data-label="Alias">${esc(leader.alias)}</td><td data-label="Points">${leader.points}</td></tr>`).join("")}</tbody></table>` : `<p class="muted">The board opens at five opted-in members. ${board.participants} currently opted in.</p>`}</section></div>
      <aside class="panel recognition-panel"><span class="eyebrow">Recognition</span><h2>This week's milestones</h2><div class="milestone-list">${me.badges.map(b => `<div class="milestone ${b.earned ? "is-earned" : ""}"><span class="milestone-mark" aria-hidden="true">${b.earned ? "✓" : "○"}</span><span>${esc(b.label)}</span><span class="small muted">${b.earned ? "Earned" : "In progress"}</span></div>`).join("")}</div></aside></div>`);
    $("#engagementPreference").addEventListener("submit", async event => {
      event.preventDefault(); const form = event.currentTarget;
      const button = $("button", form); button.disabled = true;
      try {
        const optIn = form.elements.namedItem("opt_in").checked;
        await api("/engagement/preferences", { method: "PUT", body: {
          opt_in: optIn, alias: optIn ? form.elements.namedItem("alias").value : null } });
        toast("Board preference saved."); await momentumPage();
      } catch (error) { toast(error.message); button.disabled = false; }
    });
  } catch (error) { render(errorBox(error)); }
}

async function leadershipPage() {
  render(loading());
  try {
    const me = await api("/engagement/me");
    render(`<div class="page-head dashboard-head"><div><span class="eyebrow">Your impact · ${esc(me.week_start_utc)} UTC</span><h1>My leadership</h1><p class="muted">Recognition for showing up for your clients.</p></div><a class="btn" href="#/coach">My team</a></div>
      <div class="dashboard-summary" aria-label="Coaching this week"><div><span>Clients reviewed</span><strong>${me.clients_reviewed}</strong><small>This week</small></div><div><span>Chess practices</span><strong>${me.practice_reviews}</strong><small>Reviewed</small></div><div><span>Enquiries</span><strong>${me.enquiries_answered}</strong><small>Answered</small></div></div>
      <section class="panel progress-panel"><div class="section-heading"><span class="eyebrow">Coaching this week</span><h2>Leadership milestones</h2></div>${progressRows(me.milestones)}<div class="badge-row">${me.milestones.filter(m => m.earned).map(m => `<span class="tag tag-ok">${esc(m.label)} · earned</span>`).join("") || '<span class="small muted">Your first milestone is ahead.</span>'}</div></section>
      <p class="small muted">Personal recognition only. There are no public coach rankings or health-outcome scores.</p>`);
  } catch (error) { render(errorBox(error)); }
}
