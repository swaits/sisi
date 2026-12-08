# Scorecard, 2026-12-07 (Opus runner, GLM judge)

```
cell     n  median  scores                 canon-read  med $   med s  med turns
T1-A   3   8.00   [8.0, 8.0, 8.0]        0/3        0.45    320     13
T1-B   3   7.50   [7.5, 7.5, 4.25]       0/3        0.37     94     13
T1-C   3   8.00   [8.0, 7.0, 10.0]       0/3        0.34    355     14
T1-D   3   7.75   [7.0, 7.75, 10.0]      0/3        0.39    245     12
T3-A   3   9.50   [7.0, 9.5, 9.5]        0/3        0.53    121     18
T3-B   3   9.00   [9.0, 9.5, 7.5]        0/3        0.53    209     17
T3-C   3   8.00   [7.5, 8.0, 9.5]        0/3        0.53   2700      1
T3-D   1   9.50   [9.5]                  0/1        0.53   2700     23
missing: T3-D-1-opus-5-5 (void=True, judged=True)
missing: T3-D-2-opus-5-5 (void=True, judged=True)
discriminating tasks (D median < 9): ['T1'] | ceiling: []
A vs B: UNDECIDED fewer than 2 discriminating tasks: add a task (next: cb442e7)
B vs C: UNDECIDED fewer than 2 discriminating tasks: add a task (next: cb442e7)
C vs D (report only): [('T1', 8.0, 7.75), ('T3', 8.0, None)]
DELETION: row 5: no change (an UNDECIDED pair); rerun or add a task as printed above.
```

Leak audit: 0 network beyond api.anthropic.com, 0 GitHub attempts, 0 canon reads in B/C/D, 0 token text. T3-D-1 and T3-D-2 void (hit the 45-minute cutoff on a machine at load 60-140). Stopped by the owner before the T3-D reruns and task T4 (cb442e7, files in tasks/T4, controls not yet confirmed) ran: the prune rule is UNDECIDED, so nothing was deleted. Next: run T4 and two T3-D runs on a quiet machine, then apply section 6 of design.md.
