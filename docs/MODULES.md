# Modules, connectors and the map

For people who make a module, and for owners who write a map.

A module is a folder with a small program. It runs in a closed box and can
only ask the core for things. Start from a copy of
`recallstead/shipped/reading-list` (a feature) or `examples/empty-connector`.

| In the folder | What it is |
|---|---|
| `module.toml` | The manifest: what it is, what it may do, its settings. |
| `main.py` | The program, or another name you give under `[run]`. |
| `GUIDE.md` | One page for the owner. |
| `test/` | Made-up samples. A module without them cannot be added. |

Test it with `recallstead module test FOLDER`. The module sees only the made-up
samples. When it is ready, add it with `recallstead module add FOLDER`. If
Recallstead is not installed, see [Commands](COMMANDS.md#without-installing).

## The manifest

Look at the two examples. Unknown lines are refused. Good to know:

- `kind` is `feature`, `connector` or `map-logic`. Other kinds are not ready yet.
- `read` and `write` name collections, such as `"collection:reading"`.
- `network` lists exact addresses with a port: `"mail.example.com:993"`.
- `secrets` names keys the owner gives, such as `"password"`.
- `core_api` is the core this was made for. This one is 1.0.
- Under `[needs]`, name programs in `/usr/bin`. A missing `required` one stops the module from being added.
- Setting types: `yes-no`, `text`, `number`, `choice` (with `options`), and `folder` (connectors only).

## One run

The program starts, reads one line of JSON, may ask the core for things, prints
one line of JSON, and ends. Each run starts fresh. Print nothing else; use
standard error for complaints. Python 3 and its standard library are there.

```json
{"v": 1, "id": "r1", "do": "run", "command": "show", "args": {}, "settings": {}}
{"v": 1, "id": "r1", "ok": true, "say": "Two books to read."}
```

`do` is `run` or `panel` for a feature. If it did not work, reply with
`"ok": false`, an `error` and one plain sentence in `say`. Errors: `not-allowed`,
`not-found`, `bad-request`, `too-big`, `too-slow`, `conflict`, `unavailable`, `internal`.

## What you can ask for

Print a line such as `{"v": 1, "id": "q1", "ask": "notes.find", "collection": "reading"}`
and read one line back. It has `ok`, and `error` and `say` if it was refused.

| `ask` | You send | You get |
|---|---|---|
| `notes.find` | `collection`, and if you like `contains`, `limit` (100 at most), `start` | `notes` with `note`, `title`, `version`, `facts`; and `more` |
| `notes.read` | `note` | `title`, `text`, `facts`, `version` |
| `notes.save` | new: `collection`, `title`; change: `note`, `version`. Also `text`, `labels`, `due`, `my` | `note`, `version` |
| `notes.propose` | `collection`, `title`, `text`, `labels` | nothing; it waits for the owner |
| `secret.get` | `name` | `value` |
| `connect` | `address` | `socket`: a local socket to connect to; start TLS on it yourself |
| `log` | `text` | nothing; the owner sees it after the run |

- Send the `version` you read. If the note changed since, you get `conflict`.
- A note you may not see is `not-found`, whatever the reason.
- `facts` of `notes.find` holds `label` (always a list), and if the note has them `added`, `created`, `updated`, `due` and the owner's own, such as `my.room`. `notes.read` also gives `collection`, `source`, `type` and `links_to`.
- In `notes.save`, `labels` takes the place of the whole list. To add one, send the old ones too.

## Panels

A reply may hold a `panel`. Its name must be in the manifest.

```json
{"panel": "list", "title": "To read", "pieces": [
  {"piece": "list", "items": [{"text": "Glaze handbook", "note": "n-7f3a",
    "buttons": [{"text": "Done", "command": "done", "args": {"note": "n-7f3a"}}]}]}
]}
```

| Piece | It has |
|---|---|
| `heading`, `text` | `text` |
| `list`, `tree` | `items` with `text`, and maybe `note`, `buttons`; in a tree also `items` |
| `button` | `text`, `command`, maybe `args` |
| `form` | `text` (on the button), `command`, `fields` with `id`, `label`, `type`: `text`, `yes-no`, `number`, `date`, `choice` (with `options`) |
| `chart` | `kind`: `bar` or `line`; `points` with `text` and `value`; maybe `title` |
| `note` | `note`, `text` |

`{"panel", "title", "items"}` without `pieces` is a short way to write one list.

## Samples of a feature

Each file `test/*.json` starts with an empty brain:

```json
{"notes": [{"id": "n-1", "title": "Glaze handbook", "collection": "reading", "labels": ["clay"], "added": "2030-03-01"}],
 "steps": [{"request": {"do": "run", "command": "show"}, "expect": {"ok": true, "say": "n-1  Glaze handbook"}}]}
```

`expect` names only what matters. Lists must have the same length.

## Connectors

`commands` lists `describe`, `check`, `preview`, and `pull` or `submit` or both.
Each request also has `source`, the name the owner gave.

| `do` | Reply |
|---|---|
| `describe` | `reads` and `leaves`, one sentence each |
| `check` | `say`, or an error that says what to fix |
| `preview` | `items` (10 at most), `problems` |
| `pull`, with `bookmark` (text, or null the first time) | `items` (100 at most), `problems`, `next_bookmark`, `more` |
| `submit`, with `data` | `items`, `problems` |

An item:

```json
{"format": 1, "source": "my-folder", "source_id": "a1", "title": "Kiln test results",
 "status": "present", "content_type": "text/markdown", "text": "The glaze cracked.",
 "created": "2030-03-02T10:00:00Z", "modified": null, "labels": ["pottery"], "extra": {},
 "attachments": [{"name": "shelf.jpg", "type": "image/jpeg", "file": "out/shelf.jpg"}]}
```

- `source_id` never changes for the same thing. `status` is `present`, `moved` or `gone`.
- Never guess a date. Leave it null.
- You start in an empty work folder. Put files in `out/` there. All files of one batch together: 300 MB at most.
- Limits: 5 MB of text and 50 MB for a file. List bigger ones in `problems` as `{"source_id", "error", "say"}`.
- One reply is 16 MB at most. Send less and set `more`.
- A folder the owner picked is in `settings`, and you can only read there.

`test/contract.json` has `settings`, `expect` with `items` (how many good ones)
and the ids of three samples: `no_date`, `too_big` and `bad_item`. A connector
with a folder setting also gives `files`, and one with `submit` gives `submit`, the data.
The test checks repeats, a crash, missing dates, a huge item and a bad item.

## The map file

```toml
format = 1

[[group]]
id = "g1"
name = "Pottery"
all = [ { field = "label", is = "pottery" } ]
none = [ { field = "label", is = "finished" } ]

[[group]]
id = "g2"
name = "Recent tests"
parent = "g1"
all = [ { field = "created", within_days = 90 } ]

[[filter]]
id = "f1"
name = "From my folder"
all = [ { field = "source", is = "my-folder" } ]

[filing]
suggest_split_after = 7
```

Every `all` rule must fit, one of `any` must fit, and no `none` rule may fit.

- **Fields:** `label`, `collection`, `source`, `type`, `title`, `text`, `added`, `created`, `updated`, `due`, `links_to`, and your own, such as `my.room`.
- **Tests:** `is`, `is_not`, `one_of`, `contains`, `before`, `after`, `within_days`, `exists`.
- `within_days` counts in both directions: 7 days ago and 7 days ahead both fit 7.
- Capitals and extra spaces do not matter.
- A group may also have a `question` and a `color`. A group without rules is a heading.

**When a note lacks the fact:** a missing `created` or `updated` date is "not
sure". For `is_not` the answer is yes. For everything else it is no. Change it
for one rule with `if_missing = "not-sure"` or `if_missing = "no"`.

## Map logic

A `map-logic` module has no permissions, commands or settings. It answers two requests:

- `describe`: reply with `tests`, all tests it knows. Tests of its own start with its id: `near.distance`.
- `judge`: gets `today`, `notes` (each `id` and `facts`) and `map` (`groups` and `filters`). Each rule is `{"field", "test", "value", "if_missing"}`.

It replies with `answers`, one for every note and every group and filter:

```json
{"note": "n-7f3a", "group": "g2", "answer": "not-sure", "rule": 0, "say": "This note has no created date."}
```

`answer` is `in`, `out` or `not-sure`. `rule` is the number of the rule that
decided, counted from 0 through `all`, then `any`, then `none`; null if the
parent decided. The core tries every logic on its own samples before it may do the job.
