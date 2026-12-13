"use strict";

function progressRows(items) {
  return items.map(item => `<div class="progress-row"><div><strong>${esc(item.label)}</strong><progress value="${Math.min(item.current, item.target)}" max="${item.target}" aria-label="${esc(item.label)}"></progress></div><span class="small muted">${item.current} / ${item.target}</span></div>`).join("");
}

async function momentumPage() {
  render(loading());
  try {
    const [me, board] = await Promise.all([
      api("/engagement/me"), api("/engagement/leaderboard")]);
    render(`<div class="page-head"><div><h1>My momentum</h1><p class="muted">Week of ${esc(me.week_start_utc)} · UTC</p></div><a class="btn" href="#/client/checkin">New check-in</a></div>
      <section class="panel"><h2>This week's progress</h2><p><strong>${me.points} points</strong> · Weekly goals reset without penalties.</p>
      ${progressRows(me.goals)}<p class="small muted">Points count activity, never health values or purchases. One check-in per day and two guided practices count toward the weekly total.</p></section>
      <section class="panel"><h2>This week's recognition</h2><div class="badge-row">${me.badges.map(b => `<span class="tag ${b.earned ? "tag-ok" : ""}">${esc(b.label)}${b.earned ? " · earned" : ""}</span>`).join("")}</div></section>
      <section class="panel"><h2>Community board</h2><p class="small muted">Optional. Only aliases and weekly points appear. The board stays hidden until five non-test members opt in.${state.me.is_test ? " Test accounts do not appear on the board." : ""}</p>
      <form id="engagementPreference" class="stack"><label class="row"><input type="checkbox" name="opt_in" ${me.leaderboard_opt_in ? "checked" : ""}> Show my alias on the board</label>
      <label>Board alias<input type="text" name="alias" minlength="3" maxlength="24" pattern="[A-Za-z0-9 _-]{3,24}" value="${esc(me.alias || "")}" placeholder="Choose a nickname"></label>
      <button class="btn btn-primary">Save preference</button></form><hr class="divider">
      ${board.available ? `<table class="stackable"><thead><tr><th>Rank</th><th>Alias</th><th>Points</th></tr></thead><tbody>${board.leaders.map((leader, i) => `<tr><td data-label="Rank">${i + 1}</td><td data-label="Alias">${esc(leader.alias)}</td><td data-label="Points">${leader.points}</td></tr>`).join("")}</tbody></table>` : `<p class="muted">The board opens at five opted-in members. ${board.participants} currently opted in.</p>`}</section>`);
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
    render(`<div class="page-head"><div><h1>My leadership</h1><p class="muted">Week of ${esc(me.week_start_utc)} · UTC</p></div><a class="btn" href="#/coach">My team</a></div>
      <section class="panel"><h2>Coaching this week</h2><div class="kv"><div><strong>${me.clients_reviewed}</strong><br><span class="small muted">Clients reviewed</span></div><div><strong>${me.practice_reviews}</strong><br><span class="small muted">Chess practices reviewed</span></div><div><strong>${me.enquiries_answered}</strong><br><span class="small muted">Session enquiries answered</span></div></div></section>
      <section class="panel"><h2>Leadership milestones</h2>${progressRows(me.milestones)}<div class="badge-row">${me.milestones.filter(m => m.earned).map(m => `<span class="tag tag-ok">${esc(m.label)} · earned</span>`).join("") || '<span class="small muted">Your first milestone is ahead.</span>'}</div></section>
      <p class="small muted">Personal recognition only. There are no public coach rankings or health-outcome scores.</p>`);
  } catch (error) { render(errorBox(error)); }
}
