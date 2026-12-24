// Places that notes come from: setting one up, looking first, and bringing everything in.
import {acts, announce, ask, back, button, check, count, el, field, folderField, form, good, jobTold, link, p, panel, path, rows, soft, stage, submit, sure, tell, wait} from "./page.js";

/** Fields for the settings of a part or place. values() gives them in the right kind. */
export function settingFields(settings) {
  const fields = settings.map(each => {
    if (each.type === "yes-no") return check(each.label, each.value === true);
    if (each.type === "folder") return folderField(each.label, {value: each.value || ""});
    if (each.type === "choice") return field(each.label, {tag: "select", value: each.value, choices: each.options.map(option => [option, option])});
    return field(each.label, {type: each.type === "number" ? "number" : "text", step: each.type === "number" ? "any" : null, value: each.value ?? ""});
  });
  const values = () => Object.fromEntries(settings.map((each, i) => {
    const control = fields[i].control;
    return [each.id, each.type === "yes-no" ? control.checked : each.type === "number" ? (control.value === "" ? null : Number(control.value)) : control.value];
  }));
  return {fields, values};
}

/** From nothing to items in the review tray. done(name) is called at the end. */
export async function bringIn({draw}, tools, done) {
  const {kinds} = await ask("places");
  if (!kinds.length) return allow();
  choose(kinds);

  async function allow() {
    const part = (await ask("parts")).parts.find(each => each.id === "folder");
    if (part) return draw("The folder part is switched off", p("It reads a folder that you pick."), acts(button("Switch it on", async () => { await ask("part-switch", {id: "folder", on: true}); await bringIn({draw}, tools, done); }, "main")));
    const seen = await ask("part-look", {name: "folder"});
    draw("May Recallstead read a folder?", p("To bring in files, Recallstead uses a small helper. It only reads the folder that you pick next."), el("div", {class: "inset"}, seen.lines.map(line => p(line))),
      acts(button("Allow this", async () => { announce("It is tested first. This takes a few seconds."); await ask("part-add", {token: seen.token}); await bringIn({draw}, tools, done); }, "main")), soft("It is tested first. This takes a few seconds."));
  }

  function choose(kinds) {
    let kind = kinds.find(each => each.id === "folder") || kinds[0], made;
    const area = el("div"), fill = () => { made = settingFields(kind.settings); area.replaceChildren(...made.fields); };
    const which = kinds.length > 1 && field("What kind of place?", {tag: "select", value: kind.id, choices: kinds.map(each => [each.id, each.name]), onchange: event => { kind = kinds.find(each => each.id === event.target.value); fill(); }});
    fill();
    draw("Which folder do you want to bring in?", p("Your files stay where they are. They are only read. First you see a few of them, and nothing is saved yet."), form(async () => {
      const place = await ask("place-add", {part: kind.id, settings: made.values()});
      await look(place.name);
    }, which, area, acts(submit("Look inside"))));
  }

  async function look(name) {
    const told = await ask("place-preview", {name});
    const other = button("Choose another folder", async () => { await ask("place-remove", {name}); await bringIn({draw}, tools, done); }, told.items.length ? "" : "main");
    draw(told.items.length ? "Is this the right folder?" : "There is nothing to bring in", p(el("strong", {}, told.say)),
      told.items.length > 0 && [p(told.items.length === 10 ? "Here are ten of them:" : "Here they are:"), rows(told.items.map(item => el("div", {}, el("strong", {}, item.title), item.place !== item.title && el("div", {class: "soft"}, item.place), item.start && el("div", {}, item.start)))),
        p("They go to Review first. Nothing becomes a note until you say so.")],
      told.problems.length > 0 && el("details", {}, el("summary", {}, `${count(told.problems.length, "file")} cannot be taken`), el("ul", {}, told.problems.map(each => el("li", {}, `${each.place}: ${each.why}`)))),
      acts(told.items.length > 0 && button("Bring them in", async () => { await ask("place-pull", {name}); running({draw}, tools, done); }, "main"), other));
  }
}

export function running({draw}, tools, done) {
  draw("Bringing in your files", p("You see at the top how it goes. You can also leave this page; it goes on."));
  tools.afterJob(job => {
    if (job.state === "failed") return draw("It did not work", jobTold(job), acts(button("Try again", async () => { await ask("place-pull", {name: job.about}); running({draw}, tools, done); }, "main"), button("Go on without it", () => done(job.about))));
    draw.last("Your files are here", jobTold(job), acts(button("Go on", () => done(job.about), "main")));
  });
}

// ---- The list of places ----------------------------------------------------

async function places(tools) {
  const told = await ask("places");
  const act = (name, args, say) => async () => { const done = await ask(name, args); if (!done?.job) tell(say, done?.undo && tools.undo(done.undo)); tools.again(); };
  return el("div", {class: "narrow"}, back("Settings", "settings"), el("h1", {}, "Places notes come from"), p("Recallstead looks at a place only when you ask it to."), acts(link("Add a place", "add-place", "button main")),
    told.places.map(place => {
      const name = place.name, box = settingFields(place.settings);
      return el("div", {class: "item"}, el("h2", {}, name),
        p(place.from_part ? "Suggestions from a part. They always wait for you." : place.set_up ? place.settings.filter(each => each.value).map(each => `${each.label} ${each.value === true ? "Yes" : each.value}`).join(". ") : "This place is not set up any more. Its notes stayed."),
        p(count(place.notes, "note") + (place.waiting ? `, ${count(place.waiting, "item")} in Review` : "") + "."),
        place.trusted && p(wait("Trusted."), " New items become notes without asking you."), place.kept && p(good("Kept from the assistant.")),
        place.set_up && acts(place.commands.includes("pull") && button("Look for new items", async () => { await ask("place-pull", {name}); scrollTo(0, 0); }, "", name), place.waiting > 0 && link("Review", path("review", name))),
        el("details", {}, el("summary", {}, "More for this place"),
          place.set_up && place.settings.length > 0 && form(async () => { const done = await ask("place-set", {name, settings: box.values()}); tell(done.say); tools.again(); }, box.fields, acts(submit("Save these settings", ""))),
          acts(!place.from_part && button(place.trusted ? "Stop trusting it" : "Trust this place", async () => {
            if (!place.trusted && !await sure(`Trust \u201c${name}\u201d?`, "New items from there become notes without asking you. The check for passwords still runs.", "Trust it")) return;
            await act("place-trust", {name, on: !place.trusted}, place.trusted ? "New items go to Review again." : "It is trusted now.")();
          }), button(place.kept ? "Remove the mark" : "Keep all of it from the assistant", act("mark", {kind: "source", value: name, on: !place.kept}, place.kept ? "The mark is removed." : "All notes from there are hidden from any assistant and from all parts."))),
          acts(place.set_up && button("Remove this place", async () => {
            if (await sure(`Remove \u201c${name}\u201d?`, "Recallstead forgets where it is. The notes that came from it stay. After that you can put them in the archive or delete them.", "Remove it")) await act("place-remove", {name}, "The place is removed. Its notes stay.")();
          }), place.notes > 0 && button(`Archive its ${count(place.notes, "note")}`, act("archive-source", {source: name}, "They are in the archive.")), place.notes > 0 && link("Delete its notes forever", path("delete", "source", name)))));
    }),
    !told.places.length && p("There are no places yet."));
}

async function addPlace(tools) {
  const {area, draw} = stage(() => back("Places", "places"));
  if (tools.job()?.state === "running" && tools.job().kind === "import") running({draw}, tools, name => tools.go(path("review", name)));
  else await bringIn({draw}, tools, name => tools.go(path("review", name)));
  return area;
}

export const screens = {places, "add-place": addPlace};
