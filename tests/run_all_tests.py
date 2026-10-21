#!/usr/bin/env python3
"""
Run the whole Sanatan Drishti test-suite and report two honest numbers:

  * test methods  - how many unittest functions ran
  * checked cases - how many individual randomized/parameterised inputs
                    were asserted inside them (see casecount.py)

Usage (from the project folder):
    python tests/run_all_tests.py            # everything
    python tests/run_all_tests.py -v         # verbose
Exit status is non-zero if anything failed.
"""
import os, sys, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import casecount  # noqa: E402


def main(argv):
    verbosity = 2 if "-v" in argv else 1
    suite = unittest.defaultTestLoader.discover(HERE, pattern="test_*.py")
    t0 = time.time()
    result = unittest.TextTestRunner(verbosity=verbosity).run(suite)
    dt = time.time() - t0
    cases = casecount.COUNT["cases"]
    asserts = result.testsRun
    print("\n" + "=" * 70)
    print(f"test methods run : {asserts}")
    print(f"checked cases    : {cases}   (individual inputs asserted inside those methods)")
    print(f"failures/errors  : {len(result.failures)} / {len(result.errors)}")
    print(f"skipped          : {len(result.skipped)}  "
          + ("(" + "; ".join(sorted({r for _, r in result.skipped})) + ")" if result.skipped else ""))
    print(f"wall time        : {dt:.1f}s")
    print("=" * 70)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
