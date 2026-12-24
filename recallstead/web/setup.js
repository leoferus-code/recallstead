// The first start: one instruction and one main button on each screen. Every step can be skipped.
import {acts, ask, button, el, field, folderField, form, good, jobTold, link, p, soft, stage, submit} from "./page.js";
import {practise, restoreForm, setUp, waitFor} from "./backup.js";
import {bringIn, running} from "./places.js";

const names = {place: "A place for your notes", note: "Your first note", import: "Bring in a folder", backup: "Your first backup", practice: "A practice restore"};
const order = Object.keys(names);

async function setup(tools, again) {
  let told = await ask("state"), step;
  if (again && told.ready) { await ask("setup-skip", {step: "none"}); told = await ask("state"); }
  const skip = async () => { await ask("setup-skip", {step}); await next(); };
  const {area, draw} = stage(
    () => step && soft(`Setup, step ${order.indexOf(step) + 1} of ${order.length}: ${names[step]}`),
    () => step && step !== "place" && acts(button("Skip this for now", skip, "plain"), link("Stop here, go to Home", "home", "button plain")));

  async function next() {
    tools.guard(null);
    told = await ask("state");
    document.body.classList.toggle("fresh", !told.ready);
    step = !told.ready ? "place" : told.setup.next;
    const job = tools.job()?.state === "running" ? tools.job().kind : null;
    if (step === "place") return job === "restore" ? restoring() : place();
    if (step === "note") return note();
    if (step === "import") return job === "import" ? running({draw}, tools, next) : bringIn({draw}, tools, next);
    if (step === "backup") return job === "backup" ? waitFor({draw}, tools, "backup-now", next) : setUp({draw}, tools, next);
    if (step === "practice") return job === "practice" ? waitFor({draw}, tools, "practice", next) : practise({draw}, tools, next);
    end();
  }

  function place() {
    const folder = folderField("Folder for your notes", {value: told.home, fresh: "recallstead", hint: "This folder is made for you, if it is not there yet."});
    draw("Welcome. Where should your notes live?", p("Recallstead keeps your notes as plain files in a folder that belongs to you. If you are not sure, take the folder that is filled in."), form(async () => {
      const done = await ask("start-here", {folder: folder.control.value});
      if (!done.moved) return next();
      told = await ask("state");
      draw("Your folder is ready", p(good(done.found ? "Your notes in this folder are open." : "The folder is made.")), p("You chose another folder than the usual one. Next time, start the console with this line:"), el("pre", {}, told.start), acts(button("Go on", next, "main")));
    }, folder, acts(submit("Use this folder"))), acts(button("I have a backup to bring back", bringBack, "plain")));
  }

  function bringBack() {
    draw("Bring your notes back from a backup", p("You need the backup disk and the twelve words on your paper."), restoreForm({...tools, afterJob: () => restoring()}, true, false), acts(button("I have no backup. Start new", place, "plain")));
  }

  function restoring() {
    draw("Bringing your notes back", p("You see at the top how it goes."));
    tools.afterJob(async job => {
      if (job.state !== "done") return draw("It did not work", jobTold(job), acts(button("Try again", bringBack, "main")));
      const now = await ask("state");
      draw.last("Your notes are back", jobTold(job), p("Next time, start the console with this line:"), el("pre", {}, now.start), acts(button("Go on", next, "main")));
    });
  }

  function note() {
    const title = field("Title", {placeholder: "Pottery club"}), text = field("Words", {tag: "textarea", rows: 5, placeholder: "Meets on Tuesday."});
    tools.guard(() => title.control.value !== "" || text.control.value !== "");
    draw("Write your first note", p("A note can be anything you want to find again. You can change it later."), form(async () => {
      await ask("note-new", {title: title.control.value, text: text.control.value});
      tools.guard(null);
      await next();
    }, title, text, acts(submit("Save my first note"))));
  }

  function end() {
    step = null;
    const left = told.setup.skipped;
    draw(left.length ? "You can start" : "Everything is ready", el("ul", {}, order.map(each => el("li", {}, names[each] + ": ", each === "place" || told.setup.done.includes(each) ? good("done") : "skipped"))),
      left.length > 0 && p("You can do the skipped steps later. Home shows them."), acts(link("Go to Home", "home", "button main")));
  }

  await next();
  return area;
}

export const screens = {setup};
