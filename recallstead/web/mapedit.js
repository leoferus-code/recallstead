// Making and changing groups with a form. Nothing counts until it is applied.
import {$, acts, announce, ask, back, button, check, count, el, field, form, p, rows, soft, stage, submit, sure, tell, wait} from "./page.js";

const WORDS = "words";  // title or text: the form shows it as one choice, the map file holds two rules
const simple = [[WORDS, "its title or its words"], ["label", "one of its labels"], ["source", "the place it came from"], ["title", "its title"], ["text", "its words"], ["collection", "its collection"],
  ["created", "the date it was written"], ["added", "the date it came in"], ["updated", "the date it was changed"], ["due", "its due date"], ["type", "its kind of file"], ["links_to", "a note it links to (the id)"], ["my.", "a field of my own"]];
const fields = simple.slice(1);
const dates = ["created", "added", "updated", "due"];
const tests = {contains: "contains", is: "is", is_not: "is not", one_of: "is one of", before: "is before", after: "is after", within_days: "is within so many days", exists: "is filled in"};
const lists = {all: "It must also fit every one of these", any: "It must fit at least one of these", none: "It must not fit any of these"};
const fieldName = name => name.startsWith("my.") ? `my field \u201c${name.slice(3)}\u201d` : simple.find(([key]) => key === name)?.[1] || name;

/** The word of the rule "title or text contains ...", if that is all that `any` holds. */
function wordRule(box) {
  const any = box.any || [], [a, b] = any;
  return any.length === 2 && a.field === "title" && b.field === "text" && [a, b].every(rule => rule.test === "contains" && !rule.if_missing) && a.value === b.value ? a.value : null;
}

/** A rule as the owner could say it. */
function said(rule) {
  const value = Array.isArray(rule.value) ? rule.value.join(", ") : rule.value;
  if (rule.test === "exists") return `${fieldName(rule.field)} is ${rule.value ? "" : "not "}filled in`;
  if (rule.test === "within_days") return `${fieldName(rule.field)} is within ${value} days of today`;
  return `${fieldName(rule.field)} ${tests[rule.test] || rule.test} \u201c${value}\u201d`;
}

/** What belongs in a group, one line for each part. */
function story(box) {
  const word = wordRule(box), all = (box.all || []).map(said), any = word === null ? (box.any || []).map(said) : [], none = (box.none || []).map(said);
  if (word !== null) all.unshift(`its title or its words contain \u201c${word}\u201d`);
  return [all.length && "A note fits when " + all.join(", and "), any.length && (all.length ? "It also needs" : "A note needs") + " at least one of: " + any.join("; "), none.length && "But not when " + none.join(", or ")].filter(Boolean);
}

async function groups(tools, start) {
  const draft = await ask("map-draft");
  const clean = () => JSON.stringify({groups: draft.groups, filters: draft.filters, split_after: draft.split_after}), before = clean();
  let editing = null;
  tools.guard(() => clean() !== before || editing?.());
  const {area, draw} = stage(() => back("Map", "map"));
  const send = () => ({draft: JSON.parse(clean())});
  const newId = kind => { let number = 1; while ([...draft.groups, ...draft.filters].some(box => box.id === kind + number)) number++; return kind + number; };

  const fresh = () => ({id: newId("g"), name: "", parent: null, all: [], any: [], none: [], fresh: true});

  /** Groups that fit what the notes really have. The owner picks, and then tries them. */
  async function suggest() {
    editing = null;
    const have = draft.groups.map(group => JSON.stringify(group.all)), kinds = {source: "Where notes came from", label: "Your labels", collection: "Your collections", title: "Words that many titles share"};
    const ideas = (await ask("map-suggest")).ideas.filter(idea => !have.includes(JSON.stringify([idea.rule])));
    if (!ideas.length) {
      return draw("There is nothing to suggest", p(draft.groups.length ? "Your map has a group for everything I found." : "Your notes have no labels, places or shared words yet. Make a group of your own, or bring in some notes first."), acts(button("Make my own group", () => change(fresh(), "group"), "main"), button("Go back", () => overview())));
    }
    const plain = ideas.filter(idea => idea.kind !== "title").length, boxes = ideas.map(idea => check(`${idea.name}: ${count(idea.count, "note")}`, idea.kind !== "title" || plain < 3));
    draw("Groups that fit your notes", p("Pick the ones you want. Next you see what would happen. Nothing is used yet."), form(async () => {
      const picked = ideas.filter((idea, i) => boxes[i].control.checked);
      if (!picked.length) throw new Error("Pick at least one group first.");
      const before = [...draft.groups];
      for (const idea of picked) draft.groups.push({id: newId("g"), name: idea.name, parent: null, question: "", color: "", all: [idea.rule], any: [], none: []});
      try { await attempt(); } catch (error) { draft.groups = before; throw error; }
    }, Object.entries(kinds).map(([kind, title]) => ideas.some(idea => idea.kind === kind) && el("fieldset", {}, el("legend", {}, title), ideas.map((idea, i) => idea.kind === kind && [boxes[i], el("p", {class: "hint"}, "Such as: " + idea.titles.join(", "))]))),
    acts(submit("Show me what would happen"), button("Go back", () => overview()))));
  }

  function overview(focus) {
    editing = null;
    const inside = parent => draft.groups.filter(group => (group.parent ?? null) === parent);
    const show = (parent, depth) => inside(parent).flatMap((group, i, all) => [line(group, "group", depth, i, all), ...show(group.id, depth + 1)]);
    const move = (list, box, other) => () => { const a = list.indexOf(box), b = list.indexOf(other); [list[a], list[b]] = [list[b], list[a]]; overview(box.id); announce(`${box.name} moved.`); };
    function line(box, kind, depth, i, all) {
      const list = kind === "group" ? draft.groups : draft.filters;
      const rules = story(box);
      const made = el("div", {class: "item", id: "box-" + box.id}, el("h2", {}, box.name), depth > 0 && soft("Inside " + draft.groups.find(each => each.id === box.parent).name),
        rules.length ? rules.map(line => p(line + ".")) : soft("A heading. It has no rules and shows what is inside it."),
        acts(button("Change", () => change(box, kind), "", box.name), i > 0 && button("Up", move(list, box, all[i - 1]), "", box.name), i < all.length - 1 && button("Down", move(list, box, all[i + 1]), "", box.name),
          button("Remove", async () => {
            const kids = draft.groups.filter(each => each.parent === box.id);
            if (!await sure(`Remove \u201c${box.name}\u201d?`, kids.length ? `The groups inside it move up one step: ${kids.map(each => each.name).join(", ")}. No note is changed.` : "No note is changed.", "Remove it")) return;
            for (const kid of kids) kid.parent = box.parent ?? null;
            list.splice(list.indexOf(box), 1);
            overview();
            announce("Removed. It counts when you apply the changes.");
          }, "", box.name)));
      if (depth > 0) made.style.marginLeft = `${Math.min(depth, 3) * 18}px`;
      return made;
    }
    const changed = clean() !== before;
    draw("Change the groups",
      p(draft.groups.length ? "Changes count only after you tried them and said yes." : "A group holds the notes that fit it. Make the first one."),
      changed && p(wait("Not applied yet.")),
      acts(changed && button("Try the changes", attempt, "main"), button("Add a group", () => change(fresh(), "group"), changed ? "" : "main"), button("Suggest groups", suggest),
        changed && button("Forget the changes", async () => { if (await sure("Forget all changes?", "The map stays as it was.", "Forget them")) { tools.guard(null); tools.go("groups"); } })),
      show(null, 0),
      el("h2", {class: "gap"}, "Filters"), soft("A filter is a set of rules that can narrow any group, such as \u201cFrom my folder\u201d."),
      draft.filters.map((box, i, all) => line(box, "filter", 0, i, all)), acts(button("Add a filter", () => change({id: newId("f"), name: "", all: [], any: [], none: [], fresh: true}, "filter"))),
      draft.undo && !changed && acts(button("Go back to the map before this one", async () => {
        if (!await sure("Go back to the earlier map?", "Doing this once more brings the present one back.", "Go back to it", "Keep this one")) return;
        await ask("map-undo");
        tell("The earlier map is in use again.");
        tools.go("map");
      })));
    if (focus) $("button", document.getElementById("box-" + focus) || area)?.focus();
  }

  function change(box, kind, about) {
    const name = field("Name", {value: box.name, placeholder: "Pottery"});
    const under = new Set([box.id]);  // a group cannot be inside itself
    for (let grew = true; grew;) { grew = false; for (const each of draft.groups) if (under.has(each.parent) && !under.has(each.id)) { under.add(each.id); grew = true; } }
    const parent = kind === "group" && field("Put this group inside", {tag: "select", value: box.parent ?? "", choices: [["", "Nothing, it is at the top"], ...draft.groups.filter(each => !under.has(each.id)).map(each => [each.id, each.name])]});
    const question = kind === "group" && field("A question to show inside it (you can leave this empty)", {value: box.question || "", placeholder: "Which kind of test?"});

    // The first rule stands alone. Everything else is under "More choices".
    const word = wordRule(box), [lead, ...others] = word === null ? box.all || [] : [null, ...box.all];
    const first = ruleLine(word !== null || box.fresh ? {field: WORDS, test: "contains", value: word ?? ""} : lead ?? {field: "", test: "is", value: ""}, draft, true);
    const parts = {all: ruleList("all", others, draft), any: ruleList("any", word === null ? box.any || [] : [], draft), none: ruleList("none", box.none || [], draft)};
    const known = Boolean(others.length || parts.any.raw().length || box.none?.length || box.parent || box.question || lead?.if_missing || first.empty());
    const raw = () => JSON.stringify([name.control.value, parent && parent.control.value, question && question.control.value, first.raw(), ...Object.values(parts).map(part => part.raw())]), before = raw();
    editing = () => raw() !== before;
    draw(box.fresh ? `New ${kind}` : `Change \u201c${box.name}\u201d`, about && p(about), form(async () => {
      if (!name.control.value.trim()) throw new Error("Give it a name first.");
      const made = {...box, name: name.control.value.trim(), ...(parent ? {parent: parent.control.value || null, question: question.control.value.trim()} : {})};
      for (const [part, list] of Object.entries(parts)) made[part] = list.values();
      const rule = first.empty() ? null : first.rule();
      if (rule?.field === WORDS) {
        if (made.any.length) throw new Error("\u201cIts title or its words\u201d cannot stand together with \u201cat least one of these\u201d. Pick \u201cits title\u201d or \u201cits words\u201d in the first rule.");
        made.any = ["title", "text"].map(each => ({field: each, test: "contains", value: rule.value, if_missing: null}));
      } else if (rule) made.all.unshift(rule);
      if (kind === "filter" && !Object.keys(lists).some(part => made[part].length)) throw new Error("A filter needs at least one rule.");
      delete made.fresh;
      const list = kind === "group" ? draft.groups : draft.filters, at = list.indexOf(box);
      if (at < 0) list.push(made); else list[at] = made;
      overview();
    }, name, el("fieldset", {}, el("legend", {}, kind === "group" ? "A note goes in this group when \u2026" : "A note fits this filter when \u2026"), first.box),
    el("details", {open: known}, el("summary", {}, "More choices"), first.missing, Object.values(parts).map(part => part.box), parent, question),
    acts(submit("Done"), button("Cancel", () => overview(box.fresh ? null : box.id)))), soft("Capitals do not matter."));
  }

  async function attempt() {
    const told = await ask("map-try", send());
    const moved = move => [el("strong", {}, move.title), move.leaves.length > 0 && el("div", {}, "Leaves: " + move.leaves.join(", ")), move.enters.length > 0 && el("div", {}, "Goes to: " + move.enters.join(", "))];
    draw("What would change", p(told.count ? `${count(told.count, "note")} would move.` : "No note would move."), soft("Nothing is changed yet."),
      told.moves.length > 0 && rows(told.moves.slice(0, 4).map(moved)),
      told.moves.length > 4 && el("details", {}, el("summary", {}, `Show the other ${told.count - 4}`), rows(told.moves.slice(4).map(moved)), told.count > told.moves.length && soft(`And ${told.count - told.moves.length} more.`)),
      draft.remarks && p(wait("Your map file has remarks (lines with #)."), " They are not in the new file. The old file is kept in choices/map-history."),
      acts(button("Use this map", async () => {
        await ask("map-apply", send());
        tools.guard(null);
        tell("The new map is in use. The old one is kept.", async () => { await ask("map-undo"); announce("The earlier map is back."); tools.again(); });
        tools.go("map");
      }, "main"), button("Change more", () => overview())));
  }

  if (start === "suggest") await suggest();
  else if (start === "example") change({...fresh(), name: "Ideas", any: ["title", "text"].map(each => ({field: each, test: "contains", value: "idea", if_missing: null}))}, "group", "This is an example. It holds every note with the word \u201cidea\u201d. Change the name and the word to something from your own notes.");
  else if (start === "new") change(fresh(), "group");
  else overview();
  return area;
}

/** The fields of one rule. The simple one offers "title or words", and nothing at all. */
function ruleLine(known, names, easy) {
  const mine = known.field.startsWith("my."), choices = easy ? [...simple, ["", "(no rule here)"]] : fields;
  const what = field("Look at", {tag: "select", choices, value: mine ? "my." : known.field}), own = field("Name of my field", {value: mine ? known.field.slice(3) : "", placeholder: "room"});
  if (easy) $("label", what).className = "unseen";  // the sentence above says it already
  const test = el("div"), value = el("div");
  const missing = field(easy ? "If a note does not have what the first rule looks at" : "If a note does not have this", {tag: "select", choices: [["", "Decide the usual way"], ["no", "It does not fit"], ["not-sure", "Not sure"]], value: known.if_missing || ""});
  const empty = () => what.control.value === "";
  const redraw = (keep, given) => {
    const key = what.control.value, isDate = dates.includes(key);
    let choices = Object.entries(tests).filter(([test]) => key === WORDS ? test === "contains" : isDate ? test !== "contains" : key === "my." || !["before", "after", "within_days"].includes(test));
    if (key === "label" || key === "source" || key === "collection") choices.sort(([a], [b]) => (b === "is") - (a === "is"));  // the usual test first
    if (!tests[keep]) choices = [...choices, [keep, keep]];  // a test of another map logic
    const chosen = field("Test", {tag: "select", choices, value: choices.some(([test]) => test === keep) ? keep : choices[0][0], onchange: () => revalue("")});
    if (easy) $("label", chosen).className = "unseen";
    test.replaceChildren(chosen);
    test.control = chosen.control;
    own.hidden = key !== "my.";
    value.hidden = empty();
    test.hidden = empty() || key === WORDS;  // there is only one test for words
    missing.hidden = empty() || key === WORDS;
    revalue(given);
  };
  const revalue = given => {
    const key = test.control.value, isDate = dates.includes(what.control.value) || ["before", "after"].includes(key);
    const suggest = key !== "one_of" && {label: names.labels, source: names.places}[what.control.value];
    const made = key === "exists" ? field("Answer", {tag: "select", choices: [["yes", "Yes"], ["no", "No"]], value: given === false ? "no" : "yes"})
      : key === "within_days" ? field("Days", {type: "number", min: 0, value: given, placeholder: "90"})
      : field(key === "one_of" ? "These, with commas between" : what.control.value === WORDS ? "contains this word" : key === "contains" ? "This word" : "This", {type: isDate && key !== "one_of" ? "date" : "text", value: Array.isArray(given) ? given.join(", ") : given, placeholder: key === "contains" ? "glaze" : null});
    if (suggest?.length) {
      const id = made.control.id + "s";
      made.control.setAttribute("list", id);
      made.append(el("datalist", {id}, suggest.map(each => el("option", {value: each}))));
    }
    value.replaceChildren(made);
    value.control = made.control;
  };
  what.control.addEventListener("change", () => redraw(what.control.value === "label" || what.control.value === "source" ? "is" : test.control.value, ""));
  redraw(known.test, known.value);
  return {
    box: el("div", {class: "rule"}, el("div", {}, what, own), test, value), missing, empty, control: what.control,
    raw: () => [what, own, test, value, missing].map(each => each.control.value),
    rule: () => {
      const name = what.control.value === "my." ? "my." + own.control.value.trim() : what.control.value, key = test.control.value, given = value.control.value.trim();
      if (value.control.validity?.badInput || (key !== "exists" && !given)) throw new Error(`The rule about ${fieldName(name)} is not complete. Fill it in, or remove it.`);
      return {field: name, test: key, value: key === "exists" ? given === "yes" : key === "within_days" ? Number(given) : key === "one_of" ? given.split(",").map(each => each.trim()).filter(Boolean) : given, if_missing: key === "exists" || name === WORDS ? null : missing.control.value || null};
    },
  };
}

/** The rules of one kind under "More choices". */
function ruleList(part, rules, names) {
  const box = el("fieldset", {}, el("legend", {}, lists[part])), holder = el("div"), made = [];
  const add = rule => {
    const entry = ruleLine(rule || {field: "label", test: "is", value: ""}, names, false);
    entry.box.append(button("Remove this rule", () => { made.splice(made.indexOf(entry), 1); entry.box.remove(); $("button", box).focus(); }, "plain"), el("details", {}, el("summary", {}, "When it is not known"), entry.missing));
    made.push(entry);
    holder.append(entry.box);
    return entry.control;
  };
  rules.forEach(rule => add(rule));
  box.append(holder, button("Add a rule", () => add().focus()));
  return {box, raw: () => made.map(entry => entry.raw()), values: () => made.map(entry => entry.rule())};
}

export const screens = {groups};
