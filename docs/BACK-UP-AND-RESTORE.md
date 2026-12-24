# Back up, and practise a restore

A **backup** is a second copy of your notes in another place. To **restore** means
to get your notes back from it. This guide sets it up once. It takes about
fifteen minutes.

You need:

- **Another disk**, such as a USB disk. If your computer breaks, a copy on the same disk is lost too.
- **Paper and a pen.** You get twelve words that open the backup.
- The program `restic`. [Start here](START-HERE.md) installs it in step 3.

## Before you begin: make a folder on that disk

**On Windows:**

1. Connect the disk. See in the File Explorer which letter it has, for example `E:`.
2. Make a new folder on it, named `recallstead`.
3. In Ubuntu, the disk `E:` is named `/mnt/e`. So your folder is `/mnt/e/recallstead`.
4. Type `ls /mnt/e` in an Ubuntu window and press Enter. If you do not see your folder, see ["Ubuntu does not show my USB disk"](FIX-A-PROBLEM.md#ubuntu-does-not-show-my-usb-disk).

Do not use a folder in `/mnt/c`. Ubuntu itself is on the disk `C:`, so your notes
are there too. Recallstead cannot always see that.

**On Ubuntu:** connect the disk, open it, and make a new folder on it.

## Step 1. Choose the place

1. Open the console and go to “Settings”.
2. Press “Backup”, and then “Set up a backup”.
3. Type the address of your folder, for example `/mnt/e/recallstead`. You can also press “Choose a folder” and look for it.
4. Press “Use this folder”.

**Check:** You see twelve words with numbers. If you see a warning about the same
disk, choose another folder.

## Step 2. Write the twelve words on paper

These words are your **recovery phrase**. You see them only now.

- Write them with their numbers.
- Keep the paper away from the computer.
- Without these words, nobody can open the backup on another computer. Not even you.

Then press “They are on paper”. Type the three words it asks for, and press “Check my words”.

**Check:** You read "The place is ready."

## Step 3. Make the first backup

A backup holds everything, also items that still wait in Review. If the page says
that some of them may contain a password, look at those first. What you erase
later stays in the backups you made before.

Press “Back up now”.

**Check:** You read "Your notes are backed up". Press “Go on”.

## Step 4. Practise getting it back

Press “Practise a restore”. Recallstead puts the backup into a separate folder,
compares every file, and removes that copy again. Your own notes are not touched.

**Check:** After a while, the page shows the date of the practice that worked.

## Step 5. Every day by itself, if you want

Without this step, a backup is made only when you ask for it.

Press “Every day by itself”. The page shows one line. Copy it, paste it into a
terminal, and press Enter.

**Check:** Type `recallstead backup status` and press Enter. You read "Nothing to do."

- The disk must be connected at that time.
- **On Windows, it runs only while Ubuntu is running.** If it missed one, it makes it after Ubuntu starts again.
- Nobody sends you a message if a backup fails. Home in the console shows it.

## When you need your notes back

**On this computer:** go to “Settings”, press “Backup”, and then “Bring a backup
back”. The backup goes into a new folder. Your present notes stay as they are.

**On a new computer:**

1. Install Recallstead and connect the backup disk.
2. Open the console. On the first page, press “I have a backup to bring back”.
3. Say where the backup is, and type the twelve words. Then press “Bring it back”.
4. When it is done, press “Go on”, and then “Stop here, go to Home”.
5. Set up the backup again, as in step 1 above. Choose the same folder. You are asked for the same twelve words.

**Check:** You see your notes on Home.

The page may show you a long line to start the console next time. You need it
only if you chose another folder than the one that was filled in.

[BACKUP.md](BACKUP.md) has the rest: what is in a backup, how long backups stay,
how to use commands, and what to do if a backup is damaged.
