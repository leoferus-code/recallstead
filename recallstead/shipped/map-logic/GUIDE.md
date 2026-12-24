# Map logic

This module compares your notes with the rules in your map. For each note and
each group it answers: in, out, or not sure, with the reason.

It gets only the facts that your rules use. It keeps nothing and sends nothing.
Notes you keep from the assistant are never given to it.

The core sends it samples of its own as a test, so `test/` holds none.
