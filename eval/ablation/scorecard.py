"""usage: python3 scorecard.py [MODEL_SUFFIX] -> per-cell scores, price, the pre-registered verdicts and the deletion-table row (eval-design.md s6).
A run counts only with audit void == False and a judged score_total; anything else is listed as missing. Tasks: T1, T3 (T2 is a sanity cell)."""
import glob, json, os, statistics, sys
E = os.path.dirname(os.path.abspath(__file__)); M = sys.argv[1] if len(sys.argv) > 1 else "opus-5-5"; TASKS = ("T1", "T3")
cells, missing, canon = {}, [], {}
for r in sorted(glob.glob(os.path.join(E, "runs", "T?-[ABCD]-[0-9]*-%s" % M))):
    t, c, rep, _ = os.path.basename(r).split("-", 3)
    a = json.load(open(os.path.join(r, "audit.json"))) if os.path.exists(os.path.join(r, "audit.json")) else {"void": None}
    g = json.load(open(os.path.join(r, "grade.json"))) if os.path.exists(os.path.join(r, "grade.json")) else {}
    if a["void"] is not False or "score_total" not in g: missing.append("%s (void=%s, judged=%s)" % (os.path.basename(r), a["void"], "score_total" in g)); continue
    cells.setdefault((t, c), []).append({"s": g["score_total"], "canon": a["read_canon"], "usd": a["cost_usd"], "sec": a["seconds"], "turns": a["turns"], "tok": a["first_call_input_tokens"]})
med = lambda xs: statistics.median(xs) if xs else None
print("cell     n  median  scores                 canon-read  med $   med s  med turns")
for (t, c), v in sorted(cells.items()):
    print("%s-%s  %2d  %5.2f   %-22s %d/%d       %5.2f  %5d  %5d" % (t, c, len(v), med([x["s"] for x in v]), [x["s"] for x in v],
          sum(x["canon"] for x in v), len(v), med([x["usd"] or 0 for x in v]), med([x["sec"] or 0 for x in v]), med([x["turns"] or 0 for x in v])))
for m in missing: print("missing:", m)
def m(t, c, drop_canon=False):
    v = [x["s"] for x in cells.get((t, c), []) if not (drop_canon and x["canon"])]
    return med(v) if len(v) >= 2 else None
# ceiling guard: a task where D's median is >= 9 of 10 cannot show that text helps, so it decides nothing
disc = [t for t in TASKS if m(t, "D") is not None and m(t, "D") < 9]
print("discriminating tasks (D median < 9):", disc, "| ceiling:", [t for t in TASKS if m(t, "D") is not None and m(t, "D") >= 9])
def verdict(big, small):
    if len(disc) < 2: return "UNDECIDED", "fewer than 2 discriminating tasks: add a task (next: cb442e7)"
    xs = [(m(t, big), m(t, small, drop_canon=(big, small) == ("A", "B"))) for t in disc]
    if any(None in x for x in xs): return "UNDECIDED", "a cell has fewer than 2 counted runs: rerun it"
    if all(b >= s + 2 for b, s in xs): return "KEEP", "beats by >= 2 on every discriminating task %s" % xs
    return ("CUT", ("HARMFUL, " if all(s >= b + 2 for b, s in xs) else "not earned, ") + str(xs))
ab, bc = verdict("A", "B"), verdict("B", "C")
print("A vs B:", *ab); print("B vs C:", *bc)
print("C vs D (report only):", [(t, m(t, "C"), m(t, "D")) for t in TASKS])
TABLE = {("KEEP", "KEEP"): "row 1: no change. Worker sessions keep the rulebook (canon/core.md + Learned here) and .sisi/rules.md.",
         ("KEEP", "CUT"): "row 2: no change. The rulebook earned its place; project rules alone did not, but rulebook-without-project-rules was never run, so nothing is deleted (follow-up cell).",
         ("CUT", "KEEP"): "row 3: worker sessions stop loading the rulebook (canon/core.md text and the Learned here section); they keep .sisi/rules.md and the project pointer.",
         ("CUT", "CUT"): "row 4: worker sessions stop loading the rulebook and .sisi/rules.md and the project pointer; they get only their brief."}
print("DELETION:", TABLE.get((ab[0], bc[0]), "row 5: no change (an UNDECIDED pair); rerun or add a task as printed above."))
