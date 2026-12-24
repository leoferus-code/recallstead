// Backup: its state, setting it up, practising, getting things back, and plain copies.
import {$, acts, ask, back, button, count, el, field, folderField, form, good, jobTold, link, moment, p, panel, soft, stage, submit, sure, tell, wait} from "./page.js";

const next = {setup: "Set up a backup.", connect: "Connect the backup disk.", "new place": "Set up a new backup in another folder.", now: "Make a backup.", practice: "Practise getting your notes back.", schedule: "Let it run every day by itself."};

/** The state of the backup in a few words. */
export function backupWords(told) {
  if (!told.set_up) return [p(told.problems.length ? wait(told.problems.join(" ")) : [wait("No backup yet."), " If this disk breaks, your notes are lost."])];
  return [
    p(told.running ? "A backup job is running now." : told.problems.length ? wait("Needs a look.") : told.last_good ? good("Safe.") : wait("Set up, but no backup was made yet."), told.last_good && ` Last good one: ${moment(told.last_good)}.`),
    told.problems.map(say => p(say)),
    p(told.last_practice ? `The last practice restore worked on ${moment(told.last_practice)}.` : "You have not practised getting your notes back yet."),
    told.next_step && soft("Next step: " + next[told.next_step]),
  ];
}

const LATER = " Old backups go by themselves. With the usual settings that takes about 6 months.";

/** What a backup still holds of something that is erased or deleted. `what` is "this item" or "this note". */
export function stillHeld(told, what, many = false) {
  const it = many ? "them" : "it";
  return [
    told.at && p(wait(told.sure === false ? `Your backup may still hold ${it}.` : `Your backup still holds ${it}.`), ` The backup of ${moment(told.at)} was made ${told.sure === false ? `on the day ${what} came in, or later` : `while ${what} ${many ? "were" : "was"} here`}. Backups are not changed.` + LATER),
    told.running && p(wait("A backup is being made right now."), ` It can hold ${it} too.`),
    told.set_up && !told.at && !told.running && soft(`Your last backup does not hold ${it}: it is older, or there is none yet.`),
  ].filter(Boolean);
}
export const changePassword = () => p(el("strong", {}, "If it is a real password or code, change it where you use it."), " Then nobody can use the old one, wherever it still is.");

const run = (name, args = {}) => async () => { await ask(name, args); scrollTo(0, 0); };

async function backup(tools) {
  const told = await ask("backup");
  const top = [back("Settings", "settings"), el("h1", {}, "Backup")];
  const other = [
    panel("Get everything back", p("This puts a whole backup into a new folder. Your present notes are not touched."), acts(link("Bring a backup back", "restore"))),
    panel("Only your notes, as plain files", p("A copy that any program can open. It is not locked, and it is not a full backup."), acts(link("Copy my notes", "export"))),
  ];
  if (!told.set_up) return [...top, el("div", {class: "stack"}, panel("Your backup", backupWords(told), acts(link("Set up a backup", "backup-setup", "button main"))), other)];
  return [...top, el("div", {class: "stack"},
    panel("Your backup", backupWords(told), soft("It goes to " + told.place), told.missing && p(wait(told.missing)),
      acts(button("Back up now", run("backup-now"), told.next_step === "practice" ? "" : "main"), button("Practise a restore", run("practice"), told.next_step === "practice" ? "main" : "")),
      acts(link("Every day by itself", "schedule"), button("Check the whole backup", run("backup-check")), link("Use another place", "backup-setup")),
      soft("The whole backup was last checked: " + moment(told.last_check) + ".")),
    other)];
}

// ---- Setting it up ---------------------------------------------------------

/** The steps from a folder to a finished first backup. done() is called at the end. */
export async function setUp({draw}, tools, done) {
  const told = await ask("backup");
  if (told.missing) {
    return draw("Backups need one more program", p(told.missing), soft("It is called restic. It locks your backup, so that a lost disk tells nobody anything."), acts(button("I installed it. Look again", () => setUp({draw}, tools, done), "main")));
  }
  if (told.set_up && !told.last_good) return first();
  return where();

  function where() {
    const folder = folderField("Folder for the backup", {hint: "Best is a folder on another disk, such as a USB disk. It must exist already."});
    draw("Where should the backup go?", p("Choose a folder on another disk. Then a broken computer does not take your notes with it."), form(async () => {
      const seen = await ask("backup-place", {folder: folder.control.value});
      const go = () => seen.exists ? known(seen) : phrase();
      if (!seen.same_disk) return go();
      draw("This is on the same disk as your notes", p(wait("Take care."), " If this disk breaks, your notes and the backup are both lost."), soft(seen.repository), acts(button("Choose another folder", where, "main"), button("Use it anyway", go)));
    }, folder, acts(submit("Use this folder"))));
  }

  function known(seen) {
    const words = field("Recovery phrase", {hint: "All twelve words, in order, with spaces between them.", spellcheck: "false", autocapitalize: "off"});
    draw("There is a backup here already", p("You can go on with it, if it belongs to these notes. Type its recovery phrase."), soft(seen.repository),
      form(async () => { await ask("backup-finish", {phrase: words.control.value}); await first(); }, words, acts(submit("Go on with this backup"), button("Choose another folder", where))));
  }

  async function phrase() {
    const {words, asked} = await ask("backup-phrase");
    draw("Write these twelve words on paper", p("This is your recovery phrase. Write the words with their numbers, and keep the paper away from the computer."),
      el("ol", {class: "phrase"}, words.map((word, i) => el("li", {}, el("span", {}, `${i + 1}.`), word))),
      p(wait("You see them only now."), " Without them nobody can open the backup if this computer is lost. Not even you."),
      acts(button("They are on paper", () => prove(asked), "main")));
  }

  function prove(asked) {
    const fields = asked.map(number => field(`Word ${number}`, {spellcheck: "false", autocapitalize: "off"}));
    draw("Type three words from your paper", p("This shows that the paper is right."), form(async () => {
      await ask("backup-finish", {words: fields.map(each => each.control.value)});
      await first();
    }, fields, acts(submit("Check my words"), button("Start again with new words", phrase))));
  }

  async function first() {
    const {held} = await ask("tray");
    draw("Make the first backup", p(good("The place is ready.")), p("Now make the first backup. It can take a few minutes. You can go on reading meanwhile."),
      held > 0 && p(wait(`${count(held, "item")} may contain a password or a code.`), ` The backup will hold ${held === 1 ? "it" : "them"} too, also if you erase ${held === 1 ? "it" : "them"} later. You can `, link(held === 1 ? "look at it first" : "look at them first", "held", ""), "."),
      acts(button("Back up now", async () => { await ask("backup-now"); wait_(); }, "main")));
  }

  function wait_() { waitFor({draw}, tools, "backup-now", done); }
}

/** Show that a job runs, and then how it went. Also used after the page was loaded again. */
export function waitFor({draw}, tools, again, done) {
  const names = {"backup-now": "Making the backup", practice: "Practising"};
  draw(names[again], p("You see at the top how it goes. You can also leave this page; it goes on."));
  tools.afterJob(job => {
    if (job.state === "done") return draw.last(again === "practice" ? "The practice worked" : "Your notes are backed up", jobTold(job), acts(button("Go on", done, "main")));
    draw("It did not work", jobTold(job), acts(button("Try again", async () => { await ask(again); waitFor({draw}, tools, again, done); }, "main"), button("Go on without it", done)));
  });
}

async function backupSetup(tools) {
  const {area, draw} = stage(() => back("Backup", "backup"));
  if ((await ask("backup")).last_good && !await sure("Use another place for the backup?", ["You get a new recovery phrase. The earlier backup is not removed. It still needs its own phrase."], "Go on")) { tools.go("backup"); return area; }
  await setUp({draw}, tools, () => tools.go("backup"));
  return area;
}

/** Practising, as one step. */
export function practise({draw}, tools, done) {
  draw("Practise getting your notes back", p("A backup is only good if you can get it back. This restores it into a separate folder, compares every file, and removes the copy again. Your notes are not touched."),
    acts(button("Start the practice", async () => { await ask("practice"); waitFor({draw}, tools, "practice", done); }, "main")));
}

// ---- Getting things back ---------------------------------------------------

/** Restore. `fresh` is for a computer without a Recallstead: then the restored folder is used. */
export function restoreForm(tools, fresh, own) {
  const place = folderField("Where is the backup?", {hint: "The disk or folder that you chose for the backup."});
  const phrase = field("Recovery phrase", {hint: "The twelve words from your paper, with spaces between them.", spellcheck: "false", autocapitalize: "off"});
  const elsewhere = () => fresh || !own || from.control.value === "other";
  const other = el("div", {hidden: !elsewhereFirst()}, place, phrase);
  function elsewhereFirst() { return fresh || !own; }
  const from = field("Which backup?", {tag: "select", choices: [["own", "The backup of these notes"], ["other", "A backup in another place"]], onchange: () => { other.hidden = !elsewhere(); which.replaceChildren(); }});
  const which = el("div");
  const folder = folderField("Put it into this folder", {value: fresh ? "~/recallstead" : "~/recallstead-back", fresh: fresh ? "recallstead" : "recallstead-back", hint: "A new or empty folder."});
  const source = () => elsewhere() ? {place: place.control.value, phrase: phrase.control.value} : {};
  return form(async () => {
    const chosen = $("select", which);
    await ask("restore", {...source(), folder: folder.control.value, which: chosen ? chosen.value : null});
    if (fresh) tools.afterJob(job => { if (job.state === "done") { tools.go("home"); tell("Your notes are back."); } else tools.again(); });
    scrollTo(0, 0);
  }, !fresh && own && from, other, folder, which,
  acts(submit("Bring it back"), button("Choose an earlier one", async () => {
    const found = (await ask("backups", source())).backups;
    if (!found.length) throw new Error("There is no good backup there yet.");
    which.replaceChildren(field(`${count(found.length, "backup")} found. Which one?`, {tag: "select", choices: found.map((each, i) => [each.id, moment(each.at) + (i ? "" : " (the newest)")])}));
    $("select", which).focus();
  })));
}

async function restore(tools) {
  const told = await ask("backup");
  return el("div", {class: "narrow"}, back("Backup", "backup"), el("h1", {}, "Bring a backup back"), p("The backup goes into a new folder. Your present notes stay as they are."),
    soft("Passwords, keys and the daily schedule are not in a backup."), restoreForm(tools, false, told.set_up));
}

async function exporting() {
  const folder = folderField("Copy them into this folder", {value: "~/my-notes", fresh: "my-notes", hint: "A new or empty folder."});
  return el("div", {class: "narrow"}, back("Backup", "backup"), el("h1", {}, "Copy my notes as plain files"),
    p(wait("The copy is not locked."), " Anyone who gets the folder can read it, also the notes you keep from the assistant."), form(async () => { await ask("export", {folder: folder.control.value}); scrollTo(0, 0); }, folder, acts(submit("Copy them"))));
}

async function schedule() {
  const told = await ask("schedule");
  const said = el("p", {class: "hint", role: "status"});
  return el("div", {class: "narrow"}, back("Backup", "backup"), el("h1", {}, "Back up every day"), p(`This makes your computer run a backup every day at ${told.at}. Copy the line below, paste it into a terminal, and press Enter.`),
    el("pre", {id: "line"}, told.command), acts(button("Copy the line", async () => {
      try { await navigator.clipboard.writeText(told.command); said.textContent = "Copied."; } catch { said.textContent = "This browser does not allow copying. Select the line and copy it yourself."; }
    }, "main")), said,
    soft("The console does not do this by itself, because it changes your computer outside Recallstead. Nobody sends you a message when a backup fails. Home shows it."),
    el("details", {}, el("summary", {}, "What the line adds"), told.files.map(file => [soft(file.name), el("pre", {}, file.text)])));
}

export const screens = {backup, "backup-setup": backupSetup, restore, export: exporting, schedule};
