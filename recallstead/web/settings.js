// Settings: parts (modules) and their panels, marks, and the way to everything else.
import {$, acts, announce, ask, back, button, check, count, el, field, folderField, form, good, link, p, panel, path, rows, soft, submit, sure, tell, wait} from "./page.js";
import {backupWords} from "./backup.js";
import * as places from "./places.js";

const partState = part => part.on ? good("On.") : part.why_off ? wait("Off.") : el("span", {class: "soft"}, "\u25cb Off.");
const leaves = part => part.lines.at(-1)?.replace("What leaves your computer:", "Leaves this computer:") || "";

async function settings() {
  const [told, backup, state] = [await ask("parts"), await ask("backup"), await ask("state")];
  return [el("h1", {}, "Settings"), soft("Almost everything here can be changed back. What cannot is marked."),
    el("div", {class: "two"},
      panel("Parts", rows([
        [el("strong", {}, "Mind map"), el("br"), good("On."), ` ${told.own_logic ? "Another part does the sorting." : "Reads your notes. Nothing leaves this computer."}`],
        ...told.parts.map(part => [el("strong", {}, part.name), el("br"), partState(part), " " + leaves(part), acts(link("Open", path("part", part.id)))]),
        [el("strong", {}, "Assistant"), el("br"), el("span", {class: "soft"}, "\u25cb Not in this version yet.")],
      ]), acts(link("Add a part", "add-part"))),
      el("div", {class: "stack"},
        panel("Places notes come from", p("Folders and other places you bring notes in from."), acts(link("Look at the places", "places"))),
        panel("Backup", backupWords(backup), acts(link("Backup", "backup"))),
        panel("Kept from the assistant", p("Marks on notes, labels, collections and places."), acts(link("Look at the marks", "marks"))),
        panel("Activity", p("What happened, and undo."), acts(link("Look at the activity", "activity"))),
        panel("Your files", p("Your notes are plain text files. You can open or take them at any time. They are here:"), el("pre", {}, state.home + "/brain/notes"))))];
}

// ---- Parts -----------------------------------------------------------------

async function part(tools, id) {
  const {parts} = await ask("parts"), told = parts.find(each => each.id === id);
  if (!told) throw new Error("You do not have this part.");
  const {fields, values} = places.settingFields(told.settings);
  const area = el("div");
  const change = (name, args, say) => async () => { await ask(name, args); announce(say); tools.again(); };
  const logic = told.kind === "map-logic";
  return el("div", {class: "narrow"}, back("Settings", "settings"), el("h1", {}, told.name), p(partState(told), ` Version ${told.version}.`), told.why_off && p(told.why_off),
    el("div", {class: "inset"}, told.lines.map(line => p(line))),
    told.sources.length > 0 && p("It brings in notes from: " + told.sources.join(", ") + "."),
    acts(...(told.on ? told.panels.map(name => button(told.panels.length === 1 ? "Open it" : `Open ${name}`, async () => { drawOutcome(area, told, await ask("part-panel", {id, panel: name})); $("h2", area).focus(); }, "main")) : []),
      told.kind === "connector" && link("Places", "places"),
      logic ? !told.job && button("Let it sort the map", async () => { const done = await ask("part-use", {id}); tell(done.differ === null ? "It sorts the map now." : `It sorts the map now. ${count(done.differ, "answer")} changed.`); tools.again(); })
        : button(told.on ? "Switch off" : "Switch on", change("part-switch", {id, on: !told.on}, told.on ? "It is off. Nothing was deleted." : "It is on."))),
    logic && told.job && [p("It sorts your map now."), acts(button("Use the usual sorting again", async () => { await ask("part-use", {id: "map-logic"}); tell("The usual sorting is back."); tools.again(); }))],
    area,
    el("div", {class: "stack gap"},
      told.keys.length > 0 && panel("Keys", soft("A key is kept on this computer, private to your account, but not locked. It is not in backups."), told.keys.map(name => {
        const key = field(`Key: ${name}`, {type: "password", autocomplete: "off"});
        return form(async () => { await ask("part-key", {id, name, value: key.control.value}); tell(key.control.value ? "The key is saved." : "The key is removed."); tools.again(); }, p(told.keys_missing.includes(name) ? wait("Not given yet.") : good("Saved. Type a new one to change it, or save an empty one to remove it.")), key, acts(submit("Save the key", "")));
      })),
      fields.length > 0 && panel("Its settings", form(async () => { await ask("part-set", {id, values: values()}); tell("Saved."); }, fields, acts(submit("Save", "")))),
      panel("Remove it", p("The part, its keys and its screens go. The notes it made stay. Its settings are kept for 30 days."), acts(button("Remove this part", async () => {
        if (!await sure(`Remove \u201c${told.name}\u201d?`, told.sources.length ? `These places stop with it: ${told.sources.join(", ")}. Their notes stay.` : "Its notes stay.", "Remove it")) return;
        await ask("part-remove", {id});
        tell("The part is removed. Its notes stay.");
        tools.go("settings");
      })))));
}

async function addPart(tools) {
  const told = await ask("parts"), {why_not} = await ask("box");
  const area = el("div"), folder = folderField("Folder of the part", {hint: "A folder with a file named module.toml in it."});
  const look = async args => {
    const seen = await ask("part-look", args);
    area.replaceChildren(el("div", {class: "panel gap"}, el("h2", {tabindex: -1}, `${seen.have ? "Update" : "Add"} \u201c${seen.name}\u201d, version ${seen.version}?`), seen.lines.map(line => p(line)),
      seen.have && (seen.grown.length ? [p(wait(`It asks for more than version ${seen.have}, which you have:`)), el("ul", {}, seen.grown.map(line => el("li", {}, line)))] : p(good(`It asks for nothing new, compared with version ${seen.have}.`))),
      soft("It is tested with made-up notes first. This can take a few seconds."),
      acts(button(seen.have ? "Update it" : "Add it", async () => { await ask("part-add", {token: seen.token}); tell("It passed its test. It is ready."); tools.go(seen.kind === "connector" ? "add-place" : path("part", seen.id)); }, "main"), button("No", () => area.replaceChildren()))));
    $("h2", area).focus();
  };
  return el("div", {class: "narrow"}, back("Settings", "settings"), el("h1", {}, "Add a part"), p("A part does one extra job. Before you add one, you see what it can read and change, and what leaves your computer."),
    panel("Comes with Recallstead", told.offers.length ? rows(told.offers.map(each => [el("strong", {}, each.name), p(each.problem || each.summary), !each.problem && button("Look at it", () => look({name: each.id}), "", each.name)])) : soft("You have all of them.")),
    area,
    el("div", {class: "panel gap"}, el("h2", {}, "From a folder"), why_not ? p(wait("Parts made by others cannot run on this computer."), " They need a closed box, and it does not work here. " + why_not) : p("For a part that someone else made, or that you made yourself. It runs in a closed box."),
      !why_not && form(() => look({folder: folder.control.value}), folder, acts(submit("Look at it", "")))));
}

// ---- Panels of parts -------------------------------------------------------

/** Draw what a part answered. Only the pieces known here are drawn, and all words as plain text. */
function drawOutcome(area, told, found) {
  const run = (command, args) => async () => { drawOutcome(area, told, await ask("part-run", {id: told.id, command, args})); $("h2", area).focus(); };
  const command = each => button(each.text, run(each.command, each.args));
  const item = each => el("div", {}, each.note ? link(each.text, path("note", each.note), "") : each.text, each.buttons && acts(each.buttons.map(one => button(one.text, run(one.command, one.args), "", each.text))));
  const tree = items => el("ul", {class: "tree"}, items.map(each => el("li", {}, item(each), each.items && tree(each.items))));
  const draw = {
    heading: each => el("h3", {}, each.text), text: each => el("p", {class: "passage"}, each.text), list: each => each.items.length ? rows(each.items.map(item)) : soft("Nothing here yet."),
    tree: each => tree(each.items), button: each => acts(command(each)), note: each => p(link(each.text, path("note", each.note), "")), chart,
    form: each => {
      const fields = each.fields.map(one => one.type === "yes-no" ? check(one.label, false) : field(one.label, one.type === "choice" ? {tag: "select", choices: one.options.map(option => [option, option])} : {type: one.type}));
      const args = () => ({...each.args, ...Object.fromEntries(each.fields.map((one, i) => [one.id, one.type === "yes-no" ? (fields[i].control.checked ? "yes" : "no") : fields[i].control.value]))});
      return form(() => run(each.command, args())(), fields, acts(submit(each.text, "")));
    },
  };
  area.replaceChildren(el("div", {class: "panel"}, ...[
    el("h2", {tabindex: -1}, found.panel ? found.panel.title : told.name),
    found.say && p(found.ok ? found.say : wait(found.say)),
    !found.ok && !found.say && p(wait("The part did not finish.")),
    found.panel && found.panel.pieces.map(each => draw[each.piece]?.(each)),
    (found.log.length > 0 || found.complaint) && el("details", {}, el("summary", {}, "What the part wrote down"), el("pre", {}, [...found.log, found.complaint].filter(Boolean).join("\n"))),
  ].flat().filter(Boolean)));
}

function chart(each) {
  const values = each.points.map(point => point.value), top = Math.max(...values, 0), low = Math.min(...values, 0), span = top - low || 1;
  const list = el("ul", {class: "bars"}, each.points.map(point => {
    const bar = el("span", {class: "fill", "aria-hidden": "true"});
    bar.style.width = `${Math.abs(point.value) / Math.max(top, -low, 1e-300) * 100}%`;
    return el("li", {}, `${point.text}: ${point.value}`, each.kind === "bar" && bar);
  }));
  if (each.kind === "bar") return el("div", {}, each.title && el("h3", {}, each.title), list);
  const at = values.map((value, i) => `${10 + i * 580 / Math.max(1, values.length - 1)},${190 - (value - low) / span * 180}`).join(" ");
  return el("div", {}, each.title && el("h3", {}, each.title), el("svg", {class: "map", viewBox: "0 0 600 200", "aria-hidden": "true"}, el("polyline", {points: at, fill: "none", stroke: "currentColor", "stroke-width": 3})), el("details", {open: values.length <= 10}, el("summary", {}, "The numbers"), list));
}

// ---- Marks -----------------------------------------------------------------

async function marks(tools) {
  const told = await ask("marks"), kinds = {note: "Note", label: "Label", collection: "Collection", source: "Place"};
  const kind = field("What do you want to mark?", {tag: "select", choices: [["label", "A label"], ["collection", "A collection"], ["source", "A place notes come from"]]}), value = field("Its name");
  return el("div", {class: "narrow"}, back("Settings", "settings"), el("h1", {}, "Kept from the assistant"),
    p("No assistant is connected yet. What you mark stays hidden from an assistant you connect later, from all parts, and from the map. You still find it with search."), p(`Not hidden now: ${told.shared} of your ${count(told.notes, "note")}.`), soft("A mark cannot call back what a part has read before."),
    told.marks.length ? rows(told.marks.map(mark => el("div", {}, p(el("strong", {}, `${kinds[mark.kind]}: `), mark.kind === "note" ? link(mark.title, path("note", mark.value), "") : mark.title),
      button("Remove the mark", async () => {
        if (mark.kind !== "note" && !await sure("Remove this mark?", "An assistant you connect later, and parts, may then read these notes, unless they have a mark of their own.", "Remove the mark")) return;
        await ask("mark", {kind: mark.kind, value: mark.value, on: false});
        tell("The mark is removed.");
        tools.again();
      }, "", mark.title)))) : p("There are no marks yet."),
    el("div", {class: "panel gap"}, el("h2", {}, "Add a mark"), soft("To mark one note, open that note."), form(async () => {
      if (!value.control.value.trim()) throw new Error("Type the name of the label, collection or place first.");
      await ask("mark", {kind: kind.control.value, value: value.control.value.trim(), on: true});
      tell("It is hidden from any assistant and from all parts now.");
      tools.again();
    }, kind, value, acts(submit("Keep it from the assistant", "")))));
}

export const screens = {settings, part, "add-part": addPart, marks, ...places.screens};
