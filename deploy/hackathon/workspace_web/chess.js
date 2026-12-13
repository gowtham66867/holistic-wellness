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
    const header = `<div class="page-head"><div><h1>Chess coaching</h1><p class="muted">Game review, student reasoning, and guided practice</p></div>${game ? `<a class="btn" href="${base}">All games</a>` : ""}</div>`;
    if (!game) {
      render(header + (!coach ? `<section class="panel"><h2>Import a game</h2><form id="chessImport" class="stack"><label>PGN<textarea name="pgn" required maxlength="50000" placeholder="Paste one complete PGN game here"></textarea></label><label>Follow-up to a previous game<select name="previous_game_id"><option value="">First game or new focus</option>${games.map(g => `<option value="${g.id}">${esc(g.title)} · ${fmtDate(g.created_at)}</option>`).join("")}</select></label><p class="small muted">Your game stays private until you share it. Move positions are validated; no engine evaluation is shown.</p><button class="btn btn-primary">Import game</button></form></section>` : '<p class="muted">Only games explicitly shared by assigned students appear here.</p>') +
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
