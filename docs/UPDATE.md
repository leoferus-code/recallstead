# Update, and go back

Recallstead does not update by itself, and it does not look for new versions.
An update changes only the program. Your notes are not touched.

## Update

1. Make a backup first. [Back up](BACK-UP-AND-RESTORE.md) shows how.
2. Stop Recallstead: go to its window and press Ctrl and C together.
3. Download and unpack the new version, as in steps 1 and 2 of [Start here](START-HERE.md). Use a new folder.
4. Open a terminal in the new folder, type this and press Enter:

```
bash install.sh
```

The new version is tested before it takes the place of the old one. If the test
fails, you keep the old one.

**Check:** Type `recallstead --version` and press Enter. You see the new number.

You can delete the folder you downloaded. The installer made its own copy.

## Go back to the version before

The version before the last update is kept. Stop Recallstead, type this line in a
terminal, and press Enter:

```
bash ~/.local/share/recallstead/program/install.sh --go-back
```

**Check:** Type `recallstead --version` and press Enter. You see the earlier number.

The same line once more brings the newer version back.
