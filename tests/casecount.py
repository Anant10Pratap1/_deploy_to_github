"""
Case counter. A unittest *test method* often loops over thousands of
randomized inputs. `case()` asserts one such input and counts it, so the
runner can report two honest numbers: test methods, and individual
checked cases.
"""
import threading

_LOCK = threading.Lock()
COUNT = {"cases": 0}


def case(test, cond, msg=""):
    with _LOCK:
        COUNT["cases"] += 1
    if not cond:
        test.fail(msg or "case failed")


def close(test, a, b, tol, msg=""):
    with _LOCK:
        COUNT["cases"] += 1
    if abs(a - b) > tol:
        test.fail(f"{msg} |{a} - {b}| = {abs(a - b)} > {tol}")


def angle_close(test, a, b, tol, msg=""):
    d = abs((a - b + 180.0) % 360.0 - 180.0)
    with _LOCK:
        COUNT["cases"] += 1
    if d > tol:
        test.fail(f"{msg} angular diff {d} > {tol} ({a} vs {b})")
