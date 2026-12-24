# Bring in your files

You choose a folder. Recallstead reads the files in it and shows you what it
found. Nothing becomes a note until you say so. Your files are only read. They
are not changed, moved or deleted.

It can read:

- text files (`.txt`) and Markdown files (`.md`)
- PDF files, if `poppler-utils` is installed. A PDF that is only a picture, such as a scan, has no words to read.
- saved emails (`.eml`)

It cannot read Word files, photos or web pages. It lists them as skipped.

## Before you begin

Start with a small folder, not with everything you have. Ten files are enough to
see how it works.

**On Windows**, your files have another address in Ubuntu. The folder
`C:\Users\Sam\Documents\Pottery` is `/mnt/c/Users/Sam/Documents/Pottery`.

## Step 1. Choose the folder

1. Open the console and go to “Settings”.
2. Press “Look at the places”, and then “Add a place”.
3. The first time, you are asked if Recallstead may read a folder. Read the lines. Then press “Allow this”.
4. Press “Choose a folder” and open one folder after the other, until you are in the right one. On Windows, begin with `/mnt/c`, then `Users`, then your name. Then press “Use this folder”. You can also type the address yourself.
5. Press “Look inside”.

**Check:** You see up to ten of your files. Nothing is saved yet. If this is the
wrong folder, press “Choose another folder”.

## Step 2. Bring them in

Press “Bring them in”. When it is done, press “Go on”.

**Check:** You see the page “Review”, with your files in a list. They wait for you there.

## Step 3. Decide

For each one, choose:

- “Keep”: it becomes a note.
- “Later”: it stays in the list.
- “Leave out”: it does not come back, unless the file changes.

**Check:** After each choice you see “Undo”. Use it if you made a mistake.

Some files may be **held apart**, because they look like they hold a password or a
code. The check knows only common patterns, so look at your files yourself too.

## When you have new files

Recallstead looks in the folder only when you ask. Go to “Settings”, press
“Look at the places”, and then “Look for new items”. Only new and changed files come in.

## The same with commands

Do your [first day](FIRST-DAY.md) first, so that there is a folder for your notes.
In the second line, use the address of your own folder. Two of the commands ask
you to type a word, `add` or `accept`, before they go on.

```
recallstead module add folder
recallstead source add my-files folder folder=/mnt/c/Users/Sam/Documents/Pottery
recallstead source preview my-files
recallstead source pull my-files
recallstead tray
recallstead accept --source my-files
```

If the address has spaces, put it between quotes: `folder="/mnt/c/My files"`.
**Check:** `recallstead list` shows your new notes.

**Next:** [see your notes on a map](MIND-MAP.md).
