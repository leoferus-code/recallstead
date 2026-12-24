// The review tray, held items, what was left out, and the activity list.
import {$, acts, announce, ask, back, button, count, day, el, good, link, moment, p, panel, path, rows, soft, sure, tell, wait} from "./page.js";
import {changePassword, stillHeld} from "./backup.js";

/** Erase an item after a yes. Gives what to say then, or nothing if the owner went back. */
async function eraseItem(item) {
  const told = await ask("erase-look", {ids: [item.id]});
  if (!await sure("Erase this item now?", [p("The words and files of \u201c", item.title, "\u201d are removed at once. You cannot undo this. It will not come back from its place."), ...stillHeld(told, "this item"), changePassword()], "Erase it")) return null;
  const done = await ask("erase", {ids: [item.id]});
  const box = el("div", {class: "item", tabindex: -1}, p(good("Erased:"), " " + item.title), ...stillHeld(done, "this item"), changePassword());
  announce(box.textContent);
  return box;
}

/** One waiting item, with the buttons that fit it. */
function card(item, tools, main, changed = () => {}) {
  const box = el("div", {class: "item", role: "group", "aria-label": item.title});
  const text = el("p", {class: "passage"}, item.text + (item.cut ? " \u2026" : ""));
  const decide = (what, words, more = {}) => async () => {
    const done = await ask("decide", {ids: [item.id], do: what, ...more});
    const undo = button("Undo", async () => {
      await ask("undo", {lines: done.undo});
      const fresh = card(item, tools, main, changed);
      line.replaceWith(fresh);
      if (what !== "later") changed(1);
      announce(`Undone. \u201c${item.title}\u201d waits again.`);
      $("button", fresh)?.focus();
    }, "", item.title);
    const line = el("div", {class: "item"}, p(what === "keep" ? good(words) : el("strong", {}, words), ` ${item.title}`), acts(undo, done.notes[0] && link("Open the note", path("note", done.notes[0]))));
    box.replaceWith(line);
    if (what !== "later") changed(-1);
    undo.focus({preventScroll: true});
    announce(`${words} ${item.title}. You can undo this.`);
  };
  const name = item.title, keepWord = item.kind === "update" ? "Use the new words" : item.held ? "It is fine, keep it" : "Keep";
  const later = !item.held && !item.later && button("Later", decide("later", "Set aside for later:"), "", name);
  const leave = button("Leave out", decide("leave", "Left out:"), "", name);
  const erase = button("Erase now", async () => {
    const said = await eraseItem(item);
    if (said) { box.replaceWith(said); said.focus(); }
  }, "", name);
  let choices;
  if (item.ask === "moved") {
    choices = [p(wait("Was this moved?"), item.mine ? [" It is the same as your note ", link(item.mine.title, path("note", item.mine.id), ""), ", but it has a new name or place."] : ` It is the same as ${item.same_as ? `\u201c${item.same_as}\u201d` : "another item"} that also waits, under a new name.`),
      acts(button("Yes, it was moved", decide("keep", "Moved:", {moved: true}), main, name), button("No, keep it as a second note", decide("keep", "Kept:", {moved: false}), "", name), later, leave)];
  } else if (item.ask === "both changed") {
    choices = [p(wait("Both changed."), " You edited this note, and it also changed at its place. Which words do you want?"),
      acts(button("Keep my words", decide("keep", "Your words stay:", {keep: "mine"}), main, name), button("Use the new words", decide("keep", "New words used:", {keep: "new"}), "", name),
        button("Keep both as two notes", decide("keep", "Both kept:", {keep: "both"}), "", name), later, leave)];
  } else {
    choices = [acts(button(keepWord, decide("keep", item.kind === "update" ? "New words used:" : "Kept:"), item.held ? "" : main, name), later, leave, item.held && erase)];
  }
  box.append(...[
    el("h2", {}, item.title), soft([item.later && "Set aside for later", item.source, item.place !== item.title && item.place, day(item.day)].filter(Boolean).join(", ")),
    item.held ? p(wait(item.reason)) : item.reason && p(wait(item.reason)),
    item.mine && item.kind === "update" ? el("div", {class: "two even"},
      el("div", {class: "inset"}, el("h3", {}, "Your note now"), el("p", {class: "passage"}, item.mine.text + (item.mine.cut ? " \u2026" : ""))),
      el("div", {class: "inset"}, el("h3", {}, "New from its place"), text)) : item.text ? text : soft("It has no words."),
    item.files.length > 0 && soft("With " + count(item.files.length, "file") + ": " + item.files.map(file => file.name).join(", ")),
    (item.cut || item.mine?.cut) && button("Show all of it", async () => { box.replaceWith(card(await ask("item", {id: item.id}), tools, main, changed)); }, "plain", name),
    choices].flat().filter(Boolean));
  return box;
}

async function review(tools, source) {
  const told = await ask("tray", {source: source ?? null}), from = source ? ` from \u201c${source}\u201d` : "";
  const others = [told.held > 0 && link([el("span", {}, wait("Held apart"), " because they may contain a password or a code"), el("span", {class: "soft"}, count(told.held, "item"))], "held", "rowbtn"),
    told.left_out > 0 && link([el("span", {}, "Left out, but still kept so that you can undo"), el("span", {class: "soft"}, count(told.left_out, "item"))], "left-out", "rowbtn")].filter(Boolean);
  const aside = others.length > 0 && el("div", {class: "panel gap"}, rows(others));
  if (!told.total) return [source && back("All of Review", "review"), el("h1", {}, "Review"), p(good(source ? "Nothing waits from there." : "Nothing waits for you.")), soft("New items from the places you set up come here first."), acts(link("Look for new items", "places")), aside];
  let total = told.total;
  const head = el("div"), changed = step => { total += step; drawHead(); };
  const list = el("div", {}, told.items.map(item => card(item, tools, "main", changed)));
  const waiting = () => list.querySelectorAll("[role=group]").length;  // the ones you did not decide on yet
  const more = button("Show more", async () => {
    const next = await ask("tray", {source: source ?? null, start: waiting()});
    list.append(...next.items.map(item => card(item, tools, "main", changed)));
    if (waiting() >= next.total || !next.items.length) more.remove();
  });
  const all = what => async () => {
    const done = await ask("decide-all", {do: what, source: source ?? null});
    if (done.count) { tell(`${count(done.count, "item")} left out.`, tools.undo(done.undo)); tools.again(); }
  };
  const big = told.total > 20;
  const drawHead = () => head.replaceChildren(...[
    p(`${count(total, "item waits", "items wait")}${from || (told.sources.length === 1 ? ` from \u201c${told.sources[0].source}\u201d` : "")}. Nothing is kept until you say so.`),
    big && soft("These are the first 20. Look at a few before you decide on all of them."),
    total > 1 && acts(button(`Keep all ${total}`, async () => {
      if (!big || await sure(`Keep all ${total} items${from}?`, "They become notes. You can undo this in the activity list. Items that need an answer from you stay here.", "Keep them")) await all("keep")();
    }, big ? "" : "main"), button(`Leave out all ${total}`, async () => {
      if (!big || await sure(`Leave out all ${total} items${from}?`, "They will not come back unless they change. You can undo this.", "Leave them out")) await all("leave")();
    })),
  ].filter(Boolean));
  drawHead();
  return [source && back("All of Review", "review"), el("h1", {}, "Review"), head,
    !source && told.sources.length > 1 && el("div", {class: "panel"}, el("h2", {}, "By place"), rows(told.sources.map(each => link([el("span", {}, each.source), el("span", {class: "soft"}, count(each.count, "item"))], path("review", each.source), "rowbtn")))),
    el("div", {class: "gap"}, list), told.items.length < told.total && acts(more), aside];
}

async function held(tools) {
  const {items} = await ask("held");
  return [back("Review", "review"), el("h1", {}, "Held apart"), p("These items look like they contain a password, a key or a login code. They are never part of \u201ckeep all\u201d."),
    soft("The check only knows common patterns. It can be wrong in both ways."),
    items.length ? items.map(item => card(item, tools, "")) : p(good("Nothing is held."))];
}

async function leftOut(tools) {
  const told = await ask("left-out");
  return [back("Review", "review"), el("h1", {}, "Left out"), p("You said no to these. Their words are still kept, so that you can undo it in the activity list. After about 90 days they go by themselves."),
    told.items.length ? rows(told.items.map(item => {
      const line = el("div", {}, el("strong", {}, item.title), soft(item.source), button("Erase now", async () => {
        const said = await eraseItem(item);
        if (said) { line.replaceWith(said); said.focus(); }
      }, "", item.title));
      return line;
    })) : p("Nothing here."),
    told.total > told.items.length && soft(`And ${told.total - told.items.length} older ones.`), acts(link("Activity", "activity"))];
}

// ---- Activity --------------------------------------------------------------

const said = {"accepted": "Kept", "rejected": "Left out", "set aside for later": "Set aside for later", "took items": "Looked for new items", "skipped": "Could not take", "trusted a source": "Trusted a place",
  "stopped trusting a source": "Stopped trusting a place", "ran a module": "Used a part", "added a module": "Added a part", "removed a module": "Removed a part", "updated a module": "Updated a part",
  "switched a module on": "Switched a part on", "switched a module off": "Switched a part off", "added a source": "Set up a place", "changed a source": "Changed a place", "removed a source": "Removed a place", "undid": "Undid"};

function detail(words) {
  return words.split(/\b(n-[0-9a-f]{8})\b/).map((part, i) => i % 2 ? link(part, path("note", part), "") : part);
}

async function activity(tools) {
  const list = el("ul", {class: "rows"});
  const add = told => list.append(...told.lines.map(line => el("li", {},
    p(el("strong", {}, said[line.action] || line.action[0].toUpperCase() + line.action.slice(1)), line.count > 0 && `: ${count(line.count, "item")}`, line.detail && [". ", detail(line.detail)], el("br"), el("span", {class: "soft"}, moment(line.at) + (line.state === "undone" ? ", undone" : ""))),
    line.state === "open" && button("Undo", tools.undo([line.id]), "", `line ${line.id}, ${said[line.action] || line.action}`))));
  let told = await ask("activity");
  add(told);
  const more = button("Show older", async () => {
    told = await ask("activity", {before: told.lines.at(-1).id});
    add(told);
    if (!told.more) more.remove();
  });
  return el("div", {class: "narrow"}, back("Settings", "settings"), el("h1", {}, "Activity"), soft("What happened, newest first. It holds no words from your notes, and lines go after 90 days."),
    told.lines.length ? list : p("Nothing yet."), told.more && acts(more));
}

export const screens = {review, held, "left-out": leftOut, activity};
