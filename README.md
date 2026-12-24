# Recallstead

A personal memory made of plain files. You write notes, bring in files you
have, find things again, and see them on a map. Everything is in a folder that
you own. If Recallstead ever stops working, any text editor opens your notes.

**New here? Begin with [docs/START-HERE.md](docs/START-HERE.md).** You do not
need to write code.

## Where it stands

- **It is an early version.** Keep a backup.
- **Test it on your own computer before you trust it with real notes.** The automatic tests pass. No beginner has tried it yet, and neither Firefox, Safari, a screen reader nor a real USB disk has been tried.
- **One computer only.** It has no phone app and does not work across devices.
- **No assistant yet.** An assistant you can ask questions is planned. Nothing of it is connected.
- **Tested only on Ubuntu 24.04 inside Windows.** Other Ubuntu and Debian systems may work. macOS is not supported.
- **It is free, and today nothing leaves your computer.** Nothing is counted or tracked.

[What works and what does not](docs/WHAT-WORKS.md) has the whole list.

## Install

On Linux, or in Ubuntu inside Windows, open a terminal in this folder:

```
bash install.sh
```

It copies the program into your own space. It does not use administrator
rights, does not download anything, and does not touch notes. Then:

```
recallstead console --open
```

To remove it, run `bash uninstall.sh`. Your notes stay.

## Guides

One task on each page:

- [Start here](docs/START-HERE.md): what it is, what it costs, install, first start
- [Get Ubuntu on Windows](docs/WINDOWS.md)
- [Your first day](docs/FIRST-DAY.md)
- [Bring in your files](docs/BRING-IN-FILES.md)
- [Use the mind map](docs/MIND-MAP.md)
- [Add a module](docs/USE-MODULES.md)
- [Back up, and practise a restore](docs/BACK-UP-AND-RESTORE.md)
- [Privacy, also of other people](docs/PRIVACY.md)
- [Change it with an AI coding tool](docs/CHANGE-WITH-AI.md)
- [Update, and go back](docs/UPDATE.md)
- [Leave with your notes](docs/LEAVE.md)
- [Fix a problem](docs/FIX-A-PROBLEM.md)

For more detail:

- [Commands](docs/COMMANDS.md), [the console](docs/CONSOLE.md), and [backups](docs/BACKUP.md)
- [Make a module or a connector](docs/MODULES.md)
- [Design notes](docs/DESIGN-NOTES.md)
- [For AI coding tools](AGENTS.md)

## Taking part

[CONTRIBUTING.md](CONTRIBUTING.md) says how, and how to run the tests.
[SECURITY.md](SECURITY.md) says how to report a security problem in private.

Help is given when there is time, with no promised reply time. Recallstead does
not belong to any company that makes AI, and does not need one.

License: Apache 2.0, see [LICENSE](LICENSE). Copyright 2026 The Recallstead project.
