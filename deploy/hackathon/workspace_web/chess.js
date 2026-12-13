"use strict";

const CHESS_PIECES = { K: "♔", Q: "♕", R: "♖", B: "♗", N: "♘", P: "♙",
  k: "♚", q: "♛", r: "♜", b: "♝", n: "♞", p: "♟" };

function chessBoard(fen) {
  const ranks = fen.split(" ")[0].split("/");
  return `<div class="chess-board" role="img" aria-label="Chess position before selected move">${ranks.map((rank, r) => {
    let files = "";
    for (const piece of rank) files += /[1-8]/.test(piece) ? " ".repeat(Number(piece)) : piece;
    return [...files].map((piece, c) => `<span class="chess-square ${(r + c) % 2 ? "dark" : "light"}" aria-label="${piece === " " ? "empty" : esc(piece)}">${CHESS_PIECES[piece] || ""}</span>`).join("");
  }).join("")}</div>`;
}

function chessMoment(game, moment, coach) {
  const move = game.moves[moment.ply - 1];
  const label = `${move.move_number}${move.side === "White" ? "." : "..."}${move.san}`;
  let action = "";
  if (!coach && !moment.feedback) {
    action = `<form data-chess-action="reasoning" data-moment="${moment.id}" class="stack"><label>Your reasoning<textarea name="reasoning" maxlength="1200" required placeholder="What were you trying to achieve? What alternatives did you consider?">${esc(moment.reasoning || "")}</textarea></label><button class="btn btn-primary">Save reasoning</button></form>`;
  } else if (coach && moment.reasoning) {
    action = moment.feedback
      ? `<p><strong>Coach feedback</strong><br>${esc(moment.feedback)}</p>`
      : `<form data-chess-action="feedback" data-moment="${moment.id}" class="stack"><label>Coach feedback<textarea name="feedback" maxlength="1200" required></textarea></label><label>Practice task<textarea name="practice_question" maxlength="500" required placeholder="At this position, what would you consider next and why?"></textarea></label><button class="btn btn-primary">Send feedback and practice</button></form>`;
  }
  if (!coach && moment.feedback) {
    action += `<p><strong>Coach feedback</strong><br>${esc(moment.feedback)}</p>`;
    action += moment.practice_feedback
      ? `<p><strong>Practice review</strong><br>${esc(moment.practice_feedback)}</p>`
      : `<form data-chess-action="practice" data-moment="${moment.id}" class="stack"><label>${esc(moment.practice_question)}<textarea name="answer" maxlength="1200" required>${esc(moment.practice_answer || "")}</textarea></label><button class="btn btn-primary">Save practice answer</button></form>`;
  }
  if (coach && moment.practice_question) {
    action += `<p><strong>Practice task</strong><br>${esc(moment.practice_question)}</p>`;
    action += moment.practice_answer
      ? (moment.practice_feedback
        ? `<p><strong>Student answer</strong><br>${esc(moment.practice_answer)}</p><p><strong>Review</strong><br>${esc(moment.practice_feedback)}</p>`
        : `<p><strong>Student answer</strong><br>${esc(moment.practice_answer)}</p><form data-chess-action="practice-review" data-moment="${moment.id}" class="stack"><label>Practice review<textarea name="feedback" maxlength="1200" required></textarea></label><button class="btn btn-primary">Complete review</button></form>`)
      : `<p class="muted">Waiting for the student's practice answer.</p>`;
  }
  return `<div class="chess-moment"><h3>Move ${esc(label)}</h3><p>${esc(moment.question)}</p>${moment.reasoning ? `<p><strong>Student reasoning</strong><br>${esc(moment.reasoning)}</p>` : coach ? '<p class="muted">Waiting for the student to explain the move.</p>' : ""}${action}</div>`;
}

async function chessPage(gameId) {
  const coach = state.me.role === "coach";
  const base = `#/` + state.me.role + `/chess`;
  render(loading());
  try {
    const { games } = await api("/chess/games");
    const game = gameId ? await api(`/chess/games/${encodeURIComponent(gameId)}`) : null;
    const header = `<div class="page-head"><div><span class="eyebrow">Learn through practice</span><h1>Sports video coach</h1><p class="muted">Get a few timestamped observations and drills from your practice clip.</p></div>${game ? `<a class="btn" href="${base}">All games</a>` : ""}</div>`;
    if (!game) {
      render(header + (!coach ? `<section class="panel video-coach-panel"><h2>Review a practice clip</h2><p class="muted">For tennis, football, basketball, running, gym, cricket, or chess. Clips up to 15 minutes; MP4, MOV, or WebM up to 20 MB. Requires Aayu Plus.</p><form id="sportsVideoForm" class="stack"><div class="fields"><label>Activity<select name="sport">${["tennis","football","basketball","running","gym","cricket","chess","other"].map(s => `<option value="${s}">${s[0].toUpperCase()+s.slice(1)}</option>`).join("")}</select></label><label>What are you practicing?<input type="text" name="goal" maxlength="300" placeholder="Optional focus, e.g. serve consistency"></label></div><label>Practice video<input type="file" name="video" accept="video/mp4,video/quicktime,video/webm" required></label><label class="row"><input type="checkbox" name="consent" required> I agree to send this clip to Gemini for analysis.</label><p class="small muted">Your clip is processed for this response and removed from the app after analysis. AI feedback can be wrong; observations are marked when uncertain. No injury diagnosis or engine-verified chess evaluation.</p><button class="btn btn-primary">Analyze practice clip</button></form><div id="sportsVideoResult" aria-live="polite"></div></section><section class="panel"><h2>Import a chess game</h2><form id="chessImport" class="stack"><label>PGN<textarea name="pgn" required maxlength="50000" placeholder="Paste one complete PGN game here"></textarea></label><label>Follow-up to a previous game<select name="previous_game_id"><option value="">First game or new focus</option>${games.map(g => `<option value="${g.id}">${esc(g.title)} · ${fmtDate(g.created_at)}</option>`).join("")}</select></label><p class="small muted">Your game stays private until you share it. Move positions are validated; no engine evaluation is shown.</p><button class="btn btn-primary">Import game</button></form></section>` : '<p class="muted">Only games explicitly shared by assigned students appear here.</p>') +
        `<section class="panel"><h2>${coach ? "Shared games" : "My games"}</h2>${games.length ? `<table class="stackable"><thead><tr><th>Game</th><th>Date</th><th>Status</th></tr></thead><tbody>${games.map(g => `<tr><td data-label="Game"><a href="${base}/${g.id}">${esc(g.title)}</a>${coach ? `<br><span class="small muted">${esc(g.client_ref)}</span>` : ""}</td><td data-label="Date">${fmtDate(g.created_at)}</td><td data-label="Status">${g.previous_game_id ? "Follow-up · " : ""}${g.shared ? "Shared" : "Private"}</td></tr>`).join("")}</tbody></table>` : `<p class="muted">${coach ? "No shared games yet." : "No games imported yet."}</p>`}</section>`);
      if (!coach) $("#chessImport").addEventListener("submit", async e => {
        e.preventDefault();
        const form = e.currentTarget;
        const button = $("button", form); button.disabled = true;
        try {
          const result = await api("/chess/games", { method: "POST", body: { pgn: form.pgn.value, previous_game_id: form.previous_game_id.value || null } });
          location.hash = base + "/" + result.id;
        } catch (error) { toast(error.message); button.disabled = false; }
      });
      if (!coach) $("#sportsVideoForm").addEventListener("submit", async e => {
        e.preventDefault(); const form = e.currentTarget; const button = $("button", form);
        const file = form.video.files[0]; if (!file) return;
        if (file.size > 20 * 1024 * 1024) { toast("Choose a clip under 20 MB."); return; }
        button.disabled = true; $("#sportsVideoResult").innerHTML = `<p class="muted" aria-busy="true">Reviewing your clip. This can take a minute…</p>`;
        try {
          const data = new FormData(); data.append("video", file); data.append("sport", form.sport.value);
          data.append("goal", form.goal.value); data.append("consent", "true");
          const response = await fetch("/api/v1/workspace/video-coach", { method: "POST", headers: { Authorization: "Bearer " + state.token }, body: data });
          const result = await response.json(); if (!response.ok) throw new Error(result.detail || "Analysis failed.");
          $("#sportsVideoResult").innerHTML = `<section class="video-result"><h3>Your ${esc(result.sport)} practice review</h3><p>${esc(result.summary)}</p>${result.observations.map(point => `<article><span class="tag ${point.confidence === "uncertain" ? "tag-warn" : "tag-ok"}">${Math.floor(point.timestamp_seconds/60)}:${String(point.timestamp_seconds%60).padStart(2,"0")} · ${point.confidence === "uncertain" ? "Check this observation" : "Visible in clip"}</span><p>${esc(point.observation)}</p></article>`).join("")}<h4>Practice next</h4><ul>${result.drills.map(d => `<li>${esc(d)}</li>`).join("")}</ul><h4>What this clip cannot tell us</h4><ul>${(result.limitations || []).map(item => `<li>${esc(item)}</li>`).join("")}</ul><p class="small muted">${esc(result.notice)}</p></section>`;
        } catch (error) { $("#sportsVideoResult").innerHTML = errorBox({ status: 0, message: error.message }); }
        finally { button.disabled = false; form.video.value = ""; }
      });
      return;
    }
    const first = game.moves[0];
    const momentRows = game.moments.map(m => chessMoment(game, m, coach)).join("");
    render(header + `<section class="panel"><div class="page-head"><div><h2>${esc(game.title)}</h2><p class="small muted">${game.moves.length} half-moves · ${fmtDate(game.created_at)}${coach ? " · " + esc(game.client_ref) : ""}</p></div>${!coach ? `<div class="row"><button class="btn" id="chessShare">${game.shared ? "Stop sharing" : "Share with my coach"}</button><button class="btn btn-danger" id="chessDelete">Delete</button></div>` : ""}</div>${!coach && !game.shared ? '<div class="notice notice-info">Private game. Your coach cannot see it until you share it.</div>' : ""}${game.previous_game_id ? `<p class="small"><strong>Follow-up game</strong> · <a href="${base}/${game.previous_game_id}">View previous game</a></p>` : ""}${game.progress_note ? `<p><strong>Coach progress note</strong><br>${esc(game.progress_note)}</p>` : ""}</section>` +
      `<section class="panel chess-layout"><div><h2 id="chessPositionLabel">Position before ${first.move_number}.${first.san}</h2><div id="chessBoard">${chessBoard(first.fen_before)}</div><p class="small muted">Click a move to inspect its starting position. Positions come from the imported PGN.</p></div><div><h2>Moves</h2><div class="chess-moves" id="chessMoves">${game.moves.map(m => `<button class="btn btn-quiet" type="button" data-ply="${m.ply}" aria-label="Move ${m.move_number} ${m.side} ${esc(m.san)}">${m.move_number}${m.side === "White" ? "." : "..."}${esc(m.san)}</button>`).join(" ")}</div></div></section>` +
      `<section class="panel"><h2>Three teachable moments</h2>${momentRows || `<p class="muted">${coach ? "Choose a move and ask what the student was thinking." : "Your coach has not selected a moment yet."}</p>`}${coach && game.moments.length < 3 ? `<form id="chessAddMoment" class="stack"><label>Move<select name="ply">${game.moves.filter(m => !game.moments.some(x => x.ply === m.ply)).map(m => `<option value="${m.ply}">${m.move_number}${m.side === "White" ? "." : "..."}${esc(m.san)}</option>`).join("")}</select></label><label>Question for the student<textarea name="question" required maxlength="500" placeholder="What was your plan at this point?"></textarea></label><button class="btn btn-primary">Add moment</button></form>` : ""}</section>` +
      (coach && game.previous_game_id ? `<section class="panel"><h2>Follow-up comparison</h2><p class="muted">Compare this game with the linked earlier game and record specific evidence of progress.</p><form id="chessProgress" class="stack"><label>Coach observation<textarea name="note" required maxlength="1000">${esc(game.progress_note || "")}</textarea></label><button class="btn btn-primary">Save comparison</button></form></section>` : ""));
    $("#chessMoves").addEventListener("click", e => {
      const button = e.target.closest("button[data-ply]"); if (!button) return;
      const move = game.moves[Number(button.dataset.ply) - 1];
      $("#chessBoard").innerHTML = chessBoard(move.fen_before);
      $("#chessPositionLabel").textContent = `Position before ${move.move_number}${move.side === "White" ? "." : "..."}${move.san}`;
      $("#chessMoves [aria-current]")?.removeAttribute("aria-current"); button.setAttribute("aria-current", "true");
    });
    if (!coach) {
      $("#chessShare").addEventListener("click", async () => {
        try { await api(`/chess/games/${game.id}/sharing`, { method: "PUT", body: { shared: !game.shared } }); await chessPage(game.id); } catch (error) { toast(error.message); }
      });
      $("#chessDelete").addEventListener("click", async () => {
        if (!await confirmDialog("Delete game?", "This also removes its coach questions and practice answers.", "Delete game")) return;
        try { await api(`/chess/games/${game.id}`, { method: "DELETE" }); location.hash = base; } catch (error) { toast(error.message); }
      });
    }
    async function submit(form, path, body) {
      const button = $("button", form); button.disabled = true;
      try { await api(`/chess/games/${game.id}${path}`, { method: form.id === "chessAddMoment" ? "POST" : "PUT", body }); await chessPage(game.id); }
      catch (error) { toast(error.message); button.disabled = false; }
    }
    $("#chessAddMoment")?.addEventListener("submit", e => { e.preventDefault(); const f = e.currentTarget; submit(f, "/moments", { ply: Number(f.ply.value), question: f.question.value }); });
    $("#chessProgress")?.addEventListener("submit", e => { e.preventDefault(); const f = e.currentTarget; submit(f, "/progress", { note: f.note.value }); });
    document.querySelectorAll("[data-chess-action]").forEach(form => form.addEventListener("submit", e => {
      e.preventDefault();
      const f = e.currentTarget; const action = f.dataset.chessAction;
      const path = `/moments/${f.dataset.moment}/${action}`;
      const body = action === "reasoning" ? { reasoning: f.reasoning.value } : action === "feedback" ? { feedback: f.feedback.value, practice_question: f.practice_question.value } : action === "practice" ? { answer: f.answer.value } : { feedback: f.feedback.value };
      submit(f, path, body);
    }));
  } catch (error) { render(errorBox(error)); }
}
