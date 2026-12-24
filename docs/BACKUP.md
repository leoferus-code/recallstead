# Backups

A backup is an encrypted copy of your whole `brain/` folder in another place.
Recallstead uses the free program [restic](https://restic.net) for it. Install
restic with your system's package manager. If it is somewhere unusual, set
`RECALLSTEAD_RESTIC` to its path. Recallstead was tested with restic 0.16.4.

## The first day

```
recallstead backup setup /media/blue-disk     # choose the place, get your phrase
recallstead backup now                        # make a backup
recallstead backup practice                   # prove that you can get it back
recallstead backup schedule --add             # do it every day
recallstead backup status                     # what is fine, what is not, what is next
```

**The place** is a folder that exists already, best on another disk. If it is
on the same disk as your notes, you get a warning: when that disk breaks, both
are gone. Linux does not always tell what a disk really is, so also look for
yourself. Use one place for one Recallstead. Two in one place would push out
each other's old backups.

## The recovery phrase

You see twelve words, once. Write them on paper, with the numbers, and keep the
paper away from the computer. You are asked to type three of them back.

- **Without the phrase nobody can open the backup.** There is no way around it.
- **Where the words come from.** The computer's secure random source picks each one from a list of 256 words that was written for Recallstead. That is 8 bits for each word and 96 bits in all. Guessing that is out of reach, also because restic makes every guess slow. No two words start with the same four letters.

**The phrase is also kept on this computer**, so the daily backup can run
without you. It is in `backup-settings/settings.json`, next to `brain/`. Plainly:

- Other users of the computer cannot read that file. Programs that you run can, and so can an administrator and anyone who gets into your account.
- They could read your notes too, because those are not encrypted on your computer.
- So the encryption protects you when the **backup disk** is lost or stolen. It does not protect you from someone who is already in your computer. Such a person could also damage a backup disk that is connected.
- The file is never in a backup. If you copy the whole Recallstead folder yourself, the phrase goes with it. Do not put such a copy next to the backup.

## What is in a backup

| In it | Not in it |
|---|---|
| Notes, originals and pages | Passwords, keys and paired devices |
| Settings and choices | The recovery phrase |
| Marks, decisions, bookmarks, the review tray, the activity list | The search index and drafts (`state/`) |
| Earlier versions of notes | The daily schedule |

Links are saved as links, not what they point to. Pipes and other special files
are left out, and `status` names them. If an ordinary file cannot be read, the
backup stops and names the file.

**You can keep working during a backup.** The records are copied with SQLite's
own backup function. If something changes meanwhile, the backup is done again.
After five tries it gives up and says so.

**A backup counts only when it is proven.** First its list of files is compared
with your folder, and restic checks that no piece is missing. Then it is marked
good. A backup that was cut off is never listed, and the next one cleans it up.

## How long backups stay

The last 7 days, 4 weeks and 6 months that have a backup. To change that:

```
recallstead backup keep --daily 14 --weekly 8 --monthly 12
```

A note that you deleted forever stays in old backups until they go. With the
normal numbers that takes about 6 months, and only if new backups keep coming.

## Every day

`recallstead backup schedule` only shows the exact lines. `--add` adds them and
`--remove` takes them away. `--at 20:30` sets the time.

- **systemd** is used if your system has it. A backup that was missed runs after the next start. It runs only while you are logged in, unless you allow more with `loginctl enable-linger`.
- **cron** runs only if the computer is on at that time.
- After you move Recallstead or its program folder, remove the schedule first and add it again after.
- Nobody sends you a message when a backup fails. Look at `status`.

## Getting things back

```
recallstead backup list
recallstead backup restore ~/recallstead-back                 # the newest
recallstead backup restore ~/recallstead-back --which 1a2b3c4d
```

The folder must be new or empty. Your present folder is never touched. Every
file is compared with the list from the day of the backup. Then the program
opens it and builds the search index again. Other users of the
computer cannot read the restored files.

**On a new computer**, or when the old folder is gone, say where the backup is.
You are asked for the phrase:

```
recallstead backup restore ~/recallstead --from /media/blue-disk
recallstead backup setup /media/blue-disk     # go on with the same backup
```

Then sign in to your sources again, and add the daily schedule again.

**Practice** does the same into a separate folder and removes it again. Name a
folder if you want to look at the copy: `recallstead backup practice ~/try`.
That copy is not encrypted. The practice needs as much free room as your brain folder.
`status` shows the date of the last one that worked, and asks again after 90 days.

## Only your notes, as plain files

```
recallstead backup export ~/my-notes
```

This copies `notes/`, `originals/` and `pages/`. It is **not encrypted**, it
holds notes that you keep from the assistant, and it is not a full backup.

## If something is wrong

- **"The disk is full".** The earlier backups are still fine. Make room or use a larger disk.
- **"The disk is not connected".** Nothing was written anywhere else.
- **Damage.** `recallstead backup check` reads everything. Each daily backup also reads one thirtieth, so all of it is read in about 30 backups. If damage is found, set up a new place with `recallstead backup setup FOLDER --new-place`, make a backup there, and keep the old one for now. No new backup is added to a damaged one.
- **You lost the paper but the computer still works.** Set up a new place. You get a new phrase.
- **The phrase was seen by someone.** Do the same, and destroy the old backup.

### Without Recallstead

You need only restic and your phrase. This also saves what is left of a damaged
backup; restic then names what it could not read.

```
restic -r /media/blue-disk/recallstead-backup restore latest --tag recallstead-good --target ~/by-hand
cp -r ~/by-hand/state/backup-work/copy/. ~/by-hand/brain/
```

Your notes are in `~/by-hand/brain/notes`. The second line puts the records
back. The result is not compared with anything, so look before you trust it.

## For programmers

`backup.py` has the functions, and `backup_cli.py` the commands and the
schedule. `backup.status(home)` is quick and does not start restic. A console
can show what it returns as it is.

Inside a backup, `/brain` holds the files. `/state/backup-work/list.json` holds
their SHA-256 hashes, and `/state/backup-work/copy` the records and files that
would not hold still.
