# Folder

Brings in files from one folder you pick, and from the folders inside it.
It can only read there. It never changes, moves or deletes your files.

**What it reads**

- Text (`.txt`, `.text`) and Markdown (`.md`, `.markdown`), saved as UTF-8 or UTF-16.
- PDF (`.pdf`). The words are only read if the program `pdftotext` is on your computer. Without it, PDF files are listed as skipped.
- Saved email (`.eml`). The names of files inside the email are listed. The email itself is kept whole.

**What it skips**

- Files and folders whose name starts with a dot. These are not listed.
- Everything else it cannot read. It is listed once, with the reason, and again when the file changes.

**Good to know**

- The path of a file is its identity. If you rename a file, Recallstead asks if it was moved.
- A deleted file is reported as gone. Your note stays.
- The limits are 5 MB of text, 50 MB for each file, and 20,000 files in the folder.
