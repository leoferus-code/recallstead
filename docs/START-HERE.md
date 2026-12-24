# Start here

This page takes you from nothing to an open Recallstead. You need about half an
hour if you have Ubuntu already.

## What it is

Recallstead keeps your notes and helps you find them again. For example: when
the pottery club meets, or what you tried for the science fair.

- Each note is a small text file in a folder on your computer.
- You use it in your web browser. That page is called **the console**.
- The console comes from your own computer, not from the internet.

It is an early version. It works on one computer. There is no assistant in it
yet that answers questions.

## What it costs

Today it is free, and you need no account. If an assistant is added later, that
part may cost money. The guide will say so before you install it.

## What leaves your computer

Today: nothing. Your notes stay on your computer. Nobody counts what you do.
[Privacy](PRIVACY.md) says more.

## What you need

- A computer with Ubuntu, or a Windows computer. **Ubuntu** is a free system from the Linux family. Windows can run it in a window of its own.
- **On Windows, do the page [Get Ubuntu on Windows](WINDOWS.md) first.** Then come back.
- Best also a second disk, such as a USB disk, for backups.

It was tested only on Ubuntu 24.04 inside Windows. On other systems it may not work.

## Step 1. Get the files

Open <https://github.com/leoferus-code/recallstead>. Click the green button named
"Code", then "Download ZIP".

You get one file whose name ends in `.zip`. That is a packed folder. Unpack it
in your Downloads folder:

- On Windows: right-click the file and choose to extract all.
- On Ubuntu: right-click the file and choose to extract it.

**Check:** Open the new folder. You see a file named `install.sh`. If you see
only one more folder, open that one.

## Step 2. Open a terminal in that folder

A **terminal** is a window where you type a line and press Enter. The line is
called a **command**.

- On Windows: click the empty part of the address bar at the top of the folder window. Type `wsl` and press Enter.
- On Ubuntu: right-click an empty place in the folder and choose to open a terminal.

Now type this and press Enter:

```
ls
```

**Check:** You see a list of names, and `install.sh` is one of them. If not, see
["I cannot open a terminal in the folder"](FIX-A-PROBLEM.md#i-cannot-open-a-terminal-in-the-folder).

## Step 3. Add three helper programs

Recallstead uses three free programs from Ubuntu:

- `bubblewrap` puts a wall around modules. A **module** is an extra that you can add later.
- `restic` makes backups that only you can open.
- `poppler-utils` reads the words in PDF files.

Copy this whole line. Paste it into the terminal with the keys Ctrl, Shift and V
together. Press Enter.

```
sudo apt update && sudo apt install bubblewrap restic poppler-utils
```

The word `sudo` means: do this as administrator. So you are asked for the
password of your Ubuntu account. You see nothing while you type it. That is
normal. If you are asked to continue, press Y and then Enter.

**Check:** Type this and press Enter. You see a line that starts with `restic`.

```
restic version
```

You can also skip this step and do it later. Then backups, PDF files and modules
from other people do not work yet.

## Step 4. Install Recallstead

In the same terminal, type:

```
bash install.sh
```

The installer looks at your computer and tells you what it finds. It copies the
program into your own space. It does not use `sudo`, and it never touches notes.

Then it asks if you want a start icon. Type `yes` and press Enter if you want
one. Press only Enter if you do not.

**Check:** Near the end, below "Self-check", you see `ok` and the words "Recallstead
... starts". The last line begins with "Next".

If you see `MISSING` or `not yet`, read that line. It says what does not work
without it. The rest works.

## Step 5. Open it for the first time

Close the terminal window. Open a new one:

- On Windows: open the Start menu, type `Ubuntu` and press Enter.
- On Ubuntu: log out of the computer, log in again, and open the program named Terminal.

Type this and press Enter:

```
recallstead console --open
```

Your web browser opens by itself.

**Check:** The browser shows a page that welcomes you and asks where your notes
should live.

If the browser did not open, go back to the terminal. You need a link that starts
with `http://127.0.0.1`. That address means: this computer itself. If you do not
see one, press Enter. Then copy the link and paste it into the address bar of
your browser.

Leave the terminal window open. Recallstead runs in it. When you close it, the
page stops working. Your notes are safe.

## The start icon

If you said yes to the icon, you can use it from now on, in place of the command.

- On Windows, it is on your desktop and is named Recallstead.
- On Ubuntu, it is in the menu with your programs. This one is not tested yet.

A terminal window opens, and then your browser. Leave the terminal window open while you use Recallstead.

**Next:** [Your first day](FIRST-DAY.md)
