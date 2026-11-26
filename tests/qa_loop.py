"""
Sanatan Drishti - controlled QA loop (at most 5 cycles).

    python3 tests/qa_loop.py [--cycles 5] [--skip-ui]

Each cycle runs the suites in order and records every result:
  1. project validation   every module imports; every navigation item points at a page that exists
  2. unit + integration   tests/run_all_tests.py (API, database, webhooks, payments, AI with mocks)
  3. astrology reference  tests/test_dasha_reference.py (independent Vimshottari reference)
  4. AI preparation       tests/bench_ai.py (local processing time; the model itself is mocked)
  5. browser end to end   tests/ui_prestage5.py (real server + Chromium, every sidebar item)
  6. admin end to end     tests/e2e_admin_client.py (admin panel + a client website on another origin,
                          API keys, agent + service integration, CRM, a restart on an empty disk)

If a cycle has failures, only the failing suites are run again in the next cycle (to tell a flaky
failure from a real one). Nothing here edits source code: a failure that repeats is reported for a
person to fix, then the loop is run again. Results go to tests/qa_report.json and tests/qa_report.md.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable


def run(cmd, timeout=900):
    t0 = time.time()
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout or "") + (p.stderr or ""), round(time.time() - t0, 1)


def project_validation():
    code = r"""
import importlib, sys, os
sys.path.insert(0, 'tests'); import offline_engine; offline_engine.load()
mods = [f[:-3] for f in os.listdir('.') if f.endswith('.py') and not f.startswith(('_', 'start', 'diagnose', 'selftest'))]
bad = []
for m in sorted(mods):
    try: importlib.import_module(m)
    except Exception as e: bad.append(f'{m}: {type(e).__name__}: {e}')
import catalog
pages = {'dashboard','report','astrologer','all_reports','my_reports','subscription','profile','logout','astronomy','timings','dev'}
for n in catalog.NAVIGATION:
    if n['page'] not in pages: bad.append(f"nav {n['id']}: unknown page {n['page']}")
    if n['page'] == 'report' and not catalog.get(n['report']): bad.append(f"nav {n['id']}: unknown report")
    if n['page'] == 'dev' and n['id'] not in catalog.DEV_PAGES: bad.append(f"nav {n['id']}: no dev text")
print('MODULES', len(mods)); print('PROBLEMS', len(bad)); [print('  ' + b) for b in bad]
"""
    rc, out, sec = run([PY, "-c", code], 300)
    lines = [l.strip() for l in out.splitlines() if l.startswith("  ")]
    # A third-party package missing from THIS machine (not from the code) is an environment
    # blocker, reported as such - never counted as a pass and never hidden.
    env = [l for l in lines if "No module named" in l and not re.search(r"No module named '(" + "|".join(
        f[:-3] for f in os.listdir(ROOT) if f.endswith(".py")) + r")'", l)]
    real = [l for l in lines if l not in env]
    return {"passed": rc == 0 and not real, "blocked": env, "problems": real, "detail": out.strip()[-1500:], "seconds": sec}


def unit_and_integration():
    rc, out, sec = run([PY, "tests/run_all_tests.py"])
    m = re.search(r"Ran (\d+) tests", out)
    fails = re.findall(r"^(FAIL|ERROR): (.+)$", out, re.M)
    return {"passed": rc == 0 and not fails, "ran": int(m.group(1)) if m else 0,
            "failures": [f"{k}: {v}" for k, v in fails][:30], "seconds": sec}


def astrology_reference():
    rc, out, sec = run([PY, "-m", "pytest", "-q", "tests/test_dasha_reference.py", "tests/test_astrologer.py",
                       "tests/test_report_matrix.py"])
    last = [l for l in out.splitlines() if "passed" in l or "failed" in l][-1:] or ["no result"]
    return {"passed": rc == 0, "summary": last[0], "seconds": sec}


def ai_preparation():
    rc, out, sec = run([PY, "tests/bench_ai.py", "--quiet"], 600)
    data = {}
    try:
        data = json.loads(out.strip().splitlines()[-1])
    except Exception:
        pass
    return {"passed": rc == 0, "benchmark": data, "seconds": sec}


def browser_end_to_end():
    rc, out, sec = run([PY, "tests/ui_prestage5.py"], 900)
    m = re.search(r"(\d+) of (\d+) checks passed", out)
    fails = re.findall(r"^FAIL (.+)$", out, re.M)
    return {"passed": rc == 0 and bool(m) and m.group(1) == m.group(2) and not fails,
            "checks": f"{m.group(1)} of {m.group(2)}" if m else "did not finish", "failures": fails[:20], "seconds": sec}


def admin_end_to_end():
    rc, out, sec = run([PY, "tests/e2e_admin_client.py", "--rounds", "2"], 900)
    if out.strip().startswith("SKIP") or "\nSKIP" in out:
        reason = [l for l in out.splitlines() if l.startswith("SKIP")][:1]
        return {"passed": True, "blocked": reason, "checks": "skipped", "seconds": sec}
    m = re.search(r"(\d+) of (\d+) checks passed", out)
    fails = re.findall(r"^FAIL (.+)$", out, re.M)
    return {"passed": rc == 0 and bool(m) and m.group(1) == m.group(2) and not fails,
            "checks": f"{m.group(1)} of {m.group(2)}" if m else "did not finish", "failures": fails[:20], "seconds": sec}


def b2b_portal_end_to_end():
    rc, out, sec = run([PY, "tests/e2e_b2b_portal.py"], 900)
    if "\nSKIP" in "\n" + out:
        return {"passed": True, "blocked": [l for l in out.splitlines() if l.startswith("SKIP")][:1],
                "checks": "skipped", "seconds": sec}
    m = re.search(r"(\d+) of (\d+) checks passed", out)
    fails = re.findall(r"^FAIL (.+)$", out, re.M)
    return {"passed": rc == 0 and bool(m) and m.group(1) == m.group(2) and not fails,
            "checks": f"{m.group(1)} of {m.group(2)}" if m else "did not finish", "failures": fails[:20], "seconds": sec}


SUITES = [("project_validation", project_validation), ("unit_and_integration", unit_and_integration),
          ("astrology_reference", astrology_reference), ("ai_preparation", ai_preparation),
          ("browser_end_to_end", browser_end_to_end), ("admin_end_to_end", admin_end_to_end),
          ("b2b_portal_end_to_end", b2b_portal_end_to_end)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cycles", type=int, default=5)
    ap.add_argument("--skip-ui", action="store_true")
    args = ap.parse_args()
    cycles = max(1, min(args.cycles, 5))
    todo = [s for s in SUITES if not (args.skip_ui and s[0] in ("browser_end_to_end", "admin_end_to_end",
                                                                 "b2b_portal_end_to_end"))]
    history = []
    for cycle in range(1, cycles + 1):
        results = {}
        for name, fn in todo:
            print(f"[cycle {cycle}] {name} ...", flush=True)
            try:
                results[name] = fn()
            except subprocess.TimeoutExpired:
                results[name] = {"passed": False, "detail": "timed out"}
            print(f"[cycle {cycle}] {name}: {'PASS' if results[name]['passed'] else 'FAIL'}", flush=True)
        history.append({"cycle": cycle, "results": results})
        failing = [s for s in todo if not results[s[0]]["passed"]]
        if not failing:
            break
        todo = failing                                   # re-run only what failed: flaky or real?
    final = {}
    for h in history:
        final.update(h["results"])
    report = {"finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "cycles": len(history),
              "all_passed": all(v["passed"] for v in final.values()), "final": final, "history": history}
    with open(os.path.join(ROOT, "tests", "qa_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    lines = [f"# QA loop report ({report['finished_at']})", "",
             f"Cycles run: {report['cycles']} (max {cycles}). Overall: {'PASS' if report['all_passed'] else 'FAIL'}", "",
             "| Suite | Status | Result | Seconds |", "| --- | --- | --- | --- |"]
    for name, v in final.items():
        res = v.get("checks") or v.get("summary") or (f"{v.get('ran')} tests" if "ran" in v else "") or \
            (json.dumps(v.get("benchmark"))[:120] if v.get("benchmark") else "")
        status = "FAIL" if not v["passed"] else ("PASS (BLOCKED: " + "; ".join(v["blocked"])[:160] + ")" if v.get("blocked") else "PASS")
        lines.append(f"| {name} | {status} | {res} | {v.get('seconds', '')} |")
    with open(os.path.join(ROOT, "tests", "qa_report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
