# The console

The console shows Recallstead in your web browser, on this computer.

## Start it

```
python3 -m recallstead console --open
```

Your browser opens by itself, also the Windows browser if you use WSL. If it
cannot open, you get a link instead. Without `--open` you always get the link.

The first time, the page helps
you to choose a folder, write a note, bring in files, make a backup and
practise getting it back. You can skip every step and do it later.

- **The link works once.** For another browser, press Enter in the terminal. You get a new link.
- **Stop it** with Ctrl and C together. A step that is running ends first.
- **Another folder:** `python3 -m recallstead --home FOLDER console`
- **Another port:** add `--port 9000`. Without it, 8377 is used, or any free one if that is taken.

After a restart you need the new link.

## What is where

- **Home.** Search, what needs you, a quick note, your last notes, the backup.
- **Map.** Your groups as circles, and the same as a list. Each tap narrows. An empty map offers three ways to start: groups suggested from your notes, a small example, or your own group. You always see what would change before you say yes, and you can undo it.
- **Review.** New items: keep, later or leave out, with undo. Items that may hold a password are apart.
- **Settings.** Parts (modules), places notes come from, backup, marks, activity.

**Read aloud** uses only voices that run on your device. If your browser has
none, the page says so. No words are sent away.

**Long work** goes on when you reload or close the page. When it is done, a line
at the top says so. It goes when you close it, open what it points to, or move
on twice. Undo stays in Settings, Activity. Only one long job
runs at a time. Meanwhile you can use the rest; now and then an answer takes a few seconds.

## What keeps it private

- It answers only on `127.0.0.1`, so only on this computer. Other devices cannot connect.
- Nobody gets in without a start link. Other people with an account on this computer cannot open it, unless they see the link. Programs that run as you can read your files anyway.
- The browser is asked to keep nothing.
- Links in notes open only after you saw the whole address. Pictures from the internet are not loaded.
- The recovery phrase of a backup is shown once.

With `--open`, the link is never part of a command, because other users can see
those. It goes into a small page that only you can read. That page is removed
as soon as the browser came, or after 20 seconds.

## For programmers

No framework, no build step, nothing from the internet.

- `web.py` is the server and its door. `web_core.py` has turns, jobs and checked requests.
- `web_notes.py`, `web_review.py`, `web_map.py`, `web_parts.py`, `web_backup.py` hold the actions. `@action("name")` offers one.
- `web_markdown.py` turns a note into known pieces. `web_cli.py` is the command, and `web_open.py` opens the browser.
- `web/` is the page. `page.js` has the shared tools, `app.js` picks the screen, the other files have the screens.

**The door.** A GET only gives the page. Everything else is a POST with JSON to
`/api/NAME`. The server checks, in this order: the Host, the cookie, the Origin,
the type and the size. The cookie is HttpOnly and SameSite=Strict. Nothing may
be stored, and the content policy allows only files of the console itself.

**Turns.** The engine lets one program at a time open the folder. So each
request opens it, does its work and closes it, and requests wait for each other
for up to 20 seconds. That way the command line keeps working beside the
console. Jobs give others a turn between two batches. A backup does not hold
the folder, except when notes keep changing meanwhile.

**Paths.** The browser names a folder only to start, bring in, back up, restore,
export, or add a module. Those go through the checks of the engine. The folder
picker sends back numbers, not paths.

**Words.** `ask()` gives plain data and the page puts it in as text. Do not use
`innerHTML`; the browser refuses it here too. Messages of the engine that name
a command are changed by `for_page()`.
