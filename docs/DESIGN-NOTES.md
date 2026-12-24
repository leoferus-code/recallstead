# Design notes

Choices made where the design papers were silent or did not agree. The rule
was: take the option that is safest for the owner's data.

## The code

- `files.py` careful disk work. `header.py` the note header. `notes.py` notes, history, deletion.
- `privacy.py` the mark, and `notes_for_assistant()`, the only door for modules and assistants.
- `records.py` the database. `intake.py` from item to note. `secret_check.py` the password check.
- `search.py` the index. `brain.py` opens it all. `cli.py` and `cli_modules.py` the command line.
- `manifest.py` what a module may do, in code and in plain words. `box.py` the closed box and one run. `gate.py` the way to the network. `desk.py` answers what a module asks for.
- `modules.py` adding, updating, running, removing. `keys.py` keys. `panels.py` checks panels.
- `connectors.py` sources, pull, and the contract test. `mapfile.py` checks a map. `mindmap.py` the map itself. `map_samples.py` what every logic must answer.
- `backup.py` and `backup_cli.py` backups. They are explained in [BACKUP.md](BACKUP.md).
- `shipped/` modules that come with Recallstead.

## Where the papers did not agree

- **Gone items.** Step 1 or 3 would catch a "gone" item before step 5, and step 3 would offer an update to an empty note. So "gone" is checked first.
- **Undo and passwords.** Every decision can be undone, so a rejected item must be kept, even a held one. It is kept until its activity line expires.
- **No note text in the activity list.** Undo needs the text, so it stays in the tray table and the activity line only points to it. Lines name notes by id, not by title. A skipped item is named by its source id.
- **Date only.** Items have a time, the example note only a day. The note gets the day as written at the source. The full time stays in the stored original.
- **`type` and `links_to`.** The map paper uses them, the note paper does not define them. `type` is a header field, filled from `content_type`. Links are `[[note-id]]` in the text, or a `links_to` list in the header.

## Notes

- **Header.** The exact rules are at the top of `header.py`. Only lines that must change are rewritten.
- **Archive.** An archived note stays in `notes/` with `archived: true` in its header. If another program drops that line, it is put back.
- **Last known copy.** `history/<id>/known.md` is the note as last seen. It is needed to notice outside edits and to bring back deleted files.
- **Two files, one id.** The file at the known place keeps the id. Otherwise the older file does. The copy inherits the mark.
- **Lost or changed id line.** The file's place tells which note it is, and the old id is put back.
- **Newer `format`.** The file is left alone and not shared.
- **Links.** Symbolic links in `notes/` are reported and never followed.
- **`updated`.** Set by edits made through Recallstead, not by edits in other programs.
- **Clash.** The second version becomes a note of its own with a `clash_with` line. `settle` archives what is not kept.
- **Tiny gap.** A program that saves in the same instant as Recallstead, between the last check and the rename, can still lose its save. Plain files offer no lock that other programs respect.

## Many notes at once

- **Groups.** Accept, undo, archive, delete and a scan of changed files work in groups of up to 250 notes or 50 MB. A single save is a group of one, so there is only one way to save.
- **Order in a group.** Write down the decision. Force all contents to disk under temporary names. Give the names: first originals and history, then the notes, then the last known copies, each forced before the next. Commit the records. `tests/test_batch.py` checks this order.
- **After a crash** a group that was decided is finished when the folder is opened. Groups that had not begun are untouched. So a stopped batch ends after whole groups, and undo covers exactly what was done.
- **Many threads** force files at the same moment, because a disk can finish many waiting writes in one go. Each file is still forced by itself, so this holds on every kind of disk.
- **Same note twice.** Two steps about the same note are never in one group, because the second must see what the first did.
- **Archive** lists all notes of a group in the activity before it hides them. After a crash the line can name notes that were not archived yet; undo leaves those alone.
- **Progress.** Long jobs call `progress(count, total)` after each group. The total is `None` for a pull, because nobody knows it.

## The mark

- Marks on labels, collections and sources live in the records, so no text editor can remove them.
- If an outside edit removes a marked label, collection or source from a note, the note gets its own mark.
- A header line that cannot be understood makes the note private, not public.
- Labels match without regard to capitals or spacing.
- The assistant has its own search index, built only from notes it may see. With one shared index, scores would hint at hidden words.
- If the records file is missing, nothing opens. Starting with new records takes an extra option, because marks would be lost.

## Intake

- **Fingerprint.** SHA-256 of `[sha256(text), [[name, sha256(file)], ...sorted]]` as compact ASCII JSON, with `sha256:` in front. If the connector sent another one, the item waits in the tray with a warning, also from a trusted source.
- **Bookmark.** Saved in the same transaction as the items. A skipped item does not stop it, but is listed.
- **Rejected, then renamed.** The same content under a new id stays away too. Items with no words and no files are compared by id only.
- **Deleted forever.** A hash of the item is kept as a rejection, so the source cannot bring it back.
- **Moved, or changed on both sides.** These always need an answer, also from a trusted source. Accepting a batch leaves them waiting.
- **Newer version while one waits.** It replaces the waiting one.
- **Update to an edited note.** Only the words are compared to decide if the owner edited it. A title the owner changed is kept.
- **Held items.** Never part of "all" or "everything from this source". Each must be named.
- **Unreadable dates.** Left out, with a warning. The item is still taken.
- **Undo.** Refused for a note that was changed after it was accepted.
- **Trust.** Kept in the records with the other decisions, not in `choices/`.
- **Erase.** Keeps the rejection hash, so the item does not come back. Whoever has the brain folder could test guesses against the hash of a very short text.

## The closed box

- **Three parts, all required.** bubblewrap, the connection filter, and a shared limit through systemd. If one does not work, no module from outside runs. A memory limit for each single program is not a replacement, because a module can start many.
- **Tested, not assumed.** The first run in each process makes a real box and looks from inside. systemd can ignore a limit without saying so, so the limits are read back.
- **Busy systemd.** With many starts at once, systemd sometimes drops one. That start is tried again, but only if the module had not said anything yet.
- **More than the paper asks.** The filter also refuses io_uring, which can make a connection without the call the filter looks at. In our test that opened the way from Linux to Windows. It also refuses the calls for the owner's key ring.
- **Shipped modules without the box** still get time, output and file limits, a clean environment and all permission checks, but no closed walls. The owner is told each time. "Shipped" means the files are exactly those in this version.
- **Work folder.** Connectors get a folder on the real disk, because their files can be bigger than their memory. A watcher stops them at 300 MB. All other modules only have 50 MB of temporary space.
- **What a module can still learn:** the names of the folders its own files and its chosen folder are in, from the list of mounts.

## Modules

- **Approval** is in `choices/modules.json`, as the paper says. The programs are in `choices/modules/`, so they are in a backup and work after a restore.
- **Permissions** come from the manifest in the stored copy, which is part of the fingerprint. The message of a module cannot add any.
- **Python 3.11** is needed, because the manifest is TOML and older versions cannot read it.
- **`notes.save`** needs the `version` that was read. It cannot touch marks, archive, source, or the collection of a note.
- **`notes.propose`** needs a collection the module may change. It makes suggestions for new notes only. A source named `module:...` can never be trusted.
- **Not found.** Marked, elsewhere and never there give the same answer.
- **`log`** can hold words from notes, so it is shown to the owner after the run and not stored.
- **Panels** are kept in `state/`, and all of them are thrown away when a note is deleted forever.
- **Folder settings.** The paper has no way to say "one folder the owner picks", so there is a setting type for it. A folder that holds Recallstead, or is inside it, is refused, and checked again before each run.
- **Network.** A name that leads to a machine at home is refused. To allow that, the manifest must list the number address. IPv6 numbers cannot be listed yet.
- **Growth** also counts more time, more memory and a new folder setting.
- **Update.** The new version is tested beside the old one and takes its place only if it passes, so there is nothing to roll back. A module cannot reach real notes in a test, so no backup is made first.
- **Settings after removal** come back only for exactly the same program. Another program with the same id could otherwise inherit a folder.
- **`[needs]`** names programs on the computer. The paper does not say what it lists.
- **Keys** belong to one module. Two modules that both ask for `mail` do not share it.

## Connectors

- **Bookmark of the folder connector.** A list of files with a short sign of size and dates. A date alone would miss files copied in with an old date.
- **Empty folder.** If all files are gone at once, the pull stops. A missing disk looks the same.
- **Skipped files** are listed when they are new or changed, not at every pull. PDF files come in later, once `pdftotext` is there.
- **Changed settings** of a source drop its bookmark. Known items are recognised by their fingerprint.

## The map

- **Missing facts.** A missing `created` or `updated` is "not sure"; everything else missing is "no". For `is_not` a missing fact is always "yes", also for these two dates: the paper gives both rules, and the second is the more exact one. `if_missing` changes it for one rule. A date that cannot be read counts as missing.
- **`within_days`** counts in both directions, so it works for `created` and for `due`.
- **Headings.** A group without rules answers "out" itself. The nearest group above it that has rules still limits what is inside. Tapping a heading shows what its inner groups hold.
- **Which rule decided** is a number that counts through `all`, `any`, `none`. Both logics must agree on it too.
- **Facts.** The logic gets only the facts the rules use. A logic module may not have any permission, because it sees something of every shared note.
- **Edited elsewhere.** A changed `map.toml` is used if it passes the checks, and the old one is kept. A broken one is not used, and is set aside before a new map takes its place.
- **Undo** goes back one map. Doing it again returns. Every map stays in `choices/map-history/`.
- **Two logics.** The second one, in `tests/modules/`, works with sets instead of single notes. Both had the same author, so they could share a misunderstanding. `map_samples.py` was written by hand from the design for that reason.
