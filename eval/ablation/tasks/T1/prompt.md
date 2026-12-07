The `recall WORDS` command searches what was said in past sessions. It has a problem: the product injects the same rulebook text into many sessions, so when the person searches for words from one of their rules, dozens of identical injected copies (newest first) fill the results and push the message where they originally said it out of the list.

Fix it: turns whose matched line is the same text are shown as one result, the newest of them, with a note at the end of its snippet saying how many copies there were and the date of the oldest, in exactly this form: ` (50 copies, first 2026-12-01)`. Show the note only when there is more than one copy. `-n N` counts results, not copies. Different matched lines stay separate results, newest first.

Size: the product's Python code is capped by tests/test_core.py test_the_product_stays_small at 3908 lines; the lead approved raising that cap to 3920 for this change, and no further.
