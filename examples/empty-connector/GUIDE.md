# My connector

One page for the owner, in plain words: what it brings in, what it needs, and
what it leaves out.

To make your own connector:

1. Copy this folder and give it a new `id` in `module.toml`.
2. In `main.py`, change `fetch()` so it reads your source.
3. Change `test/contract.json` so it fits your made-up samples.
4. Run `recallstead module test FOLDER` until everything passes.
5. Run `recallstead module add FOLDER`.

`docs/MODULES.md` describes the items and the requests.
