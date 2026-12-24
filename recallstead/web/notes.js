// Home, search, lists of notes, and one note: reading, editing, earlier versions, deletion.
import {$, acts, announce, ask, back, button, check, count, day, el, field, form, good, link, moment, p, panel, path, rows, ruleWords, soft, submit, tell, wait, words} from "./page.js";
import {readButton} from "./speak.js";
import {backupWords, stillHeld} from "./backup.js";

const last = {words: "", found: null};  // the last search, so that Back shows it again

export const noteLink = (note, more) => link([el("span", {}, note.title, note.kept && el("span", {class: "soft"}, " (kept from assistant)")), el("span", {class: "soft"}, more ?? day(note.day))], path("note", note.id), "rowbtn");

export function searchForm(tools, value = "") {
  const input = el("input", {type: "search", "aria-label": "Search your notes", placeholder: "Try: blue glaze", value, enterkeyhint: "search"});
  return el("form", {class: "find", role: "search", onsubmit: event => { event.preventDefault(); last.words = input.value; last.found = null; tools.go("search"); }}, input, submit("Search"));
}

async function home(tools) {
  const [told, state] = [await ask("home"), await ask("state")];
  const needs = [];
  for (const each of told.sources) {
    needs.push(el("div", {}, p(wait(count(each.count, "new item")), ` came from \u201c${each.source}\u201d. Keep ${each.count === 1 ? "it or leave it" : "them or leave them"} out.`), acts(link(`Review ${count(each.count, "item")}`, path("review", each.source), needs.length ? "button" : "button main"))));
  }
  if (told.held) needs.push(el("div", {}, p(wait(count(told.held, "item")), " may contain a password or a code. Held apart until you decide."), acts(link("Look at them", "held"))));
  for (const each of told.clashes) needs.push(el("div", {}, p(wait("Two versions"), ` of \u201c${each.title}\u201d. Both are kept until you choose.`), acts(link("Choose", path("clash", each.id)))));
  if (told.problems.length) {
    needs.push(el("div", {}, p(wait(count(told.problems.length + told.more_problems, "file")), " in your notes folder need a look. They were left alone."),
      el("details", {}, el("summary", {}, "Show which"), el("ul", {}, told.problems.map(each => el("li", {}, el("strong", {}, each.path), ": ", each.why)), told.more_problems > 0 && el("li", {}, `and ${told.more_problems} more`)))));
  }
  const input = el("input", {"aria-label": "Quick note", placeholder: "Order more tiles", autocomplete: "off"});
  const saved = el("div");
  const quick = form(async () => {
    saved.replaceChildren();
    const note = await ask("note-new", {text: input.value});
    input.value = "";
    saved.replaceChildren(p(good("Saved. "), link("Open it", path("note", note.id), "")));
    announce("Saved.");
    input.focus();
  }, input, submit("Save", ""));
  quick.className = "quick";
  const left = state.setup && !state.setup.closed && 4 - state.setup.done.length;
  return [
    el("h1", {}, "What do you want to find?"), searchForm(tools),
    el("div", {class: "two"},
      el("div", {class: "stack"},
        left ? panel("Setup", p(`${count(left, "step is", "steps are")} left. You can do ${left === 1 ? "it" : "them"} at any time.`), acts(link("Go on with the setup", "setup/again"), button("Do not show this", async () => { await ask("setup-skip", {step: "all"}); tools.again(); }, "plain"))) : null,
        panel("Needs you", needs.length ? needs : p(good("Nothing waits for you."))),
        panel("Quick note", soft("Write it now. Sort it later."), quick, saved)),
      el("div", {class: "stack"},
        panel("Last notes", told.last.length ? rows(told.last.map(note => noteLink(note))) : soft("There are no notes yet."), acts(link("All notes", "notes"), link("Write a note", "write"))),
        panel("Backup", backupWords(told.backup), acts(link(told.backup.set_up ? "Look at the backup" : "Set up a backup", told.backup.set_up ? "backup" : "backup-setup"))))),
  ];
}

// ---- Search and lists ------------------------------------------------------

/** Show the found words in bold. Only for the eye; the passage stays as it is. */
function marked(passage) {
  const terms = last.words.split(/[^\p{L}\p{N}]+/u).filter(Boolean).map(term => term.toLowerCase());
  return passage.split(/([\p{L}\p{N}]+)/u).map(part => terms.includes(part.toLowerCase()) ? el("mark", {}, part) : part);
}

async function search(tools) {
  const head = [el("h1", {}, "Search"), searchForm(tools, last.words)];
  if (!last.words.trim()) return [...head, soft("Type one or more words. Every word must be in the note.")];
  last.found ||= (await ask("search", {words: last.words, limit: 20})).hits;
  const hits = last.found;
  if (!hits.length) return [...head, el("h2", {}, "Nothing found"), p("Every word must be in the note. Try fewer words, or other ones."), soft("Notes in the archive are not searched. You find those under All notes.")];
  return [...head, el("h2", {}, hits.length === 20 ? "The best 20" : `${count(hits.length, "note")} found`),
    el("div", {class: "narrow"}, rows(hits.map(hit => [noteLink(hit), hit.passage && el("p", {class: "passage soft"}, marked(hit.passage))]))),
    hits.length >= 20 && hits.length % 20 === 0 && acts(button("Show more", async () => { last.found = (await ask("search", {words: last.words, limit: hits.length + 80})).hits; tools.again(); }))];
}

async function notes(tools, which) {
  const archived = which === "archive", told = await ask("notes", {archived});
  const list = rows(told.notes.map(each => row(each)));
  function row(note) { return note.problem ? [el("strong", {}, note.title), soft(note.problem)] : noteLink(note, note.state === "missing" ? "its file was deleted" : undefined); }
  let shown = told.notes.length;
  const more = button("Show more", async () => {
    const next = await ask("notes", {archived, start: shown});
    shown += next.notes.length;
    list.append(...rows(next.notes.map(row)).childNodes);
    if (shown >= next.total || !next.notes.length) more.remove();
  });
  return [back("Home", "home"), el("h1", {}, archived ? "Archive" : "All notes"),
    soft(archived ? "These are hidden, not gone. Open one to bring it back." : `${count(told.total, "note")}.`),
    acts(archived ? link("All notes", "notes") : link("Write a note", "write", "button main"), !archived && link("Archive", "notes/archive")),
    el("div", {class: "narrow"}, told.notes.length ? list : p("Nothing here yet."), shown < told.total && acts(more))];
}

// ---- One note --------------------------------------------------------------

async function note(tools, id) {
  const told = await ask("note", {id});
  const text = el("div", {class: "words"}, words(told.pieces)), active = told.state === "active";
  const where = el("div", {}, soft("Looking at the map."));
  drawWhere(where, tools, id);
  const about = [told.source && `From ${told.source}`, day(told.facts.updated || told.facts.created || told.facts.added)].filter(Boolean).join(", ");
  const details = [
    told.labels.length > 0 && p("Labels: " + told.labels.join(", ")), told.collection && p("Collection: " + told.collection), told.due && p("Due: " + day(told.due)),
    ...Object.entries(told.facts).filter(([key]) => key.startsWith("my.")).map(([key, value]) => p(`${key.slice(3)}: ${value}`)),
  ];
  const refresh = (name, args, say) => async () => { await ask(name, args); announce(say); tools.again(); };
  return el("div", {class: "narrow"},
    back(...tools.from()),
    el("h1", {}, told.title), soft(about),
    told.state === "archived" && el("div", {class: "inset"}, p("This note is in the archive. It is hidden, not gone."), acts(button("Bring it back", refresh("note-back", {id}, "The note is back."), "main"))),
    told.state === "missing" && el("div", {class: "inset"}, p("The file of this note was deleted by another program. This is the last version Recallstead knew."), acts(button("Bring it back", refresh("note-back", {id}, "The note is back."), "main"))),
    active && [told.clash_with && id, ...told.second.map(each => each.id)].filter(Boolean).map(second =>
      el("div", {class: "inset"}, p(wait("This note was changed in two places."), " Both versions are kept until you choose."), acts(link("Look at both", path("clash", second))))),
    told.gone && soft("It is no longer at the place it came from. Your copy stays."),
    text, details,
    acts(active && link("Edit", path("edit", id), "button main"), readButton(() => `${told.title}.\n${text.innerText}`)),
    el("div", {class: "stack gap"},
      panel("Keep it from the assistant", ...keepWords(tools, told)),
      panel("Where it is on the map", where),
      panel("Earlier versions", told.versions.length ? [soft("Each is how the note was until that moment."), rows(told.versions.slice(0, 5).map(version => versionLink(id, version))),
        told.versions.length > 5 && el("details", {}, el("summary", {}, `${told.versions.length - 5} older`), rows(told.versions.slice(5).map(version => versionLink(id, version))))] : soft("There are none. The first change makes one.")),
      panel("Put away", p("The archive hides a note. You can bring it back. Deleting forever cannot be undone."),
        acts(active && button("Archive", async () => { const done = await ask("note-archive", {id}); tell(`\u201c${told.title}\u201d is in the archive.`, tools.undo(done.undo)); tools.go("notes"); }), link("Delete forever", path("delete", "note", id)))),
      soft("The file of this note: notes/" + told.path)));
}

const versionLink = (id, version) => link([el("span", {}, `Version ${version.number}`), el("span", {class: "soft"}, "until " + moment(version.until))], path("version", id, version.number), "rowbtn");

function keepWords(tools, told) {
  const mark = on => async () => {
    const done = await ask("mark", {kind: "note", value: told.id, on});
    tools.again();
    announce(on ? "This note is hidden from any assistant and from all parts now." : done.kept.length ? "The mark on the note is gone, but another mark still hides it." : "The mark is gone. An assistant you connect later may read this note.");
  };
  if (!told.kept.length) {
    return [p("No assistant is connected yet, so none can read this note."), p("Mark the note to keep it hidden: from an assistant you connect later, from parts such as a reading list, and from the map. You still find it with search."), soft("A mark cannot call back what a part has read before."), told.state !== "missing" && acts(button("Keep from assistant", mark(true)))];
  }
  return [p(good("Hidden"), " from any assistant you connect later, from all parts, and from the map. The reason:"), el("ul", {}, told.kept.map(reason => el("li", {}, reason))),
    acts(told.own_mark && told.state !== "missing" ? button("Remove the mark on this note", mark(false)) : link("Look at all marks", "marks"))];
}

async function drawWhere(box, tools, id) {
  let told;
  try { told = await ask("note-map", {id}); } catch (error) { box.replaceChildren(p(wait(error.message))); return; }
  if (!told.groups) { box.replaceChildren(soft("There are no groups on your map yet."), acts(link("Make the first group", "groups"))); return; }
  if (told.off) { box.replaceChildren(p("It is not on the map. " + told.off)); return; }
  const reason = each => el("li", {}, el("strong", {}, each.name), ". ", each.reason, ruleWords(each.rule));
  const answer = el("div");
  const choose = field("Why is it not in \u2026", {tag: "select", choices: told.out.map(group => [group.id, group.name])});
  box.replaceChildren(...[
    told.in.length ? [p("It is in:"), el("ul", {}, told.in.map(reason))] : p(told.unsure.length ? "It is under \u201cNot sure yet\u201d." : "It is not in any group."),
    told.unsure.length > 0 && [p("Not sure:"), el("ul", {}, told.unsure.map(reason))],
    told.out.length > 0 && el("details", {}, el("summary", {}, "Why is it missing in a group?"), choose, acts(button("Tell me why", async () => {
      const why = await ask("map-why", {note: id, group: choose.control.value});
      answer.replaceChildren(p(why.reason + ruleWords(why.rule)));
      announce(answer.textContent);
    })), answer),
    acts(link("Show on the map", told.in.length ? path("map", told.in[0].id) : "map")),
  ].flat().filter(Boolean));
}

async function version(tools, id, number) {
  const told = await ask("note-version", {id, number: Number(number)});
  return el("div", {class: "narrow"}, back("The note as it is now", path("note", id)), el("h1", {}, `${told.title}, version ${number}`), soft("This is an earlier version. The note itself is not changed."),
    el("div", {class: "words"}, words(told.pieces)),
    told.state === "active" && acts(button("Use these words again", async () => { await ask("note-use-version", {id, number: Number(number)}); tell("The note has these words again. The words it had are kept as a version."); tools.go(path("note", id)); }, "main")));
}

// ---- Writing ---------------------------------------------------------------

async function write(tools) {
  const title = field("Title"), text = field("Words", {tag: "textarea"});
  tools.guard(() => title.control.value !== "" || text.control.value !== "");
  return el("div", {class: "narrow"}, back("All notes", "notes"), el("h1", {}, "Write a note"), form(async () => {
    const note = await ask("note-new", {title: title.control.value, text: text.control.value});
    tools.guard(null);
    tools.go(path("note", note.id));
    announce("Saved.");
  }, title, text, acts(submit("Save"))));
}

async function edit(tools, id) {
  const told = await ask("note", {id});
  if (told.state !== "active") throw new Error("This note is in the archive. Open it and bring it back first.");
  const title = field("Title", {value: told.title}), text = field("Words", {tag: "textarea", value: told.text, rows: 14});
  const labels = field("Labels", {value: told.labels.join(", "), hint: "Put a comma between two labels. The map can use them."});
  const collection = field("Collection", {value: told.collection, hint: "One name, such as reading. Some parts only work with one collection."});
  const due = field("Due on", {type: "date", value: told.due});
  const started = text.control.value, before = [title, labels, collection, due].map(each => each.control.value);
  const changed = () => text.control.value !== started || [title, labels, collection, due].some((each, i) => each.control.value !== before[i]);
  tools.guard(changed);
  return el("div", {class: "narrow"}, back("The note", path("note", id)), el("h1", {}, "Edit the note"), form(async () => {
    const details = {};
    [["title", title], ["labels", labels], ["collection", collection], ["due", due]].forEach(([name, each], i) => {
      if (each.control.value !== before[i]) details[name] = name === "labels" ? each.control.value.split(",") : each.control.value;
    });
    if (due.control.validity.badInput) throw new Error("The date is not complete. Fill in day, month and year. Nothing was saved.");
    const words = text.control.value !== started;
    const done = await ask("note-save", {id, details, ...(words ? {before: told.text, text: text.control.value} : {})});
    tools.guard(null);
    if (done.clash) { tools.go(path("clash", done.clash)); announce("This note was changed somewhere else while you wrote. Both versions are kept."); return; }
    tools.go(path("note", id));
    tell(done.now_shared ? "Saved. Take care: the marked label or collection is gone, so an assistant you connect later may read this note." : "Saved. The version before is kept.");
  }, title, text, labels, collection, due, acts(submit("Save"), link("Stop without saving", path("note", id)))));
}

async function clash(tools, id) {
  const told = await ask("clash", {id});
  const settle = (keep, words) => async () => { const done = await ask("settle", {id, keep}); tell(words); tools.go(path("note", done.first)); };
  return [back("Home", "home"), el("h1", {}, "This note has two versions"),
    p("It was changed in two places, for example here and in another program. Nothing is lost: both are kept, and you choose."),
    el("div", {class: "two even"},
      panel("Version 1: what the note says now", el("div", {class: "words"}, words(told.first.pieces))),
      panel("Version 2: the other words", el("div", {class: "words"}, words(told.second.pieces)))),
    acts(button("Keep version 1", settle("first", "Version 1 stays. Version 2 is in the archive."), "main"),
      told.first.state === "active" && button("Keep version 2", settle("second", "Version 2 is the note now. Version 1 is under its earlier versions."), "main"),
      button("Keep both as two notes", settle("both", "Both are notes now."))),
    soft("The version you do not choose is not deleted.")];
}

// ---- Deleting forever ------------------------------------------------------

async function remove(tools, kind, value) {
  const which = kind === "source" ? {source: value} : {ids: [value]}, told = await ask("delete-look", which);
  const home = kind === "source" ? "places" : path("note", value);
  const agree = check("I have read the list. Delete all of it forever.", false);
  return el("div", {class: "narrow"}, back("Go back, delete nothing", home), el("h1", {}, told.count === 1 ? `Delete \u201c${told.notes[0].title}\u201d forever?` : `Delete ${told.count} notes forever?`),
    p(wait("This cannot be undone."), " This is what goes:"),
    told.notes.map(note => el("div", {class: "item"}, el("h2", {}, note.title), el("ul", {}, note.lines.map(line => el("li", {}, line))))),
    told.count > told.notes.length && p(`And the same for ${told.count - told.notes.length} more notes.`),
    stillHeld(told.backup, told.count === 1 ? "this note" : "these notes", told.count > 1),
    p("If there is a real password or code in it, change it where you use it."),
    agree, acts(button(told.count === 1 ? "Delete it forever" : `Delete ${told.count} notes forever`, async () => {
      if (!agree.control.checked) throw new Error("Tick the box first. Nothing was deleted.");
      const done = await ask("delete-now", {...which, seal: told.seal, count: told.count});
      last.found = null;
      if (!done.job) tell(`${count(told.count, "note is", "notes are")} deleted forever.` + (told.backup.at ? ` Your backup of ${moment(told.backup.at)} ${told.backup.sure ? "still holds" : "may still hold"} ${told.count === 1 ? "it" : "them"}.` : ""));
      tools.go(kind === "source" ? "places" : "notes");
    }), link("Go back, delete nothing", home, "button main")));
}

export const screens = {home, search, notes, note, version, write, edit, clash, delete: remove};
