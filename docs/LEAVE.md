# Leave with your notes

You can stop at any time. Your notes are plain files, and you can take them with
you. You need nobody's permission, and no special program.

## Step 1. Copy your notes

This makes a copy in a new folder named `my-notes`. In a terminal, type this and
press Enter:

```
recallstead backup export ~/my-notes
```

In the console, the same is under “Settings”, “Backup”, “Copy my notes”.

**Check:** You read how many files were copied.

The copy is not locked. Anyone who gets it can read all of it, also the notes you
kept from the assistant.

## Step 2. Look at the copy

- On Windows: type `cd ~/my-notes && explorer.exe .` in the Ubuntu window. The folder opens in Windows. Copy it to where you want it, such as your Documents.
- On Ubuntu: open your home folder. You see `my-notes`.

In it are:

- `notes`: your notes. Each is a text file. The lines at the top, between the dashes, are details such as the date and the labels.
- `originals`: what you brought in, as it arrived. It is sorted for programs, not for people. PDF files and emails are in there whole.
- `pages`: empty in this version.

**Check:** Open one note with a text editor. You can read your words.

Many programs for notes can open a folder of Markdown files. Earlier versions of
notes, your map and your decisions are not in this copy.

## Step 3. Remove the program

You can skip this step if you may come back. Stop Recallstead first. Then type:

```
bash ~/.local/share/recallstead/program/uninstall.sh
```

It asks before it removes anything. It removes the program, its command, the
start icon and the daily backup. **It leaves your notes.**

**Check:** You read "The Recallstead program is removed", and where your notes are.

## Step 4. Delete the notes too, only if you want

**You cannot undo this.** Do it only after you opened the copy from step 2 and
saw that your notes are in it.

Your notes, their history and the settings are in the folder `recallstead` in
your own folder. This line deletes all of it:

```
rm -r ~/recallstead
```

If you chose another folder for your notes, use that one. Your backup disk is not
changed. It still holds your notes, locked with your twelve words.

**Check:** Type `ls ~` and press Enter. The name `recallstead` is gone.
