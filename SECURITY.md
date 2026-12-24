# Security

A security problem is a way for someone to read, change or destroy notes that
they should not reach. If you think you found one, please tell us in private
first. Then it can be fixed before others learn about it.

## How to report

Use the private report form on GitHub. You need a free GitHub account:

<https://github.com/leoferus-code/recallstead/security/advisories/new>

Only the people who run the project can read it. Please do not put the details
of a security problem in a public place.

## What to write

- What someone could do with the problem.
- The steps that show it, with made-up notes.
- Your version. `recallstead --version` prints it.
- Your system, for example "Ubuntu 24.04 inside Windows 11".

**Never send** your own notes, your recovery phrase, passwords or keys.

## What you can expect

- People work on this in their free time and do their best. Nobody promises when you get an answer.
- Only the newest version gets fixes.
- There is no reward.

## What is known already

These are limits of this early version, not new problems:

- The files in `brain/` are private to your user account, but not encrypted. Programs that run as you can read them.
- The recovery phrase of your backup is also kept on your computer, so that the daily backup can run.
- A module that you allow to reach an address can send there anything it can read.
- The check for passwords in new items knows only common patterns.

[docs/PRIVACY.md](docs/PRIVACY.md) and [docs/BACKUP.md](docs/BACKUP.md) say more.
