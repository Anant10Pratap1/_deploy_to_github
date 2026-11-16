#!/usr/bin/env python3
"""
Sanatan Drishti - look after paid customers from your own computer.

    python sd_admin.py status            who is signed in now, who paid lately
    python sd_admin.py remove ORDER_ID   stop that customer's pass
    python sd_admin.py restore ORDER_ID  undo a removal

It talks to the same admin API as the admin page, so it needs the same admin
token. The token is read from the ADMIN_TOKEN environment variable, or asked for
without echo; it is never taken from the command line (where it would stay in
your shell history). The address defaults to the live site; set SD_URL to change.

Standard library only. Nothing is written to disk.
"""

import getpass
import json
import os
import re
import sys
import urllib.error
import urllib.request

BASE = (os.getenv("SD_URL") or "https://sanatan-drishti.onrender.com").rstrip("/")
ORDER = re.compile(r"^order_[A-Za-z0-9]{8,32}$")


def call(method, path, token, body=None):
    request = urllib.request.Request(
        BASE + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"X-Admin-Token": token, "Content-Type": "application/json", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:      # a sleeping free host can take ~50 s
            return json.loads(response.read().decode() or "{}")
    except urllib.error.HTTPError as error:
        try:
            detail = json.loads(error.read().decode()).get("detail")
        except Exception:
            detail = None
        sys.exit(f"The server said {error.code}: {detail or 'no detail'}")
    except (urllib.error.URLError, TimeoutError) as error:
        sys.exit(f"Could not reach {BASE}: {type(error).__name__}")


def table(rows, columns):
    if not rows:
        print("  (none)")
        return
    widths = [max(len(title), *(len(str(r.get(key) or "")) for r in rows)) for title, key in columns]
    print("  " + "  ".join(title.ljust(w) for (title, _), w in zip(columns, widths)))
    for r in rows:
        print("  " + "  ".join(str(r.get(key) or "").ljust(w) for (_, key), w in zip(columns, widths)))


def main(argv):
    if not argv or argv[0] not in ("status", "remove", "restore"):
        sys.exit(__doc__)

    command = argv[0]
    token = os.getenv("ADMIN_TOKEN") or getpass.getpass("Admin token: ")

    if command == "status":
        data = call("GET", "/admin/passes", token)
        print(f"Paid reports: {'ON' if data.get('configured') else 'not switched on'} "
              f"(mode: {data.get('mode')}, payment required: {data.get('require_payment')})")
        print(f"\nSigned in now: {data.get('active_passes')} pass(es), {data.get('active_emails')} distinct e-mail(s)")
        table(data.get("active", []), [("Last seen", "last_seen"), ("E-mail", "email"), ("Order", "order_id")])
        print("\nRecent payments (from Razorpay):")
        table(data.get("recent_payments", []), [("Paid", "paid_at"), ("E-mail", "email"), ("Order", "order_id"),
                                                ("Delivered", "report_delivered"), ("Removed", "removed")])
        if data.get("recent_error"):
            print("\n!", data["recent_error"])
        return

    if len(argv) != 2 or not ORDER.match(argv[1]):
        sys.exit("Give one order id, like order_Abc123Def456Ghi.")

    answer = call("POST", f"/admin/passes/{'block' if command == 'remove' else 'unblock'}", token, {"order_id": argv[1]})
    print(("Removed " if answer.get("removed") else "Restored ") + answer.get("order_id", argv[1]))


if __name__ == "__main__":
    main(sys.argv[1:])
