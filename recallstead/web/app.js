// Which screen is shown, the running job, and messages.
import {$, acts, announce, ask, button, complain, count, el, jobTold, link, onNews, p, soft, sure, tell, wait, working} from "./page.js";
import {stopReading} from "./speak.js";
import * as notes from "./notes.js";
import * as review from "./review.js";
import * as map from "./map.js";
import * as mapedit from "./mapedit.js";
import * as backup from "./backup.js";
import * as settings from "./settings.js";
import * as setup from "./setup.js";

const screens = {...notes.screens, ...review.screens, ...map.screens, ...mapedit.screens, ...backup.screens, ...settings.screens, ...setup.screens};
const under = {review: "review", held: "review", "left-out": "review", item: "review", map: "map", "map-notes": "map", why: "map", groups: "map",
  settings: "settings", part: "settings", "add-part": "settings", places: "settings", "add-place": "settings", backup: "settings", "backup-setup": "settings",
  restore: "settings", export: "settings", schedule: "settings", marks: "settings", activity: "settings", home: "home"};
const lists = {home: "Home", search: "Search results", notes: "All notes", map: "Map", "map-notes": "Map", review: "Review", part: "The part", marks: "Marks", activity: "Activity"};
const page = {list: ["All notes", "notes"], turn: 0, at: "", job: null, waiting: 0, after: null, unsaved: null, moves: 0, closed: 0};

/** What a screen may use of all this. */
const tools = {
  go: to => { if (location.hash === "#" + to) show(); else location.hash = to; },
  again: () => show(false),
  /** Called once, when the job that runs now has ended. */
  afterJob: run => { if (page.job && page.job.state !== "running" && page.seen !== page.job.number) jobEnded(run, true); else page.after = run; },
  /** `changed` says if there are words that were not saved. */
  guard: changed => { page.unsaved = changed; },
  job: () => page.job,
  /** The list that led to a note, for its back link: [words, address]. */
  from: () => page.list,
  undo: lines => async () => {
    const done = await ask("undo", {lines});
    if (done.count !== undefined) tell("Undone." + (done.problems.length ? " Not all of it: " + done.problems.join(" ") : ""));
    show(false);
  },
};

async function show(fresh = true) {
  const turn = ++page.turn;
  const [name, ...rest] = (location.hash.slice(1) || "home").split("/").map(part => { try { return decodeURIComponent(part); } catch { return part; } });
  page.after = page.unsaved = null;
  if (fresh && page.job && page.job.state !== "running") {  // a finished job goes when you open what it points to, or move on twice
    page.moves += 1;
    if (page.moves > 1 || leads(page.job)[1] === name) closeJob(page.job);
  }
  if (lists[name]) page.list = [lists[name], location.hash.slice(1) || "home"];
  stopReading();
  for (const each of document.querySelectorAll("header nav a")) {
    if (each.hash === "#" + under[name]) each.setAttribute("aria-current", "page"); else each.removeAttribute("aria-current");
  }
  const main = $("#content"), slow = setTimeout(() => { if (turn === page.turn && !$(".working")) { main.prepend(working()); announce("Working on it."); } }, 1000);
  let drawn;
  try {
    drawn = await (screens[name] || lost)(tools, ...rest);
  } catch (error) {
    const box = el("div", {}, el("h1", {}, "This did not work"), acts(button("Try again", () => show()), link("Go to Home", "home")));
    complain($("h1", box), error);
    drawn = box;
  } finally {
    clearTimeout(slow);
  }
  if (turn !== page.turn) return;  // another screen was asked for meanwhile
  main.replaceChildren(...[drawn].flat(3).filter(Boolean));
  const title = $("h1", main);
  document.title = (title ? title.textContent + " - " : "") + "Recallstead";
  if (!fresh) return;
  const told = $("#told");  // a message stays for the next screen, and then goes
  if (told.dataset.fresh) delete told.dataset.fresh; else told.hidden = true;
  scrollTo(0, 0);
  if (title) { title.tabIndex = -1; title.focus({preventScroll: true}); }
}

const lost = () => [el("h1", {}, "There is no such page"), p("The address may be old."), acts(link("Go to Home", "home", "button main"))];

// ---- Leaving with unsaved words --------------------------------------------

window.addEventListener("hashchange", async () => {
  if (page.staying) { page.staying = false; return; }
  if (page.unsaved?.()) {
    const wanted = location.hash;
    page.staying = true;
    location.hash = page.at;
    if (!await sure("Leave without saving?", "You wrote something that is not saved yet.", "Leave it", "Stay here")) return;
    page.unsaved = null;
    location.hash = wanted;
    return;
  }
  page.at = location.hash;
  show();
});
window.addEventListener("beforeunload", event => { if (page.unsaved?.()) event.preventDefault(); });

// ---- What comes with every answer ------------------------------------------

onNews(reply => {
  if (reply.waiting !== undefined && reply.waiting !== null && reply.waiting !== page.waiting) {
    page.waiting = reply.waiting;
    $("#count").hidden = !reply.waiting;
    $("#count").replaceChildren(String(reply.waiting), el("span", {class: "unseen"}, reply.waiting === 1 ? " item waits" : " items wait"));
  }
  for (const words of reply.notices || []) {
    const box = el("div", {}, p(wait("Good to know. "), words), el("button", {type: "button", onclick: () => { box.remove(); $("#notices").hidden = !$("#notices").children.length; }}, "Close"));
    $("#notices").append(box);
    $("#notices").hidden = false;
    announce(words);
  }
  if (reply.job !== undefined) jobNews(reply.job);
});

/** Is the owner in the middle of something that drawing again would lose? */
const typing = () => Boolean($("dialog")) || [...document.querySelectorAll("#content input, #content textarea")].some(control => control.value !== control.defaultValue);

let timer;
function jobNews(job) {
  const before = page.job;
  page.job = job;
  clearTimeout(timer);
  drawJob(job);
  if (page.seen === undefined) page.seen = job && job.state !== "running" ? job.number : 0;  // it ended before this page was opened
  if (job?.state === "running") {
    if (before?.number !== job.number) announce(job.title + ". You can go on meanwhile.");
    timer = setTimeout(() => ask("job").catch(() => { timer = setTimeout(() => jobNews(page.job), 4000); }), 1000);
  } else if (job && page.seen !== job.number) {
    if (page.after) jobEnded(page.after, true);
    else setTimeout(() => { if (page.seen !== job.number) jobEnded(() => { if (!typing()) show(false); }); }, 400);  // a quick job can end before a screen waits for it
  }
}

/** `shown`: the screen itself tells how it went, so the strip at the top can go. */
function jobEnded(run, shown = false) {
  const job = page.job;
  page.seen = job.number;
  page.after = null;
  announce(job.say);
  page.moves = 0;
  if (shown) closeJob(job);
  run(job);
}

/** Take a finished job away, here and on the server. Undo is still in the activity list. */
function closeJob(job) {
  page.closed = job.number;
  $("#job").hidden = true;
  return ask("job-close", {number: job.number}).catch(error => console.error("The finished job could not be closed:", error));
}

/** What to look at after a job: [words, address], or nothing. */
const leads = job => job.state === "failed" || (job.kind === "import" && !page.waiting) || (job.kind === "restore" && !job.about) ? [] : {import: ["Look at the new items", "review"], keep: ["Look at your notes", "notes"], restore: ["Go to Home", "home"]}[job.kind] || [];

function drawJob(job) {
  const strip = $("#job");
  if (!job || job.number === page.closed) { strip.hidden = true; return; }
  const running = job.state === "running", key = [job.number, job.state, job.can_stop, job.total].join();
  if (strip.dataset.key !== key || strip.hidden) {
    strip.dataset.key = key;
    const [words, to] = leads(job);
    // One short line: the first sentence. The rest is behind "More".
    const [first, ...rest] = job.state === "failed" ? [job.say] : job.say.split(/(?<=\.)\s+/);
    const [told] = jobTold({...job, say: first}), list = el("div", {class: "more", hidden: true}, rest.length > 0 && p(rest.join(" ")), job.lines.length > 0 && el("ul", {}, job.lines.map(line => el("li", {}, line)), job.more_lines > 0 && el("li", {}, `and ${job.more_lines} more`)));
    const more = (rest.length > 0 || job.lines.length > 0) && el("button", {type: "button", class: "plain", "aria-expanded": "false", onclick: () => { list.hidden = !list.hidden; more.setAttribute("aria-expanded", String(!list.hidden)); more.textContent = list.hidden ? "More" : "Less"; }}, "More");
    if (words && !running) told.append(" ", el("a", {href: "#" + to, "aria-label": words}, "Look"));
    strip.replaceChildren(el("div", {}, running ? [
      el("p", {id: "jobwords"}), job.can_stop && button("Stop", () => ask("job-stop"), "plain", "after this step"), el("progress", {"aria-labelledby": "jobwords", max: job.total}),
    ] : [
      told, more, job.undo.length > 0 && button("Undo", () => { closeJob(job); return tools.undo(job.undo)(); }, "plain"), button("Close", () => closeJob(job), "plain"), list,
    ]));
  }
  if (running) {
    const bar = $("progress", strip), time = job.seconds < 60 ? count(job.seconds, "second") : `${Math.floor(job.seconds / 60)} min ${job.seconds % 60} s`;
    if (job.total) bar.value = job.done;
    $("#jobwords").textContent = `${job.title}. ` + (job.total ? `${job.done} of ${job.total}. ` : job.done ? `${job.done} so far. ` : "") + `${time}.`;
  }
  strip.hidden = false;
}

// ---- Dark and light, and the start -----------------------------------------

const light = () => document.documentElement.dataset.look === "light";
function nameLook() {
  $("#look").textContent = light() ? "Dark" : "Light";
  $("#look").setAttribute("aria-label", light() ? "Dark look" : "Light look");
}
$("#look").addEventListener("click", () => {
  document.documentElement.dataset.look = light() ? "dark" : "light";
  try { localStorage.setItem("look", light() ? "light" : "dark"); } catch { /* it lasts until the page is closed */ }
  nameLook();
});
$("#skip").addEventListener("click", event => { event.preventDefault(); $("#content").focus(); });
nameLook();

ask("state").then(told => {
  document.body.classList.toggle("fresh", !told.ready);
  if (!told.ready || (!location.hash && !told.setup.closed && told.setup.next)) history.replaceState(null, "", "#setup");
  page.at = location.hash;
  show();
}).catch(error => {
  $("#content").replaceChildren(el("h1", {}, "The console did not open"), soft("Your notes are safe."));
  complain($("h1"), error);
});
