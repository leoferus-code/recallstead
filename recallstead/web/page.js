// The small tools every screen uses. All words are put in as plain text, never as page code.

export const $ = (what, inside = document) => inside.querySelector(what);

/** Make an element: el("p", {class: "soft"}, "Words", another). A key such as onclick adds a listener. */
export function el(tag, set = {}, ...inner) {
  const made = tag === "svg" || el.drawing.has(tag) ? document.createElementNS("http://www.w3.org/2000/svg", tag) : document.createElement(tag);
  for (const [key, value] of Object.entries(set)) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith("on")) made.addEventListener(key.slice(2), value);
    else if (key === "value") made.value = value;
    else made.setAttribute(key, value === true ? "" : value);
  }
  made.append(...inner.flat(3).filter(part => part !== null && part !== undefined && part !== false && part !== ""));
  return made;
}
el.drawing = new Set(["g", "circle", "line", "text", "polyline", "title"]);

export const p = (...inner) => el("p", {}, ...inner);
export const soft = (...inner) => el("p", {class: "soft"}, ...inner);
export const good = words => el("span", {class: "good"}, "\u2713 " + words);
export const wait = words => el("span", {class: "wait"}, "! " + words);
export const acts = (...inner) => el("div", {class: "acts"}, ...inner);
export const panel = (title, ...inner) => el("div", {class: "panel"}, title && el("h2", {}, title), ...inner);
export const rows = items => el("ul", {class: "rows"}, items.map(item => el("li", {}, item)));
export const link = (words, to, kind = "button") => el("a", {class: kind, href: "#" + to}, words);
export const back = (words, to) => link("\u2039 " + words, to, "button plain");
export const count = (number, one, many = one + "s") => `${number} ${number === 1 ? one : many}`;
export const path = (...parts) => parts.map(encodeURIComponent).join("/");

/** A day such as 2030-03-02, or a time in UTC, in the words of this browser. */
export function day(text) {
  if (!text) return "";
  const [y, m, d] = text.slice(0, 10).split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, {day: "numeric", month: "long", year: "numeric"});
}
export const moment = text => text ? new Date(text).toLocaleString(undefined, {day: "numeric", month: "long", year: "numeric", hour: "numeric", minute: "2-digit"}) : "never";

// ---- Asking the server -----------------------------------------------------

const listeners = {news: null};
export const onNews = listener => { listeners.news = listener; };

/** Ask for something. Gives the answer, or throws an Error with words for the owner. */
export async function ask(name, args = {}) {
  let reply;
  try {
    const answer = await fetch("/api/" + name, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(args)});
    reply = await answer.json();
  } catch {
    throw new Error("The console does not answer. Look at the terminal where you started it. If it stopped, start it again and open the new link.");
  }
  listeners.news(reply);
  if (!reply.ok) throw new Error(reply.say);
  return reply.data;
}

// ---- Telling the owner -----------------------------------------------------

/** Say something to a screen reader, without moving anything. */
export function announce(words) {
  const live = $("#live");
  live.textContent = "";
  setTimeout(() => { live.textContent = words; }, 60);
}

/** A message at the bottom that stays until it is closed, with undo if there is one. */
export function tell(words, undo) {
  const box = $("#told");
  const close = el("button", {class: "plain", type: "button", onclick: () => { box.hidden = true; }}, "Close");
  box.replaceChildren(p(el("span", {class: "good", "aria-hidden": "true"}, "\u2713 "), words), ...(undo ? [button("Undo", async () => { box.hidden = true; await undo(); })] : []), close);
  box.hidden = false;
  box.dataset.fresh = "yes";
  announce(words + (undo ? " You can undo this." : ""));
}

export function complain(near, error) {
  if (!(error instanceof Error)) error = new Error(String(error));
  if (error.name !== "Error") console.error(error);
  const words = error.name === "Error" ? error.message : "Something in this page went wrong. Reload the page and try again.";
  const box = el("p", {class: "oops", role: "alert"}, wait(words));
  near.after(box);
  box.scrollIntoView({block: "nearest"});
}

const quiet = near => { while (near.nextElementSibling?.matches(".oops")) near.nextElementSibling.remove(); };

/** Run something that belongs to a button: once at a time, and with its trouble shown beside it. */
export async function busy(control, near, run) {
  if (control.getAttribute("aria-busy") === "true") return;
  quiet(near);
  control.setAttribute("aria-busy", "true");
  let waited = 0, sign = null;
  const clock = setInterval(() => {
    const open = $("dialog");
    if (open && !open.contains(near)) { waited = 0; sign?.remove(); sign = null; return; }  // it waits for an answer, not for the computer
    waited += 250;
    if (waited < 1000 || sign || !near.isConnected) return;
    sign = working();
    near.after(sign);
    announce("Working on it.");
  }, 250);
  try {
    await run();
  } catch (error) {
    if (near.isConnected) complain(near, error); else tellTrouble(error);
  } finally {
    clearInterval(clock);
    sign?.remove();
    control.removeAttribute("aria-busy");
  }
}

export const working = () => el("p", {class: "working"}, "Working on it \u2026");

function tellTrouble(error) {
  const box = $("#told");
  box.replaceChildren(p(wait(error.message)), el("button", {class: "plain", type: "button", onclick: () => { box.hidden = true; }}, "Close"));
  box.hidden = false;
  announce(error.message);
}

/** A button. `kind` is "main", "plain" or nothing. `about` is added for screen readers. */
export function button(words, run, kind = "", about = "") {
  const made = el("button", {type: "button", class: kind, "aria-label": about && `${words}: ${about}`, onclick: () => busy(made, made.closest(".acts") || made, run)}, words);
  return made;
}

/** A form that sends itself with Enter or its main button. */
export function form(run, ...inner) {
  const made = el("form", {novalidate: true, onsubmit: event => {
    event.preventDefault();
    busy($("button.main, button[type=submit]", made) || made, made, () => run(made));
  }}, ...inner);
  return made;
}
export const submit = (words, kind = "main") => el("button", {type: "submit", class: kind}, words);

let number = 0;
/** A labelled field. `set.tag` can be textarea or select, `set.choices` are [value, words]. */
export function field(label, set = {}) {
  const {tag = "input", choices, hint, value, ...more} = set, id = "f" + ++number;
  const control = el(tag, {id, class: "field", autocomplete: "off", "aria-describedby": hint && id + "h", ...(tag === "input" ? {type: "text"} : {}), ...more},
    (choices || []).map(([key, words]) => el("option", {value: key}, words)));
  if (value !== undefined && value !== null) control.value = value;
  const box = el("div", {}, el("label", {for: id}, label), control, hint && el("p", {class: "hint", id: id + "h"}, hint));
  box.control = control;
  return box;
}
export function check(label, on, name) {
  const control = el("input", {type: "checkbox", name});
  control.checked = on;
  const box = el("div", {}, el("label", {class: "check"}, control, el("span", {}, label)));
  box.control = control;
  return box;
}

/** How a job went, and what it could not do. */
export const jobTold = job => [
  p(job.state === "done" ? good("Done.") : wait(job.state === "stopped" ? "Stopped." : "This did not work."), " ", job.say),
  job.lines.length > 0 && el("details", {}, el("summary", {}, "Show the list"), el("ul", {}, job.lines.map(line => el("li", {}, line)), job.more_lines > 0 && el("li", {}, `and ${job.more_lines} more`))),
];

/** For work in a few steps: each step has one title, one instruction and one main button. */
export function stage(before = null, after = null) {
  const area = el("div", {class: "narrow"});
  const draw = (title, ...inner) => put(title, inner, after?.());
  draw.last = (title, ...inner) => put(title, inner);  // this step is done, so there is nothing to skip
  function put(title, inner, foot) {
    const head = el("h1", {tabindex: -1}, title);
    area.replaceChildren(...[before?.(), head, ...inner, foot].flat(3).filter(Boolean));
    if (area.isConnected) { scrollTo(0, 0); head.focus({preventScroll: true}); document.title = title + " - Recallstead"; }
  }
  return {area, draw};
}

// ---- Windows on top --------------------------------------------------------

/** Show a dialog. fill(close) gives its content. The promise ends with what close() was given. */
export function dialog(title, fill) {
  return new Promise(done => {
    const from = document.activeElement, id = "d" + ++number;
    const box = el("dialog", {"aria-labelledby": id});
    const close = value => { box.returned = value; box.close(); };
    box.append(el("h2", {id, tabindex: -1}, title), ...[fill(close)].flat());
    box.addEventListener("close", () => { box.remove(); if (from?.isConnected) from.focus(); done(box.returned); });
    document.body.append(box);
    box.showModal();
    $("h2", box).focus();
  });
}

/** Ask before something big. Gives true or undefined. */
export const sure = (title, words, yes, no = "Go back") => dialog(title, close => [
  ...[words].flat().map(part => typeof part === "string" ? p(part) : part),
  acts(el("button", {type: "button", class: "main", onclick: () => close(true)}, yes), el("button", {type: "button", onclick: () => close()}, no)),
]);

/** Links to other places open only after the whole address was shown. */
export async function visit(address) {
  let to;
  try { to = new URL(address); } catch { to = null; }
  if (!to || !["http:", "https:"].includes(to.protocol)) return sure("This link cannot be opened", [p("It says:"), el("pre", {}, address)], "OK", "Close");
  const yes = await sure("Open this address?", [p("This link leaves Recallstead. It goes to ", el("strong", {}, to.hostname), ". The whole address is:"), el("pre", {}, to.href)], "Open it in a new tab");
  if (yes) window.open(to.href, "_blank", "noopener,noreferrer");
}

// ---- Words of a note -------------------------------------------------------

/** The rule that decided, in the owner's words. The engine says "must fit: label is club". */
export const ruleWords = rule => rule ? ` Your rule: ${rule.replace(/^(one of these )?must fit: /, "")}.` : "";

const small = {b: "strong", i: "em", code: "code"};

function inline(parts) {
  return parts.map(part => {
    if (typeof part === "string") return part;
    if (small[part.k]) return el(small[part.k], {}, inline(part.c));
    if (part.k === "link") return el("button", {type: "button", class: "inline", onclick: () => visit(part.to)}, inline(part.c));
    if (part.k === "note") return el("a", {href: "#note/" + encodeURIComponent(part.to)}, inline(part.c));
    return null;
  });
}

/** Draw the pieces that web_markdown.py made. Unknown pieces are left out. */
export function words(pieces) {
  return pieces.map(piece => {
    if (piece.k === "p") return el("p", {}, inline(piece.c));
    if (piece.k === "h") return el("h" + Math.min(4, piece.n + 1), {}, inline(piece.c));
    if (piece.k === "code") return el("pre", {}, piece.text);
    if (piece.k === "line") return el("hr");
    if (piece.k === "quote") return el("blockquote", {}, words(piece.c));
    if (piece.k === "list") return el(piece.numbered ? "ol" : "ul", piece.numbered ? {start: piece.start} : {}, piece.c.map(item =>
      el("li", {}, item.length === 1 && item[0].k === "p" ? inline(item[0].c) : words(item))));
    return null;
  });
}

// ---- Picking a folder ------------------------------------------------------

/** A field for a folder, with a button to look through the folders. `fresh` is added as the name of a new folder. */
export function folderField(label, {value = "", hint, fresh} = {}) {
  const box = field(label, {value, hint, spellcheck: "false", autocapitalize: "off"});
  const control = box.control;
  const line = el("div", {class: "pick"});
  control.replaceWith(line);
  line.append(control, button("Choose a folder", async () => {
    const found = await pick(await ask("folders"));
    if (found) { control.value = found + (fresh ? (found.endsWith("/") ? "" : "/") + fresh : ""); announce("Picked " + control.value); }
  }));
  return box;
}

function pick(first) {
  return dialog("Pick a folder", close => {
    const area = el("div");
    const draw = told => {
      const open = (words, number, kind) => button(words, async () => { draw(await ask("folders", {open: number})); $("h3", area).focus(); }, kind);
      area.replaceChildren(
        el("h3", {tabindex: -1}, told.here ? "You are in " + told.here : "Start here"),
        told.here ? acts(el("button", {type: "button", class: "main", onclick: () => close(told.here)}, "Use this folder"), told.up !== null && open("Up one folder", told.up)) : "",
        told.folders.length ? rows(told.folders.map(folder => open(folder.name + " \u203a", folder.number, "rowbtn"))) : soft("There are no folders inside this one."),
        told.more ? soft(`And ${told.more} more. Type the path if yours is not here.`) : "");
    };
    draw(first);
    return [p("Open a folder to look inside. Then press \u201cUse this folder\u201d."), area, acts(el("button", {type: "button", onclick: () => close()}, "Cancel"))];
  });
}
