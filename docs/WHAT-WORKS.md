# What works, and what does not yet

This is an early version, 0.1.0. Keep a backup.

## What works now

- **The console.** Recallstead in your web browser, on this computer.
- **Notes.** Write, edit, rename, move, archive, bring back. Every change keeps the earlier version.
- **Other programs.** Edit the files in `brain/notes` with anything you like. Recallstead notices.
- **Clashes.** If a note changes in two places, both versions are kept and you choose.
- **Delete forever.** You see a list of what will go, and confirm.
- **Keep from assistant.** Put this mark on a note, label, collection or source. Edits in other programs cannot remove it.
- **Review.** What you bring in waits until you keep it, leave it out, or set it aside.
- **Held apart.** Items that look like they hold a password or a login code wait in a separate list.
- **Undo.** Decisions on new items, trusting a source, and archiving can be undone from the activity list.
- **Erase.** Removes the words of a held or left out item at once. Undo is then not possible.
- **Word search.**
- **Folders.** Text, Markdown, PDF and saved email.
- **Mind map.** Your own groups and rules. See what a change would move, apply it, undo it. Ask why a note is there or not.
- **Backup.** Encrypted, once a day if you want. Restore everything, practise a restore, or copy your notes as plain files.
- **Modules.** Before you add one, you see what it does, what it can read and change, and what leaves your computer. If its files change, it is switched off.

## What does not work yet

- No assistant, no topic pages, and no reminders that remind you.
- One computer only. No other computer or phone can connect.
- Modules run only when you start them.
- One connector so far, for folders. PDF pages that are only pictures have no words to read. Files inside an email are listed, not read, and not checked for passwords.
- It was tested only on Ubuntu 24.04 inside Windows, with an ordinary PC processor. For ARM processors it is written, but not tried.
- Not tried yet: Firefox, Safari, a screen reader, a real USB disk for backups, reading PDF files with the real PDF program, and a daily backup that starts by itself. No beginner has followed the guides yet.

## Limits you should know

- Only backups are encrypted. The files in `brain/` are private to your user account, but not encrypted.
- A module you allow to reach an address can send there anything it can read. Read the lines before you say yes.
- The password check misses things. It knows common patterns, mostly in English.
- While a module runs, other Recallstead commands wait.
- Search looks for whole words. In languages written without spaces it finds only whole runs of characters.
- If you rename a file, remove its header and change its words, all in another program and before Recallstead looks, it counts as a new note. It then has no mark.
- An item you left out, also a held one, stays in `brain/records` until its line leaves the activity list. That is 90 days, set in `brain/choices/settings.json`. `erase` removes it sooner.
- Deleting forever removes files. It cannot wipe old traces from the disk itself, or from backups.
