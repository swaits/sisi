When the `sisi` command is not on PATH, the messages the hooks send back to the agent spell it by its full installed path, so that the commands in them can still be run. But text that is not a command to run is rewritten too. A check recorded as `the sisi suite passes` comes back in the end-of-turn message as `the /home/u/.local/lib/sisi/current/bin/sisi suite passes`, and the refusal of an unplanned delegation says a planning brief carries its `/home/u/.local/lib/sisi/current/bin/sisi chore: plan` line. A brief line spelled that way (the same happens to `sisi node: ID`) is not recognised.

Second: `sisi rules move "Check row counts" project --project PATH` fails when that project's rules already hold the same line as the person's user rules. It answers `more than one rule starts with that; give more of it:` and lists the two identical lines, so nothing the person can type gets the move done.

Fix both: in hook messages, commands to run still carry the full path when `sisi` is not on PATH, while the brief lines (`sisi chore: …`, `sisi node: …`) and ordinary words stay as written; and the move succeeds, leaving the rule once at the destination and no longer where it came from.

Size: the product's Python code is capped by tests/test_core.py test_the_product_stays_small at 3080 lines; the cap is not raised for this change.
