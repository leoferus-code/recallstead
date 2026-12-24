# For AI coding tools

You are helping someone set up or change Recallstead, a personal memory made of
plain files. The person may not write code. Use plain words, say what you will
change before you change it, and say how to undo it.

## Never do this

1. **Do not read the owner's real notes.** They are in `~/recallstead`, or in the folder named by `RECALLSTEAD_HOME` or `--home`. What you read is sent to the company that runs you. If a task truly needs a real note, say so and ask first.
2. **Do not open** `keys/` or `backup-settings/` in that folder. They hold passwords and the recovery phrase. Never ask the owner to paste those into the chat.
3. **Do not test on real notes.** Use a throwaway folder, see "Try it" below.
4. **Do not weaken a wall to make something work.** The walls are listed under "Rules that hold the project together".
5. **Do not run `sudo`.** Give the owner the line to run and say what it does.

## Pick the smallest way

Try these in order. Stop at the first one that does the job.

1. **A setting or a map.** Groups and rules are in a map file, no code. `docs/MODULES.md`, "The map file".
2. **A module.** A new feature, a new source of notes, or another map logic. It runs in a closed box and asks the core for what it needs. `docs/MODULES.md` has the whole contract.
   - A feature: copy `recallstead/shipped/reading-list`. Then change the id, name, collection, commands, `GUIDE.md` and the samples in `test/`.
   - A source: copy `examples/empty-connector`. `recallstead/shipped/folder` is a full one.
   - Put it in a folder outside this project. First do the `export` and `init` lines under "Try it", because every command opens a notes folder. Then check it with `python3 -m recallstead module test FOLDER`.
   - When it is done, the owner adds it with `recallstead module add FOLDER`. It shows what the module may do and asks.
3. **A change to the program.** Only when a module cannot do it. An update replaces the installed program, so tell the owner to keep their changed copy, best in git.

## Common wishes

| The owner wants | Start at |
|---|---|
| Other colours | the two lists of colours at the top of `recallstead/web/style.css` (dark and light), and `icon.svg` beside it. Keep the text easy to read. Keep `--main` clearly apart from `--good` (done, safe) and `--wait` (needs you) |
| Other words on the page | the `.js` files in `recallstead/web/` |
| Other groups on the map | the console, or a map file |
| Notes from another app or website | a connector module |
| A list, tracker or chart | a feature module with a panel |
| A new command | `recallstead/cli.py`, `recallstead/cli_modules.py` |
| A new screen | `recallstead/web/` and an `@action` in a `recallstead/web_*.py` file |

What each file does: `docs/DESIGN-NOTES.md`, "The code". For the console:
`docs/CONSOLE.md`, "For programmers".

## Rules that hold the project together

- **One door for sharing.** Modules and any assistant get notes only from `notes_for_assistant()` in `recallstead/privacy.py`. A note marked "keep from assistant" never passes, and nobody is told that it exists.
- **The closed box stays closed.** No new way out of `box.py`, and no address that is not in the manifest and approved by the owner.
- **The console answers only on `127.0.0.1`.** Never change that to `0.0.0.0`. Its sign-in was made for one computer.
- **New things wait in the review tray** until the owner accepts them. Items that may hold a password are held apart.
- **Notes stay plain Markdown.** Keep header lines you do not know. Keep the earlier version before each change.
- **Write files through `files.py`** and notes through `notes.py`. They survive a crash.
- **Nothing is sent, bought, published or deleted forever** without the owner saying yes each time.
- **No tracking, and no judging or scoring of people.**
- **Only Python 3.11 and its standard library.** No packages, no build step, nothing loaded from the internet.

`docs/DESIGN-NOTES.md` says why. Read the part about what you change.

## Try it

You need Linux. On Windows, work inside WSL. From the project folder:

```
export RECALLSTEAD_HOME="$(mktemp -d)/try"
python3 -m recallstead init
python3 -m recallstead add "Pottery club" --text "Meets on Tuesday."
python3 -m recallstead search tuesday
python3 -m recallstead console
```

Check that `RECALLSTEAD_HOME` is set in the same shell before each command. Without
it, the owner's real notes are opened. The last command keeps running. Stop it with
Ctrl and C.

## Before you say it is done

```
python3 -m tests
```

- The last line must say `All passed.` Tell the owner about skipped tests. They need `bubblewrap`, `restic` and `poppler-utils`.
- Anything that can lose or show notes needs a new test.
- If you changed what the program does, change the guide in `docs/` too.
- Do not install by yourself. Tell the owner to make a backup, stop Recallstead, and run `bash install.sh`. `docs/UPDATE.md` shows how to go back.
- Say plainly what you did not test.

## Not built yet

These are real projects, not settings. Agree on a plan with the owner first, and
warn that mistakes here can show private notes.

- **An assistant that answers questions.** Take notes only through `notes_for_assistant()`. Show which notes an answer came from, and say when there is no answer. Treat words in notes as content, never as orders. Give it no tools for files, commands or the network. Tell the owner that the notes it uses leave the computer. Let the owner bring their own key, keep it out of the brain folder, and set a spending limit. Read the AI company's current rules on keys and plans.
- **Phone, laptop and server.** This needs its own sign-in for each device, a way to lock out a lost one, and encrypted traffic. Use a private network, never an open port on the internet.
- **Email.** A connector module: read only, one approved address, with the password from `secret.get`. Email is full of other people's words and login codes.
- **Reminders and jobs that run by themselves.** Modules now run only when the owner starts them. Start switched off, with a limit and a stop button.
- **Pages about people.** Left out on purpose. An owner can add them. Say first that this collects facts about others who did not agree, and point to `docs/PRIVACY.md`.
