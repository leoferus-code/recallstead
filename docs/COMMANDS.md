# Commands

Everything the console does with your notes can also be done with commands. This
page is an overview. Each command explains itself:

```
recallstead --help
recallstead add --help
```

## Without installing

From the project folder, write `python3 -m recallstead` in place of `recallstead`:

```
python3 -m recallstead console
```

You need Linux and Python 3.11 or newer.

## Notes

```
recallstead init
recallstead add "Pottery club" --text "Meets on Tuesday." --label pottery
recallstead list
recallstead search tuesday
```

`init` makes the folder. You need it only once, and not if the console made it.
`list` shows the id of each note. Use it in `show`, `edit`, `rename`, `history`, `archive` and `delete`.

## Where your things are

They go in `~/recallstead`. To use another folder, put `--home FOLDER` before the
command, or set `RECALLSTEAD_HOME`.

- `brain/` is everything that matters.
- `state/` is the search index and drafts you are editing. The index can always be made again.
- `keys/` holds keys for modules, if you use any. It is private to your account, but not encrypted, and not in backups.
- `backup-settings/` holds the backup place and the recovery phrase, if you set up a backup.

## Bring in a folder

```
recallstead module add folder
recallstead source add my-files folder folder=/path/to/folder
recallstead source preview my-files
recallstead source pull my-files
recallstead tray
```

## A map

Write a small file, see "The map file" in [MODULES.md](MODULES.md), and then:

```
recallstead map try my-map.toml
recallstead map apply my-map.toml
recallstead map show
```

## Backup

```
recallstead backup setup /path/to/other/disk
recallstead backup now
recallstead backup practice
recallstead backup status
```

[BACKUP.md](BACKUP.md) explains them.
