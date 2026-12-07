"""usage: python3 build_conditions.py TASK -> tasks/TASK/cond/{A,B,C}.md: each condition's text as of the task's parent commit.
A = canon/core.md at the parent + the 'Learned here' lines of today's rulebook dated strictly before the parent's day + B;
B = the project pointer + .sisi/rules.md at the parent; C = one line of project facts. No text from after the parent."""
import os, re, subprocess, sys
E = os.path.dirname(os.path.abspath(__file__)); T = sys.argv[1]; SRC = os.environ.get("SISI_SRC", "/home/swaits/Code/sisi")
P = open(os.path.join(E, "tasks", T, "commit")).read().strip() + "^"
git = lambda *a: subprocess.run(["git", "-C", SRC, *a], capture_output=True, text=True, check=True).stdout
day = git("log", "-1", "--format=%cd", "--date=format:%Y-%m-%d", P).strip()
today = open(os.path.join(E, "conditions", "A.md")).read()
learned = today[today.index("## Learned here"):today.index("# Project rules")]
head, lines = learned.split("\n- ", 1)[0], ["- " + l for l in learned.split("\n- ", 1)[1].split("\n- ")]
keep = [l.rstrip() for l in lines if (d := re.findall(r"20\d\d-\d\d-\d\d", l)) and max(d) < day]
proj = git("show", P + ":.sisi/rules.md")
proj = proj[proj.index("- "):] if "- " in proj else proj
B = "# This project\n\nsisi: see README.md for what it is and how to use it, and SPEC.md for the objective and design.\n\n# Project rules (.sisi/rules.md)\n\n" + proj.strip() + "\n"
A = git("show", P + ":canon/core.md").rstrip() + "\n\n" + head.rstrip() + "\n\n" + "\n".join(keep) + "\n\n" + B
d = os.path.join(E, "tasks", T, "cond"); os.makedirs(d, exist_ok=True)
for k, v in {"A": A, "B": B, "C": open(os.path.join(E, "conditions", "C.md")).read()}.items(): open(os.path.join(d, k + ".md"), "w").write(v)
print(T, "parent day", day, "learned kept %d of %d" % (len(keep), len(lines)), {k: os.path.getsize(os.path.join(d, k + ".md")) for k in "ABC"})
