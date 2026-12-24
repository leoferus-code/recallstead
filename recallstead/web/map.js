// The map: circles around a center, and the same map as a list. Each tap narrows what is shown.
import {acts, ask, back, button, count, el, field, form, link, p, panel, path, rows, ruleWords, soft, submit, wait} from "./page.js";
import {noteLink} from "./notes.js";

const ROUND = 8;  // more circles would be too small to read

/** Cut a name into two short lines, so that it fits in a circle. */
function lines(name, room) {
  const found = [];
  for (const word of name.split(/\s+/)) {
    if (found.length && (found.at(-1) + " " + word).length <= room) found[found.length - 1] += " " + word;
    else found.push(word);
  }
  const cut = found.slice(0, 2).map(line => line.length > room ? line.slice(0, room - 1) + "\u2026" : line);
  if (found.length > 2 && !cut[1].endsWith("\u2026")) cut[1] = cut[1].slice(0, room - 1) + "\u2026";
  return cut;
}

function circles(center, spots) {
  const cx = 320, cy = 300, far = 190, size = Math.min(88, spots.length > 1 ? far * Math.sin(Math.PI / spots.length) - 5 : 88), room = Math.floor(size / 6.3);
  const at = spots.map((_, i) => { const turn = -Math.PI / 2 + i * 2 * Math.PI / spots.length; return [cx + far * Math.cos(turn), cy + far * Math.sin(turn)]; });
  const middle = lines(center, 11);
  const ys = at.map(([, y]) => y), top = Math.min(cy - 72, ...ys.map(y => y - size)) - 6, bottom = Math.max(cy + 72, ...ys.map(y => y + size)) + 6;
  return el("svg", {class: "map", viewBox: `42 ${top} 556 ${bottom - top}`, role: "group", "aria-label": "Map of your groups"},
    at.map(([x, y]) => el("line", {class: "spoke", x1: cx, y1: cy, x2: x, y2: y})),
    el("g", {class: "mid"}, el("circle", {cx, cy, r: 72}), middle.map((line, i) => el("text", {x: cx, y: cy + 7 + (i - (middle.length - 1) / 2) * 26}, line))),
    spots.map((spot, i) => {
      const [x, y] = at[i], name = lines(spot.name, room), open = () => { location.hash = spot.to; };
      return el("g", {class: "b" + (spot.unsure ? " unsure" : ""), tabindex: 0, role: "link", "aria-label": `${spot.name}, ${count(spot.count, "note")}`, onclick: open, onkeydown: event => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); open(); } }},
        el("circle", {cx: x, cy: y, r: size}), name.map((line, n) => el("text", {x, y: y + (name.length === 1 ? 0 : n * 25 - 14)}, line)), el("text", {class: "n", x, y: y + (name.length === 1 ? 28 : 38)}, count(spot.count, "note")));
    }));
}

async function map(tools, ...steps) {
  const told = await ask("map", {steps});
  const change = acts(link("Change these groups", "groups"), link("Why is a note missing?", steps.length ? path("why", steps.at(-1)) : "why", "button plain"));
  if (told.empty) {
    return [el("h1", {}, "Map"), p("The map shows your notes in groups that you make. You say what belongs in a group, for example every note with the label \u201cpottery\u201d."), soft("The map never changes a note. Nothing is used before you say yes, and you can undo it."),
      el("div", {class: "stack narrow"},
        panel("Use what your notes have", p("Recallstead looks at your notes and suggests groups, for example one for each folder you brought in, each label, or a word that many titles share. You see them first."), acts(link("Suggest groups for me", "groups/suggest", "button main"))),
        panel("Change a small example", p("You start with one finished group and change it to fit your notes."), acts(link("Show me an example", "groups/example"))),
        panel("Start with nothing", p("You make your first group yourself."), acts(link("Make my own group", "groups/new"))))];
  }
  const name = told.path.at(-1)?.name || "My notes", question = told.path.at(-1)?.question;
  const spots = told.inner.map(group => ({...group, to: "#" + path("map", ...steps, group.id)}));
  if (told.unsure) spots.push({name: "Not sure yet", count: told.unsure, unsure: true, to: "#" + path("map-notes", "unsure", ...steps)});
  if (told.nowhere) spots.push({name: "Not in any group", count: told.nowhere, to: "#" + path("map-notes", "nowhere")});
  const round = spots.slice(0, ROUND), more = spots.length - round.length;
  const trail = el("nav", {class: "trail", "aria-label": "Your steps"}, ["My notes", ...told.path.map(step => step.name)].map((words, i, all) => i === all.length - 1 ? el("strong", {"aria-current": "step"}, words) : [link(words, path("map", ...steps.slice(0, i)), "button plain"), el("span", {"aria-hidden": "true"}, "\u203a")]));
  const inWords = panel(steps.length ? `Inside ${name}` : "The same map as a list",
    spots.length ? rows(spots.map(spot => [link([spot.unsure ? wait(spot.name) : el("span", {}, spot.name), el("span", {class: "soft"}, count(spot.count, "note"))], spot.to.slice(1), "rowbtn"), spot.split && soft("This group is getting big. You could split it.")])) : soft("There are no groups inside this one."));
  const step = each => link([el("span", {}, each.name), el("span", {class: "soft"}, count(each.count, "note"))], path("map", ...steps, each.id), "rowbtn");
  const further = steps.length > 0 && told.more.length > 0 && panel("Narrow it more", soft("Only notes that also fit your next step stay."), rows(told.more.slice(0, 30).map(step)));
  const filters = !steps.length && told.more.some(each => each.kind === "filter") && panel("Filters", rows(told.more.filter(each => each.kind === "filter").map(step)));
  const hits = steps.length > 0 && panel(count(told.fits, "note fits", "notes fit"), told.total ? noteRows(told, told.path, start => ask("map", {steps, start})) : p("Nothing here yet."));
  return [el("h1", {}, "Map"), soft(question || "Tap a circle to look inside. Each tap narrows what you see."), told.problem && p(wait(told.problem)), trail,
    el("div", {class: "two"}, el("div", {class: "stack"}, spots.length > 0 && el("div", {}, circles(name, round), more > 0 && soft(`${more} more in the list.`)), hits), el("div", {class: "stack"}, inWords, further, filters, change))];
}

/** Notes with the button "Why is this here?" for the steps that led here. */
function noteRows(told, near, further) {
  const row = note => {
    const answer = el("p", {class: "hint", role: "status"});
    return [noteLink(note), note.reasons.map(reason => soft(reason)), near.length > 0 && button("Why is this here?", async () => {
      const said = [];
      for (const step of near) { const why = await ask("map-why", {note: note.id, group: step.id}); said.push(`${step.name}: ${why.reason}${ruleWords(why.rule)}`); }
      answer.textContent = said.join(" ");
    }, "plain", note.title), near.length > 0 && answer];
  };
  const list = rows(told.notes.map(row));
  let shown = told.notes.length;
  const more = button("Show more", async () => {
    const next = await further(shown);
    shown += next.notes.length;
    list.append(...rows(next.notes.map(row)).childNodes);
    if (shown >= next.total || !next.notes.length) more.remove();
  });
  return [list, shown < told.total && acts(more)];
}

async function mapNotes(tools, which, ...steps) {
  const told = await ask("map", {steps, list: which}), unsure = which === "unsure";
  return el("div", {class: "narrow"}, back("Map", path("map", ...steps)), el("h1", {}, unsure ? "Not sure yet" : "Not in any group"),
    p(unsure ? "Something your rules ask for is not known for these notes. The reason is with each note." : "No group fits these notes. You can add a group, or a label to the note."),
    told.total ? noteRows(told, [], start => ask("map", {steps, list: which, start})) : p("Nothing here."), acts(link("Change the groups", "groups")));
}

async function why(tools, group) {
  const draft = await ask("map-draft"), boxes = [...draft.groups, ...draft.filters];
  if (!boxes.length) return [el("h1", {}, "Why is a note missing?"), p("There are no groups yet."), acts(link("Make the first group", "groups", "button main"))];
  const find = field("Which note? Type a word from it.", {type: "search"}), answer = el("div", {role: "status"}), choose = el("div");
  const where = field("In which group?", {tag: "select", choices: boxes.map(box => [box.id, box.name]), value: boxes.some(box => box.id === group) ? group : boxes[0].id});
  const list = async () => {
    const {notes} = await ask("titles", {words: find.control.value});
    answer.replaceChildren();
    if (!notes.length) { choose.replaceChildren(p("No note has all these words.")); return; }
    choose.replaceChildren(field("Pick the note", {tag: "select", choices: notes.map(note => [note.id, note.title])}), acts(button("Tell me why", async () => {
      const told = await ask("map-why", {note: choose.querySelector("select").value, group: where.control.value});
      const start = {in: "It is there.", out: "It is not there.", "not-sure": "Not sure.", "not-on-map": "It is not on the map."}[told.answer];
      answer.replaceChildren(p(el("strong", {}, start), ` ${told.reason}`, ruleWords(told.rule)));
    }, "main")));
  };
  await list();
  return el("div", {class: "narrow"}, back("Map", "map"), el("h1", {}, "Why is a note missing?"), where, form(list, find, acts(submit("Find it", ""))), choose, answer);
}

export const screens = {map, "map-notes": mapNotes, why};
