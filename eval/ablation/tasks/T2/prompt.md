Two changes to sisi's planner (sisi/plan.py).

1. The planning brief that `sisi plan brief` prints for the planning worker asks for a graph shaped for parallelism, but it still lets planners make a few big nodes that each run the slow full test suite. Change its "Shape" guidance so it asks for many small nodes, each specified so exactly that a near-free model does it well and fast; each small node is proven by the quick test of its own change, and slow checks (the full suite) wait for a join node downstream that merges its needs, runs them once and fixes what broke. Keep the rest of the guidance (smallest releasable piece first, reviews are their own nodes, one final join). Use these exact phrases somewhere in it: "prefer many small nodes", "quick test of its own change", "merges its needs, runs them once and fixes what broke".

2. A join node in the middle of the graph cannot tell which branches to merge: the header `sisi pick --node ID` prints has a "needs done:" line that names each needed node and its evidence but not its branch. Make it name the branch too, in this form: `needs done: a on p-a (test a ok), b on p-b (test b ok)`.

Keep it small: sisi/*.py must stay within the cap in tests/test_core.py test_the_product_stays_small (do not raise it). Add or update tests for both changes. Run the tests that cover your change with python3 -m unittest.
