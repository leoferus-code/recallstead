# Contributing

Thank you for looking at this. The project is early, and few people work on it.
Help is given when there is time, with no promised reply time.

## What helps most now

- Follow a guide word for word, and say where you got stuck.
- Report a problem at <https://github.com/leoferus-code/recallstead/issues>, with the steps that show it.
- Say on which system you tried it, and what worked. Only Ubuntu inside Windows is tested so far.

Use made-up notes in everything you send, such as a pottery club. Never send
real notes, names, folder names of your own, passwords or a recovery phrase.

Report security problems in private. See [SECURITY.md](SECURITY.md).

## Modules

**Modules made by others are not accepted into the project yet.** Nobody has the
time to check them well, and a module in the project looks as if somebody did.

You can still make one, for yourself or to share in your own place.
[docs/MODULES.md](docs/MODULES.md) shows how. Every owner decides alone what to add.

## Changes to the program

Please ask before you start on something big.

- Only Python and its standard library. No other packages, no build step.
- Take the choice that is safest for the owner's data. [docs/DESIGN-NOTES.md](docs/DESIGN-NOTES.md) has the choices made so far.
- Anything that can lose or show notes needs a test.
- Write in plain, short sentences, also in messages of the program.
- Some things will not be added: judging or scoring people, tracking how the program is used, and sending, buying, publishing or deleting without asking.

What you give to the project is under its licence, Apache 2.0.

## Run the tests

You need Linux and Python 3.11 or newer. In the project folder:

```
python3 -m tests
```

This runs all test files at the same time, in about a minute. The last line must
say `All passed.` To run one file:

```
python3 -m unittest tests.test_install
```

- Tests use made-up notes in a temporary folder. They never touch your own notes.
- Tests are skipped when a program is missing. For all of them you need `bubblewrap`, `restic` and `poppler-utils`.
- If `bwrap` or `restic` is somewhere unusual, set `RECALLSTEAD_BWRAP` or `RECALLSTEAD_RESTIC` to its path.
