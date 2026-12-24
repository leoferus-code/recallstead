"""install.sh and uninstall.sh, in a made-up home folder with stand-ins for system programs."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from recallstead.backup_cli import schedule_name
from tests.helper import FAST

HERE = Path(__file__).resolve().parent.parent
PARTS = ("recallstead", "docs", "examples", "LICENSE", "NOTICE", "README.md", "SECURITY.md", "CONTRIBUTING.md", "AGENTS.md", "CLAUDE.md", "install.sh", "uninstall.sh")
# The only real programs the scripts find. Everything else is a stand-in or missing.
REAL = ("bash", "basename", "cat", "chmod", "cp", "diff", "dirname", "find", "grep", "head", "id", "ls", "mkdir", "mktemp", "mv", "rm", "rmdir", "sed", "sort", "tr")
NEVER = ("sudo", "su", "apt", "apt-get", "pip", "pip3", "curl", "wget", "git", "xdg-open")
TESTED = "microsoft-standard-WSL2"


@unittest.skipUnless(sys.platform == "linux", "the installer is for Linux")
class InstallTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """An unpacked ZIP from Windows: spaces in the path, no permission to run, and a side file."""
        cls.top = Path(tempfile.mkdtemp(prefix="recallstead-install-", dir=FAST))
        cls.addClassCleanup(shutil.rmtree, cls.top)
        cls.first = cls.unpack("1.0.1", "My Downloads/recallstead (1)")
        cls.second = cls.unpack("1.0.2", "My Downloads/it's new $HOME")

    @classmethod
    def unpack(cls, version, name):
        folder = cls.top / name
        folder.mkdir(parents=True)
        for part in PARTS:
            if (HERE / part).is_dir():
                shutil.copytree(HERE / part, folder / part, ignore=shutil.ignore_patterns("__pycache__"))
            else:
                shutil.copyfile(HERE / part, folder / part)
        (folder / "recallstead/__init__.py").write_text(f'__version__ = "{version}"\n')
        (folder / "install.sh:Zone.Identifier").write_text("[ZoneTransfer]\n")
        for path in folder.rglob("*"):
            path.chmod(0o755 if path.is_dir() else 0o644)
        return folder

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir=self.top))
        self.home = self.root / "home of Sam"
        self.bin = self.root / "bin"
        self.home.mkdir()
        self.bin.mkdir()
        (self.home / ".profile").write_text('PATH="$HOME/.local/bin:$PATH"\n')
        for name in REAL:
            (self.bin / name).symlink_to(shutil.which(name))
        for name in ("bwrap", "restic", "pdftotext", "systemctl"):
            self.stand_in(name, "exit 0")
        for name in NEVER:
            self.stand_in(name, f'echo "{name} $*" >>"{self.root}/called"; exit 1')
        self.system("ubuntu", "Ubuntu 24.04", TESTED)
        self.data = self.home / ".local/share/recallstead"
        self.command = self.home / ".local/bin/recallstead"

    def tearDown(self):
        self.assertFalse((self.root / "called").exists(), "a program was started that must never be started")

    def stand_in(self, name, lines):
        path = self.bin / name
        path.unlink(missing_ok=True)
        path.write_text(f"#!/bin/bash\n{lines}\n")
        path.chmod(0o755)

    def system(self, name, title, kernel, kind="Linux"):
        (self.root / "os-release").write_text(f'ID={name}\nPRETTY_NAME="{title}"\n')
        self.stand_in("uname", f'[ "$1" = -s ] && echo {kind} || echo 6.6.0-{kernel}')

    def run_it(self, *command, code=0, typed="", before=(), **env):
        env = {"HOME": str(self.home), "PATH": str(self.bin), "RECALLSTEAD_OS_RELEASE": str(self.root / "os-release"), "LANG": "C.UTF-8", **env}
        done = subprocess.run([*before, *map(str, command)], input=typed, env=env, cwd=self.root, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def install(self, *options, source=None, **more):
        return self.run_it("bash", (source or self.first) / "install.sh", *options, **more)

    def recallstead(self, *args, **more):
        return self.run_it(self.command, *args, **more)

    def uninstall(self, *options, **more):
        return self.run_it("bash", self.data / "program/uninstall.sh", *options, **more)

    def write_a_note(self):
        self.recallstead("init")
        self.recallstead("add", "Pottery club", "--text", "Meets on Tuesday.")
        return self.notes()

    def notes(self):
        return {str(path): path.read_bytes() for path in (self.home / "recallstead/brain/notes").rglob("*.md")}

    @staticmethod
    def everything(folder, leave_out):
        return {str(path): (path.lstat().st_mode, path.lstat().st_mtime_ns) for path in folder.rglob("*") if path != leave_out and leave_out not in path.parents}

    # ---- Installing --------------------------------------------------------

    def test_fresh_install_and_a_second_run(self):
        told = self.install()
        self.assertIn("Recallstead 1.0.1 starts", told)
        self.assertNotIn("MISSING", told)
        self.assertNotIn("sudo apt", told)
        self.assertNotIn("NOT TESTED", told)
        self.assertTrue(told.strip().splitlines()[-1].startswith("Next: close this window"), told)
        self.assertFalse((self.home / "recallstead").exists(), "the installer must not make the notes folder")
        self.assertFalse((self.data / "start-icons").exists(), "no answer must mean no icon")
        self.assertEqual([path for path in self.data.rglob("*") if "Zone.Identifier" in path.name or path.name.startswith("check.")], [])
        self.assertEqual(self.recallstead("--version"), "recallstead 1.0.1\n")
        before = self.write_a_note()

        told = self.install(PATH=f"{self.bin}:{self.command.parent}")
        self.assertIn("exactly this version already", told)
        self.assertIn("Next: type  recallstead console --open", told)
        self.assertFalse((self.data / "previous").exists(), "the same version again is not an update")
        self.assertEqual(self.notes(), before)

    def test_update_and_going_back(self):
        self.install()
        before = self.write_a_note()
        told = self.install(source=self.second)
        self.assertIn("Recallstead 1.0.2 starts", told)
        self.assertIn("--go-back", told)
        self.install(source=self.second)  # once more: the older version must still be there
        back = ("bash", self.data / "program/install.sh", "--go-back")
        self.assertIn("version 1.0.1 again", self.run_it(*back))
        self.assertEqual(self.recallstead("--version"), "recallstead 1.0.1\n")
        self.assertIn("version 1.0.2 again", self.run_it(*back))
        self.assertIn("Pottery club", self.recallstead("search", "tuesday"))
        self.assertEqual(self.notes(), before)
        self.assertIn("installed copy", self.run_it("bash", self.data / "program/install.sh", code=1))

    def test_a_broken_version_changes_nothing(self):
        broken = self.root / "broken"
        shutil.copytree(self.second, broken)
        (broken / "recallstead/search.py").write_text("raise SystemExit('broken')\n")
        self.assertIn("nothing was changed", self.install(source=broken, code=1))
        self.assertFalse(self.data.exists())
        self.install()
        self.assertIn("nothing was changed", self.install(source=broken, code=1))
        self.assertEqual(self.recallstead("--version"), "recallstead 1.0.1\n")
        self.assertEqual(sorted(path.name for path in self.data.iterdir()), ["made-by-the-installer", "program"])

    def test_not_while_it_is_open(self):
        self.install()
        console = subprocess.Popen([self.command, "--home", self.home / "x", "console"], env={"HOME": str(self.home), "PATH": str(self.bin)}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        # Other programs that end all the time must not hide the open console.
        busy = [subprocess.Popen(["bash", "-c", "while :; do /bin/true; done"]) for _ in range(4)]
        try:
            console.stdout.readline()
            self.assertIn("running now", self.install(source=self.second, code=1))
            self.assertIn("running now", self.uninstall("--yes", code=1))
        finally:
            for each in (console, *busy):
                each.kill()
                each.communicate()
        self.assertEqual(self.recallstead("--version"), "recallstead 1.0.1\n")

    # ---- What is missing ---------------------------------------------------

    def test_missing_tools(self):
        for name in ("bwrap", "restic", "pdftotext"):
            (self.bin / name).unlink()
        self.stand_in("systemctl", "exit 1")
        told = self.install()
        self.assertEqual(told.count("MISSING"), 4)
        self.assertIn("\n  sudo apt update && sudo apt install bubblewrap restic poppler-utils\n", told)
        self.assertIn("No systemd", told)
        self.assertIn("modules from other people cannot run", told)
        self.recallstead("--version")

    def test_missing_or_old_python(self):
        self.stand_in("old-python", "exit 1")  # it does not pass the question about its version
        told = self.install(code=1, RECALLSTEAD_PYTHON=str(self.bin / "old-python"))
        self.assertIn("sudo apt install python3\n", told)
        self.assertIn("too old", told)
        self.assertEqual([path.name for path in self.home.iterdir()], [".profile"])

    def test_other_systems(self):
        self.system("ubuntu", "Ubuntu 24.04", "generic")
        self.assertIn("NOT TESTED on it yet", self.install("--check", code=1))
        self.system("otherlinux", "Other Linux 9", "generic")
        (self.bin / "restic").unlink()
        told = self.install()
        self.assertIn("NOT TESTED on this system", told)
        self.assertNotIn("sudo", told)
        self.system("none", "None", "generic", kind="Darwin")
        self.assertIn("not Linux", self.install(code=1))
        self.system("ubuntu", "Ubuntu 24.04", TESTED)
        self.stand_in("id", "echo 0")
        self.assertIn("without sudo", self.install(code=1))

    def test_things_of_others_are_left_alone(self):
        self.command.parent.mkdir(parents=True)
        self.command.write_text("something else")
        self.assertIn("did not make", self.install(code=1))
        self.assertEqual(self.command.read_text(), "something else")
        self.command.unlink()
        self.data.mkdir(parents=True)
        (self.data / "mine.txt").write_text("mine")
        self.assertIn("did not make", self.install(code=1))
        self.assertEqual([path.name for path in self.data.iterdir()], ["mine.txt"])

    # ---- The start icon ----------------------------------------------------

    def test_icon_in_the_menu(self):
        self.system("ubuntu", "Ubuntu 24.04", "generic")
        self.install(typed="yes\n")
        entry = self.home / ".local/share/applications/recallstead.desktop"
        self.assertIn(f'Exec="{self.data}/start-console"\n', entry.read_text())
        self.assertIn("Terminal=true\n", entry.read_text())
        self.assertFalse((self.home / ".config").exists(), "nothing may start by itself")
        self.uninstall(typed="yes\n")
        self.assertFalse(entry.exists())

    def test_icon_on_the_windows_desktop(self):
        desktop = self.root / "Windows Desktop"
        desktop.mkdir()
        self.stand_in("powershell.exe", r"printf 'C:\\Users\\sam\\Desktop\r\n'")
        self.stand_in("wslpath", f'[ "$2" = \'C:\\Users\\sam\\Desktop\' ] && echo "{desktop}"')
        self.install("--icon", WSL_DISTRO_NAME="Ubuntu-24.04")
        icon = desktop / "Recallstead.cmd"
        text = icon.read_bytes().decode()
        self.assertIn('wsl.exe -d Ubuntu-24.04 -u ', text)
        self.assertEqual(text.count("\n"), text.count("\r\n"))
        self.uninstall("--yes")
        self.assertFalse(icon.exists())
        icon.write_text("mine")
        self.assertIn("left alone", self.install("--icon"))
        self.uninstall("--yes")
        self.assertEqual(icon.read_text(), "mine")

    def test_the_starter_opens_the_console_and_keeps_a_problem_on_the_screen(self):
        self.install("--icon")
        self.command.write_text('#!/bin/bash\n[ "$2" = --help ] && echo "  --open" || echo "asked: $*"\n')
        self.assertIn("asked: console --open", self.run_it(self.data / "start-console"))
        self.command.write_text('#!/bin/bash\n[ "$2" = --help ] || { echo "asked: $*"; exit 1; }\n')
        told = self.run_it(self.data / "start-console", typed="\n")
        self.assertIn("asked: console\n", told)
        self.assertIn("stopped with a problem", told)

    # ---- Uninstalling ------------------------------------------------------

    def test_uninstall_leaves_notes(self):
        self.install()
        before = self.write_a_note()
        self.assertIn("Nothing was removed", self.uninstall())
        self.assertTrue(self.command.exists())
        told = self.uninstall(typed="yes\n")
        self.assertIn(str(self.home / "recallstead/brain/notes"), told)
        self.assertEqual(self.notes(), before)
        left = {str(path.relative_to(self.home)) for path in self.home.rglob("*") if path.is_file()}
        self.assertEqual({name for name in left if not name.startswith("recallstead/")}, {".profile"})
        self.assertFalse(self.data.exists() or self.command.exists())
        self.assertIn("no Recallstead here", self.run_it("bash", self.first / "uninstall.sh"))

    def test_uninstall_stops_the_daily_backup(self):
        lines, units = self.root / "crontab", self.home / ".config/systemd/user"
        self.stand_in("crontab", f'if [ "$1" = -l ]; then cat "{lines}"; else cat >"{lines}.new"; mv "{lines}.new" "{lines}"; fi')
        self.install()
        self.write_a_note()
        mine, other = schedule_name(self.home / "recallstead"), schedule_name(self.home / "other")
        lines.write_text("0 7 * * * echo mine\n" + "".join(f"0 13 * * * cd '{self.data}/program' && run >/dev/null # {name}\n" for name in (mine, other)))
        units.mkdir(parents=True)
        (units / f"{mine}.timer").write_text("[Timer]\n")
        (units / f"{mine}.service").write_text(f"[Service]\nWorkingDirectory={self.data}/program\n")
        self.assertIn("another folder", self.uninstall("--yes", code=1))
        self.assertTrue(self.command.exists())
        self.assertEqual(list(units.iterdir()), [])
        self.recallstead("--home", self.home / "other", "backup", "schedule", "--remove")
        self.uninstall("--yes")
        self.assertEqual(lines.read_text(), "0 7 * * * echo mine\n")

    # ---- Where it writes ---------------------------------------------------

    def test_it_writes_only_in_the_home_folder(self):
        before = self.everything(self.top, self.home)
        self.install()
        self.assertEqual(self.everything(self.top, self.home), before)
        self.assertEqual({path.name for path in self.home.iterdir()}, {".profile", ".local"})

    def test_it_works_when_nothing_else_can_be_written(self):
        """The kernel refuses every write outside the home folder."""
        bwrap = os.environ.get("RECALLSTEAD_BWRAP") or shutil.which("bwrap")
        box = [bwrap, "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", *(["--ro-bind", FAST, FAST] if FAST else []), "--bind", str(self.home), str(self.home)]
        if not bwrap or subprocess.run([*box, "true"], capture_output=True).returncode:
            self.skipTest("bubblewrap does not work here")
        self.install("--icon", before=box)
        self.install(source=self.second, before=box)
        self.uninstall("--yes", before=box)


if __name__ == "__main__":
    unittest.main()
