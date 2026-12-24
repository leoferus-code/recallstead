# Get Ubuntu on Windows

Recallstead does not run in Windows itself. It runs in **Ubuntu**, a free system
from the Linux family. Windows can run Ubuntu in a window of its own. The part of
Windows that does this is called **WSL**. Your Windows programs and files stay as
they are.

You need Windows 11, or a recent Windows 10, and an account that is allowed to
install programs. The download is large.

These steps follow Microsoft's own guide:
https://learn.microsoft.com/windows/wsl/install

## Step 1. See if you have it already

1. Open the Start menu.
2. Type `PowerShell` and press Enter. A window opens where you can type commands. A **command** is a line you type, and then you press Enter.
3. Type this and press Enter:

```
wsl -l -v
```

**Check:** If you see a line with `Ubuntu` and the number `2` at its end, you
have what you need. Go to step 4. If you see anything else, go on with step 2.

If the number is `1`, you have the old kind. Type `wsl --set-version Ubuntu 2`,
press Enter, and wait until it is done.

## Step 2. Install it

1. Close the PowerShell window.
2. Open the Start menu and type `PowerShell` again. This time, right-click it and choose to run it as administrator. Windows asks if that is right. Say yes.
3. Type this and press Enter:

```
wsl --install
```

4. Wait until it is done. Then restart the computer.

**Check:** After the restart, open the Start menu and type `Ubuntu`. You see a
program with that name.

## Step 3. Choose a name and a password

1. Open Ubuntu. The first time, it needs a few minutes.
2. It asks for a user name. Use small letters without spaces, such as `sam`.
3. It asks for a password, twice. You see nothing while you type. That is normal.
4. Write the password down in a safe place. Ubuntu needs it when you install programs.

**Check:** You see a line that ends with a dollar sign. Ubuntu waits for a command.

## Step 4. Look at the version

In the Ubuntu window, type this and press Enter:

```
grep PRETTY_NAME /etc/os-release
```

**Check:** You see `Ubuntu 24.04` or a higher number. Only 24.04 was tested. With
a lower number, Recallstead does not work.

## Good to know

- **Your notes will be inside Ubuntu.** If you remove Ubuntu from Windows, or reset it, your notes are deleted with it. Make a backup on another disk.
- **Your Windows files are in reach.** In Ubuntu, the disk `C:` is named `/mnt/c`. So the Windows folder `C:\Users\Sam\Documents` is `/mnt/c/Users/Sam/Documents`.
- **To paste into Ubuntu**, press Ctrl, Shift and V together.

**Next:** go back to [Start here](START-HERE.md).
