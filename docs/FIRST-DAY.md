# Your first day

You write a note, find it again, and see where it is kept. This takes about ten
minutes.

First open the console, with the command below or with your start icon.
[Start here](START-HERE.md) shows how.

```
recallstead console --open
```

## Step 1. Choose the place for your notes

The page asks where your notes should live. A folder is filled in already. It is
best to keep it, because the start icon and the commands look there.

Press “Use this folder”.

**Check:** The page now asks for your first note.

## Step 2. Write a note

1. Give it a title, such as `Pottery club`.
2. Write some words, such as `Meets on Tuesday. Bring the blue glaze.`
3. Press “Save my first note”.

**Check:** The page goes on to the next step.

## Step 3. Skip the rest for now

The page offers to bring in files, to make a backup, and to practise getting
your notes back. Each of them has its own guide. Today, press
“Stop here, go to Home”.

**Check:** You see Home. Home is the page you start from each day. It says that
there is no backup yet.

## Step 4. Find your note

Type `tuesday` into the search field on Home and press Enter.

**Check:** You see your note.

Search looks for whole words. `Tues` does not find `Tuesday`. If you type more
words, a note must have all of them.

## Step 5. See the file

Your note is an ordinary file. Open a second terminal window, type this and press Enter:

```
ls ~/recallstead/brain/notes
```

The sign `~` means: your own folder. The folder `brain` holds everything that matters.

**Check:** You see `Pottery club.md`. The letters `.md` stand for Markdown, which
is plain text with a few signs for titles and lists. Any text editor can open it.

You may change this file in another program too. Recallstead notices it.

## Step 6. Stop and start again

Go to the window where Recallstead runs. Press Ctrl and C together.

**Check:** You read "The console is stopped."

To go on tomorrow, open the console again. The page from today no longer works.
You can close it.

**Next:** [make a backup](BACK-UP-AND-RESTORE.md) before you put in things that
matter. After that, [bring in your files](BRING-IN-FILES.md).
