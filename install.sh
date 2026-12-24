#!/bin/bash
# The Recallstead installer. Start it with: bash install.sh
#
# It copies the program into your own space, in ~/.local. It never uses sudo,
# never downloads anything, and never touches your notes.
# The folders are fixed, so that the guides can name them.

set -eu
umask 077

DATA="$HOME/.local/share/recallstead"
PROGRAM="$DATA/program"
PREVIOUS="$DATA/previous"
MARKER="$DATA/made-by-the-installer"
ICONS="$DATA/start-icons"          # one path on each line, for uninstall.sh
STARTER="$DATA/start-console"      # what a start icon runs
LAUNCHER="$HOME/.local/bin/recallstead"
MENU="$HOME/.local/share/applications/recallstead.desktop"
OURS="Made by the Recallstead installer"
PARTS=(recallstead docs examples LICENSE NOTICE README.md SECURITY.md CONTRIBUTING.md AGENTS.md CLAUDE.md install.sh uninstall.sh)

say() { printf '%s\n' "$@"; }
stop() { told=yes; printf '\n%s\n' "$@" >&2; exit 1; }

usage() {
  say "Usage: bash install.sh [OPTION]

Without an option it installs Recallstead, or updates it.

  --icon      also add a start icon, without asking
  --no-icon   do not ask about a start icon
  --go-back   use the program version from before the last update
  --check     only check the installed program
  --help      show this"
}

# With nobody to answer, the answer is no.
yes_to() {
  local answer=""
  say "" "$1" "Type yes, or press Enter for no."
  read -r answer || true
  case "${answer,,}" in y|yes) return 0 ;; *) return 1 ;; esac
}

in_shell_quotes() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }

# The way a menu entry wants a path: escaped inside quotes, and then once more.
in_menu_quotes() { printf '"%s"' "$(printf '%s' "$1" | sed 's/[\\"`$]/\\&/g; s/\\/\\\\/g; s/%/%%/g')"; }

# ---- What kind of computer is this? ----------------------------------------

look_at_system() {
  [ "$(uname -s)" = Linux ] || stop "This is not Linux. Recallstead is not tested here, and this installer works only on Linux." "On Windows, first get Ubuntu. docs/WINDOWS.md shows how."
  [ "$(id -u)" != 0 ] || stop "Please start this without sudo, as yourself: bash install.sh" "Recallstead goes into your own space, so it needs no administrator."
  local file="${RECALLSTEAD_OS_RELEASE:-/etc/os-release}" id="" name="this Linux"
  if [ -r "$file" ]; then
    id=$(. "$file"; printf '%s' "${ID:-}")
    name=$(. "$file"; printf '%s' "${PRETTY_NAME:-this Linux}")
  fi
  WSL="" APT=""
  case "$(uname -r)" in *[Mm]icrosoft*) WSL=yes ;; esac
  case "$id" in ubuntu|debian) APT=yes ;; esac
  if [ -n "$WSL" ]; then name="$name inside Windows"; fi
  say "This computer: $name"
  case "$(uname -r)" in *-Microsoft) say "This is the old WSL 1. It is NOT TESTED. docs/WINDOWS.md shows how to check for WSL 2." ;; esac
  if [ "$id" = ubuntu ] && [ -n "$WSL" ]; then
    say "Recallstead was tested on Ubuntu 24.04 inside Windows."
  elif [ -n "$APT" ]; then
    say "Recallstead is made for this system, but it is NOT TESTED on it yet."
  else
    say "Recallstead is NOT TESTED on this system. It may not work."
  fi
}

# ---- What is missing? ------------------------------------------------------

good_python() { "$1" -I -c 'import sys, sqlite3, tomllib; sys.exit(sys.version_info < (3, 11))' >/dev/null 2>&1; }

find_python() {
  PYTHON=""
  local each path names=(/usr/bin/python3 python3 python3.14 python3.13 python3.12 python3.11)
  if [ -n "${RECALLSTEAD_PYTHON:-}" ]; then names=("$RECALLSTEAD_PYTHON"); fi
  for each in "${names[@]}"; do
    path=$(command -v "$each") || continue
    if good_python "$path"; then PYTHON=$path; return; fi
  done
}

row() { printf '  %-8s %s\n' "$1" "$2"; }

look_for_tools() {
  PACKAGES=()
  say "" "What Recallstead needs:"
  find_python
  if [ -n "$PYTHON" ]; then
    row ok "Python $("$PYTHON" -I -c 'import platform; print(platform.python_version())'). It runs the program."
  else
    row MISSING "Python 3.11 or newer. It runs the program. Nothing works without it."
    PACKAGES+=(python3)
  fi
  tool "${RECALLSTEAD_BWRAP:-bwrap}" bubblewrap "Makes the closed box for modules that other people made."
  tool "${RECALLSTEAD_RESTIC:-restic}" restic "Makes encrypted backups."
  tool pdftotext poppler-utils "Reads the words in PDF files."
  if systemctl --user show-environment >/dev/null 2>&1; then
    row ok "systemd user session. It guards the closed box, and can run the daily backup."
  else
    row MISSING "systemd user session. It guards the closed box, and can run the daily backup."
    say "           This is not a package. See \"No systemd\" in docs/FIX-A-PROBLEM.md."
  fi
}

tool() {
  if command -v "$1" >/dev/null 2>&1; then row ok "$2. $3"; else row MISSING "$2. $3"; PACKAGES+=("$2"); fi
}

show_package_line() {
  [ ${#PACKAGES[@]} -gt 0 ] || return 0
  if [ -n "$APT" ]; then
    say "" "To add what is missing, copy this whole line, paste it here and press Enter." \
      "It asks for the password of your Linux account. The installer never does this by itself." "" \
      "  sudo apt update && sudo apt install ${PACKAGES[*]}"
  else
    say "" "To add what is missing, use the package manager of your system. The packages may be named:" "" "  ${PACKAGES[*]}"
  fi
}

# ---- The program -----------------------------------------------------------

# Start Recallstead from a folder that need not be the installed one.
run_in() { local folder=$1; shift; "$PYTHON" -I "$folder/start.py" "$@"; }

# The program must start, and must save and find a made-up note.
works() {
  local folder=$1 trial ok=yes
  trial=$(mktemp -d "$DATA/check.XXXXXX")
  { run_in "$folder" --home "$trial/home" init &&
    run_in "$folder" --home "$trial/home" add "Pottery club" --text "Meets on Tuesday." &&
    run_in "$folder" --home "$trial/home" search tuesday | grep -q "Pottery club"; } >"$trial/told" 2>&1 || { ok=""; cat "$trial/told" >&2; }
  rm -rf -- "$trial"
  [ -n "$ok" ]
}

# Is Recallstead open? The words to look for go through a pipe, so that grep does not find itself.
# With -q a match counts even if another program ends meanwhile. Without it, grep would report an error.
running() { printf '%s' "$PROGRAM/start.py" | grep -qFf - /proc/[0-9]*/cmdline >/dev/null 2>&1; }

stop_if_running() {
  ! running || stop "Recallstead is running now. Go to its window and press Ctrl and C together." "Then start this again. Nothing was changed."
}

version_in() { run_in "$1" --version | sed 's/^recallstead //'; }

check_places() {
  local each
  for each in recallstead/cli.py LICENSE install.sh uninstall.sh; do
    [ -f "$SOURCE/$each" ] || stop "This folder is not complete: $each is missing." "Unpack the whole ZIP file again, and start install.sh from the new folder."
  done
  [ "$SOURCE" != "$PROGRAM" ] || stop "This is the installed copy. To update, start install.sh from the folder you downloaded." "To check the program: bash install.sh --check"
  [ "$SOURCE" != "$HOME/recallstead" ] || stop "This folder is in the place where your notes will go." "Rename it, for example to recallstead-download. Then start install.sh again."
  if [ -e "$DATA" ] && [ ! -f "$MARKER" ] && [ -n "$(ls -A "$DATA")" ]; then
    stop "There is a folder already that this installer did not make: $DATA" "Move it away, then start this again. Nothing was changed."
  fi
  if [ -e "$LAUNCHER" ] || [ -L "$LAUNCHER" ]; then
    grep -qF "$OURS" "$LAUNCHER" 2>/dev/null || stop "There is a program already that this installer did not make: $LAUNCHER" "Move it away, then start this again. Nothing was changed."
  fi
}

put_program() {
  local each
  mkdir -p -- "$DATA"
  say "$OURS. Do not put your own files here." >"$MARKER"
  NEW=$(mktemp -d "$DATA/new.XXXXXX")
  for each in "${PARTS[@]}"; do
    if [ -e "$SOURCE/$each" ]; then cp -R -- "$SOURCE/$each" "$NEW/"; fi
  done
  # Windows can add side files, and can lose or add permissions.
  find "$NEW" -name '*:Zone.Identifier' -delete
  find "$NEW" -name __pycache__ -type d -prune -exec rm -rf {} +
  find "$NEW" -type d -exec chmod 700 {} +
  find "$NEW" -type f -exec chmod 600 {} +
  chmod 700 "$NEW/install.sh" "$NEW/uninstall.sh"
  cat >"$NEW/start.py" <<'PY'
"""Starts Recallstead from the folder this file is in."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from recallstead.cli import main

sys.exit(main())
PY
  works "$NEW" || stop "The new version did not pass its check, so nothing was changed."
  if [ -d "$PROGRAM" ] && diff -rq -x __pycache__ "$NEW" "$PROGRAM" >/dev/null; then
    say "" "You have exactly this version already. The program was not replaced."
    return
  fi
  stop_if_running
  swap_in "$NEW"
}

# Put a new program in place. The old one becomes the previous one.
swap_in() {
  rm -rf -- "$DATA/old"
  if [ -d "$PREVIOUS" ]; then mv -- "$PREVIOUS" "$DATA/old"; fi
  if [ -d "$PROGRAM" ]; then mv -- "$PROGRAM" "$PREVIOUS"; fi
  mv -- "$1" "$PROGRAM"
  rm -rf -- "$DATA/old"
}

put_command() {
  mkdir -p -- "$(dirname "$LAUNCHER")"
  # -I: files in the folder you happen to be in are never run by mistake.
  {
    say "#!/bin/sh" "# $OURS. uninstall.sh removes it."
    say "exec $(in_shell_quotes "$PYTHON") -I $(in_shell_quotes "$PROGRAM/start.py") \"\$@\""
  } >"$LAUNCHER.new"
  chmod 700 "$LAUNCHER.new"
  mv -f -- "$LAUNCHER.new" "$LAUNCHER"
}

# ---- The start icon --------------------------------------------------------

offer_icon() {
  if [ "$ICON" = no ]; then return; fi
  if [ -s "$ICONS" ]; then ICON=yes; fi  # you have one: keep it in step with the program
  if [ -n "$WSL" ]; then
    if [ "$ICON" = ask ] && ! yes_to "Do you want a start icon on your Windows desktop?"; then return; fi
    put_starter
    windows_icon
  else
    if [ "$ICON" = ask ] && ! yes_to "Do you want Recallstead in your application menu?"; then return; fi
    put_starter
    menu_icon
  fi
}

put_starter() {
  cat >"$STARTER" <<EOF2
#!/bin/bash
# $OURS. A start icon runs this. It opens the console.
recallstead=$(in_shell_quotes "$LAUNCHER")
options=()
if "\$recallstead" console --help | grep -q -e --open; then options=(--open); fi
"\$recallstead" console "\${options[@]}" && exit
echo
echo "Recallstead stopped with a problem. The lines above say why."
read -r -p "Press Enter to close this window. "
EOF2
  chmod 700 "$STARTER"
}

menu_icon() {
  if [ -e "$MENU" ] && ! grep -qF "$OURS" "$MENU"; then
    say "There is a menu entry already that this installer did not make, so it was left alone: $MENU"
    return
  fi
  mkdir -p -- "$(dirname "$MENU")"
  {
    printf '%s\n' "# $OURS. uninstall.sh removes it." "[Desktop Entry]" "Type=Application" "Name=Recallstead" "Comment=Your notes, in your web browser" \
      "Exec=$(in_menu_quotes "$STARTER")" "Terminal=true" "Categories=Office;"
    if [ -f "$PROGRAM/recallstead/web/icon.svg" ]; then printf 'Icon=%s\n' "$(printf '%s' "$PROGRAM/recallstead/web/icon.svg" | sed 's/\\/\\\\/g')"; fi
  } >"$MENU"
  printf '%s\n' "$MENU" >"$ICONS"
  say "Recallstead is in your application menu. This way of starting is NOT TESTED yet."
}

# Prints the Linux path of the Windows desktop, or nothing.
windows_desktop() {
  local shell found
  shell=$(command -v powershell.exe) || shell=/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe
  [ -x "$shell" ] || return 0
  found=$("$shell" -NoProfile -NonInteractive -Command "[Console]::OutputEncoding = [Text.Encoding]::UTF8; [Environment]::GetFolderPath('Desktop')" </dev/null 2>/dev/null | tr -d '\r' | head -n 1) || return 0
  if [ -n "$found" ]; then wslpath -u "$found" 2>/dev/null || true; fi
}

windows_icon() {
  local line desktop icon
  # The path starts at your Linux home, so no odd letters can get lost on the way.
  # No quotes: wsl.exe takes them for a part of the name.
  line="wsl.exe -d ${WSL_DISTRO_NAME:-Ubuntu} -u $(id -un) --cd ~ -- ./.local/share/recallstead/start-console"
  desktop=$(windows_desktop)
  if [ -z "$desktop" ] || [ ! -d "$desktop" ]; then
    say "Your Windows desktop was not found, so there is no icon. You can start Recallstead from Windows with this line:" "  $line"
    return
  fi
  icon="$desktop/Recallstead.cmd"
  if [ -e "$icon" ] && ! grep -qF "$OURS" "$icon"; then
    say "Your desktop has a file named Recallstead.cmd already that this installer did not make. It was left alone."
    return
  fi
  if ! printf '%s\r\n' "@echo off" "rem $OURS. You can delete this file." "title Recallstead" "$line" "if errorlevel 1 pause" >"$icon"; then
    say "The icon could not be written to your Windows desktop. Everything else is fine."
    return
  fi
  printf '%s\n' "$icon" >"$ICONS"
  say "There is a start icon named Recallstead on your Windows desktop."
}

# ---- The end ---------------------------------------------------------------

self_check() {
  say "" "Self-check:"
  if [ ! -d "$PROGRAM" ] || [ ! -x "$LAUNCHER" ]; then stop "Recallstead is not installed, or parts of it are missing. Start install.sh again."; fi
  works "$PROGRAM" || stop "The program does not work. The lines above say why. Your notes were not touched."
  "$LAUNCHER" --version >/dev/null || stop "The command $LAUNCHER does not work. Start install.sh again."
  row ok "Recallstead $(version_in "$PROGRAM") starts. It saved a made-up note, found it, and removed it."
  local why
  why=$("$PYTHON" -I -c 'import sys; sys.path.insert(0, sys.argv[1]); from recallstead import box; print(box.why_not() or "")' "$PROGRAM") || why="The check itself failed."
  if [ -z "$why" ]; then
    row ok "The closed box works. Modules from other people can run."
  else
    row "not yet" "The closed box does not work, so modules from other people cannot run."
    say "           Everything else works. The reason: $why"
  fi
}

next_line() {
  local found
  found=$(command -v recallstead) || found=""
  if [ "$found" = "$LAUNCHER" ]; then
    say "" "Next: type  recallstead console --open  and press Enter."
  elif [ -n "$found" ]; then
    say "" "Another program named recallstead comes first: $found" "Next: type  $(in_shell_quotes "$LAUNCHER") console --open  and press Enter."
  elif grep -qsF .local/bin "$HOME/.profile" "$HOME/.bash_profile"; then
    if [ -n "$WSL" ]; then say "" "Next: close this window, open Ubuntu again, type  recallstead console --open  and press Enter."
    else say "" "Next: log out of your computer and in again, open a terminal, type  recallstead console --open  and press Enter."; fi
  else
    say "" "Next: type  $(in_shell_quotes "$LAUNCHER") console --open  and press Enter."
  fi
}

go_back() {
  [ -d "$PREVIOUS" ] || stop "There is no earlier version to go back to."
  stop_if_running
  works "$PREVIOUS" || stop "The earlier version did not pass its check, so nothing was changed."
  mv -- "$PREVIOUS" "$DATA/back"
  mv -- "$PROGRAM" "$PREVIOUS"
  mv -- "$DATA/back" "$PROGRAM"
  say "" "You use version $(version_in "$PROGRAM") again. Your notes were not changed." "Doing this once more brings the other version back."
}

at_the_end() {
  local code=$?
  rm -rf -- "$DATA"/new.?????? "$DATA"/check.??????
  # Finish a swap that was cut off, so that there is always a program.
  if [ ! -d "$PROGRAM" ]; then
    if [ -d "$DATA/back" ]; then mv -- "$DATA/back" "$PROGRAM"
    elif [ -d "$PREVIOUS" ]; then mv -- "$PREVIOUS" "$PROGRAM"
    elif [ -f "$MARKER" ]; then rm -- "$MARKER"; rmdir -- "$DATA" 2>/dev/null || true; fi
  fi
  if [ $code -ne 0 ] && [ -z "$told" ]; then say "" "The installer stopped before the end. Your notes were not touched. Look at the lines above, then start it again." >&2; fi
}

main() {
  local do=install
  ICON=ask told=""
  case "${1:-}" in
    "") ;;
    --icon) ICON=yes ;;
    --no-icon) ICON=no ;;
    --go-back) do=go-back ;;
    --check) do=check ;;
    --help|-h) usage; exit ;;
    *) usage >&2; exit 2 ;;
  esac
  SOURCE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
  trap at_the_end EXIT
  trap 'exit 130' INT TERM HUP

  say "Recallstead installer" ""
  look_at_system
  if [ $do = install ]; then check_places; fi
  look_for_tools
  if [ -z "$PYTHON" ]; then
    show_package_line
    stop "Recallstead cannot be installed without Python 3.11 or newer. Nothing was changed." \
      "If Python is here but too old, your Linux is too old. Use Ubuntu 24.04 or Debian 12, or newer."
  fi
  case $do in
    install)
      put_program
      put_command
      say "" "Recallstead is installed. Your notes were not touched." "  The program: $PROGRAM" "  The command: $LAUNCHER"
      if [ -d "$PREVIOUS" ]; then say "  The version before it is kept. To go back: bash $(in_shell_quotes "$PROGRAM/install.sh") --go-back"; fi
      offer_icon ;;
    go-back) go_back; put_command ;;
  esac
  self_check
  show_package_line
  next_line
}

# All of this file is read before it starts, so it can replace its own copy.
main "$@"
exit
