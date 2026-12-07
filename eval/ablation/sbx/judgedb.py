"""Writes to stdout a fresh opencode database (bytes) holding only the schema, the migration record and the opencode (Go) login rows:
no sessions, projects, instructions or other credentials. bwrap writes it into the judge sandbox's tmpfs HOME; it never touches disk."""
import os, sqlite3, sys
src = sqlite3.connect("file:%s?mode=ro" % os.path.expanduser("~/.local/share/opencode/opencode.db"), uri=True)
dst = sqlite3.connect(":memory:")
for (sql,) in src.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY type='table' DESC"):
    try: dst.execute(sql)
    except sqlite3.OperationalError: pass
def copy(table, where="1"):
    rows = src.execute("SELECT * FROM %s WHERE %s" % (table, where)).fetchall()
    if rows: dst.executemany("INSERT INTO %s VALUES (%s)" % (table, ",".join("?" * len(rows[0]))), rows)
for t in ("migration", "account", "account_state", "control_account"):
    copy(t)
copy("credential", "integration_id = 'opencode'")
dst.commit(); sys.stdout.buffer.write(dst.serialize())
