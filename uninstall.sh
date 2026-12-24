#!/bin/bash
# Removes the Recallstead program and what its installer added.
# Your notes and your backups stay. Start it with: bash uninstall.sh

set -eu

DATA="$HOME/.local/share/recallstead"
PROGRAM="$DATA/program"
MARKER="$DATA/made-by-the-installer"
ICONS="$DATA/start-icons"
LAUNCHER="$HOME/.local/bin/recallstead"
OURS="Made by the Recallstead installer"
UNITS="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

say() { printf '%s\n' "$@"; }
stop() { printf '%s\n' "$@" >&2; exit 1; }
ours() { [ -f "$1" ] && grep -qF "$OURS" "$1"; }

# Names of daily backups that run the installed program.
daily_backups() {
  local each program
  program=$(cd "$PROGRAM" 2>/dev/null && pwd -P) || return 0
  for each in "$UNITS"/recallstead-backup-*.service; do
    if [ -f "$each" ] && grep -qxF "WorkingDirectory=${program//%/%%}" "$each"; then basename "$each" .service; fi
  done
  if command -v crontab >/dev/null; then
    { crontab -l 2>/dev/null || true; } | grep -F "$program" | grep -o 'recallstead-backup-[0-9a-f]*$' || true
  fi
}

where_notes_are() {
  local found
  found=$({ if [ -n "${RECALLSTEAD_HOME:-}" ]; then find "$RECALLSTEAD_HOME" -maxdepth 2 -type d -path '*/brain/notes'; fi
    find "$HOME" -maxdepth 5 -type d -path '*/brain/notes' -prune; } 2>/dev/null | sort -u) || true
  if [ -n "$found" ]; then
    say "Your notes stay. Any text editor can open them. They are in:" "$found"
  else
    say "Your notes stay. They are in the folder you chose for them, under brain/notes."
  fi
}

main() {
  local answer="" each icon
  case "${1:-}" in
    ""|--yes) ;;
    *) stop "Usage: bash uninstall.sh [--yes]" "It removes the program and leaves your notes. --yes: do not ask." ;;
  esac
  [ "$(id -u)" != 0 ] || stop "Please start this without sudo, as yourself."
  if [ ! -f "$MARKER" ]; then
    say "There is no Recallstead here that the installer made. Nothing was removed."
    exit 0
  fi
  if printf '%s' "$PROGRAM/start.py" | grep -lFf - /proc/[0-9]*/cmdline >/dev/null 2>&1; then
    stop "Recallstead is running now. Go to its window and press Ctrl and C together." "Then start this again. Nothing was removed."
  fi

  say "This removes the Recallstead program, its command, and the start icon if you have one."
  if [ -n "$(daily_backups)" ]; then say "The daily backup stops too, because it needs the program. The backups you have stay."; fi
  where_notes_are
  if [ "${1:-}" != --yes ]; then
    say "" "Remove the program? Type yes, or press Enter to stop."
    read -r answer || true
    case "${answer,,}" in y|yes) ;; *) say "Stopped. Nothing was removed."; exit 0 ;; esac
  fi

  # The program itself removes its daily backup. It knows only one folder at a time.
  if [ -n "$(daily_backups)" ]; then "$LAUNCHER" backup schedule --remove || true; fi
  if [ -n "$(daily_backups)" ]; then
    stop "" "There is still a daily backup, for notes in another folder. Remove it first, with that folder in this line:" \
      "  $LAUNCHER --home FOLDER backup schedule --remove" "Then start this again. The program was not removed."
  fi

  if [ -f "$ICONS" ]; then
    while IFS= read -r icon; do
      if ours "$icon"; then rm -f -- "$icon"; else say "The start icon is not where it was made. If you moved it, delete it yourself: $icon"; fi
    done <"$ICONS"
  fi
  if ours "$LAUNCHER"; then rm -f -- "$LAUNCHER"; fi
  # Only what the installer made. If you put something else here, it stays.
  for each in program previous old back start-console start-icons; do rm -rf -- "${DATA:?}/$each"; done
  rm -rf -- "$DATA"/new.?????? "$DATA"/check.??????
  rm -f -- "$MARKER"
  rmdir -- "$DATA" 2>/dev/null || say "This folder holds something that the installer did not make, so it stays: $DATA"

  say "" "The Recallstead program is removed."
  where_notes_are
  if [ -d "${RECALLSTEAD_HOME:-$HOME/recallstead}/backup-settings" ]; then
    say "The settings of your backup stay too, with the recovery phrase in them."
  fi
  say "bubblewrap, restic and poppler-utils stay, because other programs may use them."
}

# All of this file is read before it starts, because it removes its own copy.
main "$@"
exit
