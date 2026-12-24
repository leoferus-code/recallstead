# Fix a problem

Find the line that fits, and read only that part.

- [Try these two things first](#try-these-two-things-first)
- [I cannot open a terminal in the folder](#i-cannot-open-a-terminal-in-the-folder)
- [The command recallstead was not found](#the-command-recallstead-was-not-found)
- [The link does not open](#the-link-does-not-open)
- [My notes are not there](#my-notes-are-not-there)
- [Something is missing](#something-is-missing)
- [No systemd](#no-systemd)
- [The closed box does not work](#the-closed-box-does-not-work)
- [Ubuntu does not show my USB disk](#ubuntu-does-not-show-my-usb-disk)
- [A file has a problem](#a-file-has-a-problem)
- [Recallstead does not start at all](#recallstead-does-not-start-at-all)
- [Ask for help](#ask-for-help)

A **terminal** is the window where you type a line and press Enter. On Windows,
that is the Ubuntu window.

## Try these two things first

1. Stop Recallstead with Ctrl and C together, and open it again.
2. Let the installer check the program. It changes nothing:

```
bash ~/.local/share/recallstead/program/install.sh --check
```

**Check:** Below "Self-check" you see `ok`. If a line says `MISSING` or `not yet`,
it also says what to do.

## I cannot open a terminal in the folder

Open a terminal in the usual way. On Windows, open the Start menu, type `Ubuntu`
and press Enter. Then go to the folder with the command `cd`. Put the address
between quotes. This is an example for Windows; use your own names:

```
cd "/mnt/c/Users/Sam/Downloads/recallstead"
```

**Check:** Type `ls` and press Enter. You see `install.sh` in the list.

## The command recallstead was not found

1. Close the terminal window and open a new one. On an Ubuntu computer, log out and in again.
2. If that does not help, use the long name. It always works:

```
~/.local/bin/recallstead console --open
```

**Check:** Your browser opens Recallstead. If you read "No such file", install Recallstead again
with [Start here](START-HERE.md).

## The link does not open

- **It worked before.** Each link works once. Go to the window where Recallstead runs and press Enter. You get a new link.
- **You closed that window.** Then Recallstead has stopped. Start it again.
- **You are on another computer or phone.** That does not work. The link is only for this computer.
- **On Windows, the browser says it cannot connect.** Copy the whole link, not only a part. If it still fails, close all Ubuntu windows, open PowerShell from the Start menu, type `wsl --shutdown` and press Enter. This stops everything that runs in Ubuntu. Then open Ubuntu and start Recallstead again.

**Check:** The browser shows Recallstead.

## My notes are not there

You may have chosen another folder for them. Without other words, Recallstead
looks in the folder `recallstead` in your own folder. This line finds the others:

```
find ~ -type d -path "*/brain/notes"
```

You see addresses such as `/home/sam/clay/brain/notes`. Leave out `/brain/notes`
at the end and use the rest:

```
recallstead --home /home/sam/clay console --open
```

**Check:** Home shows your notes.

If a file is gone, the note may be in the archive. `recallstead list --archived`
shows it. If nothing helps, [get your backup](BACK-UP-AND-RESTORE.md).

## Something is missing

The check at the top of this page shows one line that starts with `sudo apt`.
Copy the whole line, paste it with Ctrl, Shift and V, and press Enter. Type the
password of your Ubuntu account. You see nothing while you type.

**Check:** Do the check again. The word `MISSING` is gone.

## No systemd

**systemd** is the part of Ubuntu that runs things in the background. Without it,
modules from other people cannot run. Everything else works.

On Windows, look first if it is switched on:

```
cat /etc/wsl.conf
```

If you do not see `systemd=true`, this line adds it. It needs your password:

```
printf '\n[boot]\nsystemd=true\n' | sudo tee -a /etc/wsl.conf
```

Then open PowerShell from the Start menu, type `wsl --shutdown` and press Enter.
Open Ubuntu again.

**Check:** `systemctl --user show-environment` shows some lines, and no error.

## The closed box does not work

The closed box is the wall around modules from other people. Recallstead refuses
those modules when the box does not work. Everything else works, also the modules
that come with Recallstead.

- If the reason names `bubblewrap`, see [Something is missing](#something-is-missing).
- If the reason names systemd, see [No systemd](#no-systemd).
- On an ordinary Ubuntu computer, a safety setting of Ubuntu may block the box. We have not tested this yet. Please do not switch off that setting for Recallstead.

**Check:** `recallstead module box` says that it works.

## Ubuntu does not show my USB disk

This is for Windows. Ubuntu does not always notice a disk by itself. For the disk
`E:`, type these two lines. They need your password. For another letter, change
both the big and the small one.

```
sudo mkdir -p /mnt/e
sudo mount -t drvfs E: /mnt/e
```

**Check:** `ls /mnt/e` shows what is on the disk.

You need the second line again each time Windows or Ubuntu was restarted.

## A file has a problem

```
recallstead check
```

It names each file that Recallstead cannot use, and why. Often the file is not
saved as UTF-8, which is the usual way to save text. Open it in a text editor and
save it as UTF-8.

**Check:** You read "All files in the notes folder are fine."

## Recallstead does not start at all

**Your notes are still there.** They are text files in `~/recallstead/brain/notes`.
Any text editor opens them.

- After an update: [go back to the version before](UPDATE.md).
- If the installer says `$'\r': command not found`, a program changed the files on the way. Download the ZIP file again, and unpack it without opening the files.
- If you read that another Recallstead command is working, wait a minute, or close the other window.

**Check:** `recallstead --version` shows a number.

## Ask for help

Ask at <https://github.com/leoferus-code/recallstead/issues>. You need a free GitHub
account, and everybody can read what you write there. Help is given when there is time.

Write down:

- what you did, step by step
- the words you saw
- the lines of the check at the top of this page

**Before you send anything, read it.** Take out names, folder names and words from
your notes. Never send your twelve recovery words or a password. Security
problems have [their own way](../SECURITY.md).
