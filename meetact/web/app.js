"use strict";
const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const rtl = s => /[\u0600-\u06FF]/.test(s || "") ? "rtl" : "auto";
const clock = s => { s = Math.round(s || 0); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
let S = null, current = null, timer = null, lastFollowup = null;

async function api(path, body, form) {
  const opts = body === undefined ? {} : form ? { method: "POST", body } : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(path, opts);
  let d = {};
  try { d = await r.json(); } catch (e) { /* not json */ }
  if (!r.ok) throw new Error(d.error || `request failed (${r.status})`);
  return d;
}
function tab(name) {
  document.querySelectorAll(".tabs button").forEach(x => x.setAttribute("aria-selected", x.dataset.tab === name));
  document.querySelectorAll(".tab").forEach(t => t.hidden = t.id !== `tab-${name}`);
  if (name === "tasks") board();
  if (name === "followups") followups();
}
document.querySelectorAll(".tabs button").forEach(b => b.addEventListener("click", () => tab(b.dataset.tab)));

async function load() {
  S = await api("/api/state");
  const c = S.counts;
  $("#chips").innerHTML = `<span class="chip ${c.overdue ? "late" : "ok"}">${c.overdue} overdue</span><span class="chip">${c.week} due this week</span>
    <span class="chip">${c.review} to review</span><span class="chip">Tasks go to: ${esc(S.tool.title)}${S.tool.ready ? "" : " (not connected)"}</span>
    <span class="chip">${S.ai.length ? "AI: " + S.ai.map(a => a === "groq" ? "Groq" : "Gemini").join(" + ") : "Built in rules (offline)"}</span>`;
  $("#meetinglist").innerHTML = S.meetings.map(m => `<li><button data-id="${m.id}" aria-current="${current === m.id}">
    <span class="t" dir="${rtl(m.title)}">${esc(m.title)}</span><span class="m">${m.day} · ${m.actions || 0} tasks · ${m.decisions || 0} decisions
    ${m.status === "review" ? '<span class="badge review">review</span>' : ""}${m.overdue ? `<span class="badge late">${m.overdue} overdue</span>` : ""}</span></button></li>`).join("")
    || `<li class="hint">No meetings yet.</li>`;
  document.querySelectorAll("#meetinglist button").forEach(b => b.addEventListener("click", () => open(+b.dataset.id)));
  const running = S.jobs.filter(j => j.state === "running" || j.state === "waiting");
  $("#jobs").innerHTML = S.jobs.filter(j => j.state !== "done").map(j => `<div class="job"><b>${esc(j.title)}</b><br>${j.state === "failed" ? `<span class="err">${esc(j.error)}</span>` : esc(j.step)}
    ${j.state === "failed" ? "" : `<div class="bar"><div style="width:${Math.round(j.share * 100)}%"></div></div>`}</div>`).join("");
  settingsFill(); people();
  clearTimeout(timer);
  if (running.length) timer = setTimeout(async () => { const before = running.map(j => j.key); await load();
    const done = S.jobs.find(j => before.includes(j.key) && j.state === "done"); if (done && done.meeting_id) open(done.meeting_id); }, 2000);
  if (!current && S.meetings.length) open(S.meetings[0].id);
}

function peopleOptions(sel) {
  return `<option value="">Unassigned</option>` + S.people.map(p => `<option value="${p.id}" ${p.id === sel ? "selected" : ""}>${esc(p.name)}</option>`).join("");
}
function statusChip(it) {
  if (it.status === "done") return `<span class="status done">done</span>`;
  if ((it.status === "pushed" || it.status === "approved") && it.deadline && it.deadline < S.today) return `<span class="status late">overdue</span>`;
  if (it.status === "pushed") return it.remote_url ? `<a class="status pushed" href="${esc(it.remote_url)}" target="_blank" rel="noopener">in ${esc(it.tool)}</a>` : `<span class="status pushed">on board</span>`;
  return `<span class="status">${esc(it.status)}</span>`;
}

async function open(id) {
  current = id;
  document.querySelectorAll("#meetinglist button").forEach(b => b.setAttribute("aria-current", +b.dataset.id === id));
  const d = await api(`/api/meeting/${id}`), m = d.meeting;
  const kinds = { decision: "Decisions", action: "Tasks", question: "Open questions" };
  const block = kind => {
    const list = d.items.filter(i => i.kind === kind);
    if (!list.length) return "";
    return `<div class="section-title"><h3>${kinds[kind]} (${list.filter(i => i.status !== "dismissed").length})</h3></div>` + list.map(it => `
      <div class="item ${kind} ${it.status}" data-id="${it.id}" data-at="${it.at ?? ""}">
        <input class="title" value="${esc(it.title)}" dir="${rtl(it.title)}" aria-label="title">
        ${kind === "action" ? `<div class="fields"><select class="owner" aria-label="owner">${peopleOptions(it.owner_id)}</select>
          <input class="deadline" type="date" value="${it.deadline || ""}" aria-label="deadline">
          <select class="priority" aria-label="priority">${["low", "normal", "high"].map(p => `<option ${p === it.priority ? "selected" : ""}>${p}</option>`).join("")}</select>
          ${statusChip(it)}</div>` : ""}
        ${it.evidence ? `<div class="ev" dir="${rtl(it.evidence)}" title="Show in transcript">${esc(it.evidence)}</div>` : ""}
        <div class="actions">${it.status === "dismissed" ? `<button class="link" data-do="restore">Restore</button>` :
          `<button class="link" data-do="dismiss">Dismiss</button>${kind === "action" && it.status === "pushed" ? `<button class="link" data-do="done">Mark done</button>` : ""}`}</div>
      </div>`).join("");
  };
  const proposed = d.items.filter(i => i.kind === "action" && i.status === "proposed");
  $("#detail").innerHTML = `
    <div class="dhead"><div><h2 dir="${rtl(m.title)}">${esc(m.title)}</h2>
      <p class="meta">${m.day} · ${esc(m.source)} · language: ${({ en: "English", ur: "Urdu", mixed: "Urdu and English" })[m.language] || m.language} · read by ${esc(m.extractor || "-")}</p></div>
      <div class="row"><button class="ghost" id="reread">Read again</button><button class="ghost" id="delmeeting">Delete</button></div></div>
    <div class="split">
      <div><h3>Transcript</h3><div class="transcript" id="transcript">${m.segments.map((s, i) => `<div class="seg" data-i="${i}" data-at="${s.start}">
        <span class="ts">${clock(s.start)}</span><span dir="${rtl(s.text)}">${s.speaker ? `<span class="who">${esc(s.speaker)}</span>` : ""}${esc(s.text)}</span></div>`).join("")}</div></div>
      <div>
        ${block("decision")}${block("action")}${block("question")}
        ${d.items.length ? "" : `<p class="empty">Nothing found. Add a task by hand or read the meeting again.</p>`}
        <div class="actions"><button class="ghost" id="addtask">Add task</button>
          ${proposed.length ? `<button class="primary" id="approve">Approve ${proposed.length} task${proposed.length > 1 ? "s" : ""} and send to ${esc(S.tool.title)}</button>` : ""}
          <span class="msg" id="pushmsg" role="status"></span></div>
      </div>
    </div>`;
  markTranscript(d.items);
  document.querySelectorAll(".item").forEach(el => {
    const iid = +el.dataset.id;
    const save = async fields => { try { await api(`/api/item/${iid}`, fields); } catch (e) { alert(e.message); } };
    $(".title", el).addEventListener("change", e => save({ title: e.target.value }));
    if ($(".owner", el)) {
      $(".owner", el).addEventListener("change", e => save({ owner_id: e.target.value }));
      $(".deadline", el).addEventListener("change", e => save({ deadline: e.target.value }));
      $(".priority", el).addEventListener("change", e => save({ priority: e.target.value }));
    }
    const ev = $(".ev", el);
    if (ev) ev.addEventListener("click", () => jump(el.dataset.at, ev.textContent));
    el.querySelectorAll("[data-do]").forEach(b => b.addEventListener("click", async () => {
      const map = { dismiss: "dismissed", restore: "proposed", done: "done" };
      await save({ status: map[b.dataset.do] }); open(id); load();
    }));
  });
  $("#reread").addEventListener("click", async () => { $("#reread").textContent = "Reading…"; try { await api(`/api/meeting/${id}/extract`, {}); } catch (e) { alert(e.message); } open(id); load(); });
  $("#delmeeting").addEventListener("click", async () => { if (!confirm("Delete this meeting and its tasks?")) return; await api(`/api/meeting/${id}/delete`, {}); current = null; $("#detail").innerHTML = ""; load(); });
  $("#addtask").addEventListener("click", async () => { await api("/api/items/add", { meeting_id: id, kind: "action", title: "New task" }); open(id); });
  if ($("#approve")) $("#approve").addEventListener("click", async () => {
    const m2 = $("#pushmsg"); m2.className = "msg"; m2.textContent = "Sending…";
    try {
      const r = await api("/api/push", { meeting_id: id, ids: proposed.map(p => p.id) });
      m2.className = "msg " + (r.problems.length ? "err" : "ok");
      m2.textContent = `${r.pushed} sent to ${r.tool}.` + (r.problems.length ? ` Problems: ${r.problems.join("; ")}` : "");
      setTimeout(() => { open(id); load(); }, 900);
    } catch (e) { m2.className = "msg err"; m2.textContent = e.message; }
  });
}
function markTranscript(items) {
  const ats = new Set(items.filter(i => i.at !== null && i.status !== "dismissed").map(i => Number(i.at)));
  document.querySelectorAll(".seg").forEach(s => { if (ats.has(Number(s.dataset.at))) s.classList.add("mark"); });
}
function jump(at, text) {
  document.querySelectorAll(".seg.hl").forEach(s => s.classList.remove("hl"));
  let target = [...document.querySelectorAll(".seg")].find(s => s.dataset.at === String(Number(at)));
  if (!target) target = [...document.querySelectorAll(".seg")].find(s => s.textContent.includes(text.slice(0, 20)));
  if (target) { target.classList.add("hl"); target.scrollIntoView({ block: "center", behavior: "smooth" }); }
}

/* new meeting */
const dlg = $("#newdlg");
$("#newbtn").addEventListener("click", () => { $("#newform").day.value = S.today; dlg.showModal(); });
$("#cancelnew").addEventListener("click", () => dlg.close());
$("#newform").addEventListener("submit", async ev => {
  ev.preventDefault();
  const m = $(".msg", ev.target); m.className = "msg"; m.textContent = "Working…";
  try {
    const r = await api("/api/meetings", new FormData(ev.target), true);
    dlg.close(); ev.target.reset();
    if (r.meeting_id) { current = r.meeting_id; await load(); open(r.meeting_id); } else { await load(); }
    m.textContent = "";
  } catch (e) { m.className = "msg err"; m.textContent = e.message; }
});

/* tasks board */
async function board() {
  const r = await api("/api/tasks"), t = S.today;
  const soon = new Date(Date.parse(t) + 7 * 864e5).toISOString().slice(0, 10);
  const cols = { late: [], soon: [], later: [], done: [] };
  r.items.forEach(i => {
    if (i.status === "done") cols.done.push(i);
    else if (i.deadline && i.deadline < t) cols.late.push(i);
    else if (i.deadline && i.deadline <= soon) cols.soon.push(i);
    else cols.later.push(i);
  });
  const names = { late: "Overdue", soon: "Due within 7 days", later: "Later or no date", done: "Done" };
  $("#board").innerHTML = `<div class="row" style="justify-content:space-between;margin-bottom:.8rem"><h2 style="margin:0">Tasks from all meetings</h2><a class="ghost" href="/api/export.csv">Download CSV</a></div>
    <div class="board">${Object.entries(cols).map(([k, list]) => `<div class="col ${k}"><h3>${names[k]}<span>${list.length}</span></h3>${list.map(i => `
      <div class="card"><div class="t" dir="${rtl(i.title)}">${esc(i.title)}</div><div class="m">${esc(i.owner || "Unassigned")} · ${i.deadline || "no date"}</div>
      <div class="m">${esc(i.meeting)} · ${statusChip(i)}</div></div>`).join("") || '<p class="hint">Nothing here.</p>'}</div>`).join("")}</div>`;
}

/* follow ups */
async function followups() {
  const r = await api("/api/followups"), last = S.last_followup;
  $("#followups").innerHTML = `<h2>Follow ups</h2><p class="lead">Every day after ${S.settings.FOLLOWUP_HOUR || 10}:00, while the dashboard is open, each overdue task gets one reminder: a comment in the project tool, an email when email is set up, and a WhatsApp link here. Tasks closed in the project tool are marked done first.
    ${last ? `Last run: ${esc(last.run.replace("T", " "))}, ${last.sent} reminders, ${last.closed} tasks found closed.` : ""}</p>
    <div class="row" style="margin-bottom:1rem"><button class="primary" id="runfu">Send follow ups now</button><span class="msg" id="fumsg" role="status"></span></div>
    <div id="furesult">${lastFollowup ? lastFollowup.sent.filter(s => s.whatsapp).map(s => `<div class="panel"><p style="margin:0"><b>${esc(s.owner || "Unassigned")}</b></p>
      <p style="margin:0" dir="${rtl(s.text)}">${esc(s.text)}</p><div><a class="ghost" target="_blank" rel="noopener" href="${esc(s.whatsapp)}">Open in WhatsApp</a></div></div>`).join("") : ""}</div>
    <h3>Overdue now (${r.overdue.length})</h3>
    <div class="tablewrap"><table><thead><tr><th>Task</th><th>Owner</th><th>Due</th><th>Meeting</th><th>Reminders</th></tr></thead><tbody>
    ${r.overdue.map(i => `<tr><td dir="${rtl(i.title)}">${esc(i.title)}</td><td>${esc(i.owner || "Unassigned")}</td><td>${i.deadline}</td><td>${esc(i.meeting)}</td><td>${i.followups}</td></tr>`).join("") || '<tr><td colspan="5" class="hint">Nothing overdue.</td></tr>'}</tbody></table></div>
    <h3>Sent</h3><div class="tablewrap"><table><thead><tr><th>When</th><th>Task</th><th>Channel</th><th>Message</th></tr></thead><tbody>
    ${r.log.map(f => `<tr><td>${esc(f.sent.replace("T", " "))}</td><td>${esc(f.title)}</td><td>${esc(f.channel)}${f.ok ? "" : ' <span class="err">failed</span>'}</td><td dir="${rtl(f.message)}">${esc(f.message)}</td></tr>`).join("") || '<tr><td colspan="4" class="hint">No reminders yet.</td></tr>'}</tbody></table></div>`;
  $("#runfu").addEventListener("click", async () => {
    $("#fumsg").textContent = "Sending…";
    try {
      lastFollowup = await api("/api/followup", { force: true });
      await load(); await followups();
      $("#fumsg").className = "msg ok"; $("#fumsg").textContent = `${lastFollowup.sent.length} reminders sent, ${lastFollowup.closed} tasks found closed.`;
    } catch (e) { $("#fumsg").className = "msg err"; $("#fumsg").textContent = e.message; }
  });
}

/* team */
function people() {
  $("#people").innerHTML = `<div class="tablewrap"><table><thead><tr><th>Name</th><th>Email</th><th>Phone</th><th>Other spellings</th><th></th></tr></thead><tbody>
    ${S.people.map(p => `<tr><td>${esc(p.name)}</td><td>${esc(p.email || "")}</td><td>${esc(p.phone || "")}</td><td dir="auto">${esc(p.aliases.join(", "))}</td>
    <td><button class="link" data-del="${p.id}">Remove</button></td></tr>`).join("") || '<tr><td colspan="5" class="hint">Add the people who attend meetings.</td></tr>'}</tbody></table></div>`;
  document.querySelectorAll("[data-del]").forEach(b => b.addEventListener("click", async () => { await api("/api/people/delete", { id: +b.dataset.del }); load(); }));
}
$("#personform").addEventListener("submit", async ev => {
  ev.preventDefault();
  const f = ev.target, m = $(".msg", f), body = {};
  for (const el of f.elements) if (el.name) body[el.name] = el.value;
  try { await api("/api/people", body); f.reset(); m.className = "msg ok"; m.textContent = "Saved."; load(); } catch (e) { m.className = "msg err"; m.textContent = e.message; }
});

/* settings */
function settingsFill() {
  const f = $("#settingsform");
  for (const [k, v] of Object.entries(S.settings)) {
    const el = f.elements[k];
    if (!el || document.activeElement === el) continue;
    if (el.type === "checkbox") el.checked = v === "1"; else if (v || el.tagName === "SELECT") el.value = v || el.options?.[0]?.value || "";
  }
  document.querySelectorAll("[data-secret]").forEach(s => s.textContent = S.secrets[s.dataset.secret] ? "(saved)" : "(not set)");
}
$("#settingsform").addEventListener("submit", async ev => {
  ev.preventDefault();
  const f = ev.target, m = $(".msg", f), body = {};
  for (const el of f.elements) if (el.name) body[el.name] = el.type === "checkbox" ? (el.checked ? "1" : "") : el.value;
  try { await api("/api/settings", body); f.querySelectorAll("input[type=password]").forEach(i => i.value = ""); m.className = "msg ok"; m.textContent = "Saved."; load(); }
  catch (e) { m.className = "msg err"; m.textContent = e.message; }
});
document.querySelectorAll("[data-test]").forEach(b => b.addEventListener("click", async () => {
  const m = $("#settingsform .msg"); m.className = "msg"; m.textContent = "Checking…";
  try { const r = await api("/api/test", { what: b.dataset.test }); m.className = "msg " + (r.ok ? "ok" : "err"); m.textContent = r.message; }
  catch (e) { m.className = "msg err"; m.textContent = e.message; }
}));
load();
