# Pay first, then get the report (Razorpay, no database)

A customer pays for one report on Razorpay, the server checks the payment, and only then is the report written. The
site stores **no customer e-mail, no phone number and no payment record**. Razorpay is the record.

Status: built and tested against a local imitation of Razorpay. **Not yet run against a real Razorpay account.** Use
Razorpay's *test* keys first (below).

## How it works

1. The visitor fills in birth details and presses the button. If payment is required they see the price and a Pay button.
2. The server creates a Razorpay **order** for the price set in `SD_REPORT_PRICE_INR` (the browser cannot change it) and
   the browser is sent to Razorpay's hosted checkout (UPI, cards, netbanking).
3. Razorpay sends the customer back to `/pay/callback` with a signature. The server checks the signature, then asks
   Razorpay itself whether that order is fully paid and is one of ours. Only then does it sign a **pass**.
4. The pass is a small signed ticket (order number + expiry, nothing personal) kept in the customer's browser. The page
   sends it with the report request and the report starts by itself.
5. When a *complete* report has been delivered the server writes "used" onto the Razorpay order. The same payment cannot
   buy a second report. If the report fails (model down, chart-only fallback) nothing is used and the customer can retry.

What lives where:

| Thing | Where | Survives a restart |
|---|---|---|
| Customer's e-mail, phone, payment | Razorpay (they collect it at checkout anyway) | yes |
| "Report delivered" / "customer removed" marks | notes on the Razorpay order | yes |
| The pass | the customer's browser (valid `SD_PASS_HOURS`, default 24) | yes (it is stateless) |
| "Signed in now" list for the admin | server memory | **no** (empty after a restart) |
| Anything on our disk | nothing | n/a |

## Switching it on

Set on the web service (Render → Environment). Secrets are entered by you only.

| Variable | What |
|---|---|
| `RAZORPAY_KEY_ID` | `rzp_test_...` while testing, `rzp_live_...` to sell |
| `RAZORPAY_KEY_SECRET` | the matching secret |
| `SD_PASS_SECRET` | 32+ random characters (signs passes). A different value from every other secret |
| `SD_REPORT_PRICE_INR` | price of one report in whole rupees. There is no default: it is your decision |
| `SD_PASS_HOURS` | optional, default 24 |
| `SD_REQUIRE_PAYMENT` | `1` makes the full report need payment. Off by default, so nothing changes until you say so |

Left unset, none of this is active and the site behaves as before. The admin Overview and the *Paid customers* tab show
whether it is on and whether it is test or live.

Suggested order: (1) set the three Razorpay/pass variables with **test** keys and `SD_REPORT_PRICE_INR`, leave
`SD_REQUIRE_PAYMENT` off, (2) make one test payment with Razorpay's test UPI/card details, (3) check the admin tab shows
it, press Remove, confirm the pass stops, (4) set `SD_REQUIRE_PAYMENT=1`, (5) only then swap to live keys.

## Looking after customers from your computer

* Admin page → **Paid customers**: who is signed in now (with e-mail, fetched from Razorpay at that moment and kept in
  memory for ten minutes only), the latest payments, delivered / removed flags, and Remove / Restore buttons.
* Or from a terminal: `python sd_admin.py status`, `python sd_admin.py remove order_XXXX`, `python sd_admin.py restore order_XXXX`.
  The admin token is read from `ADMIN_TOKEN` or asked for without echo; it is never passed on the command line.
* **Remove** stops that customer's pass within about 20 seconds and is remembered on the Razorpay order, so it holds after
  a restart. **It does not refund.** A refunded payment still looks "paid" to this system: press Remove after you refund.

## Security review

| Risk | What is done | Remaining |
|---|---|---|
| Forged or edited pass | HMAC-SHA256 signature, constant-time compare, strict parsing, 400-byte limit, expiry, order id pattern-checked. Tests try altered payloads, signatures, versions, other secrets, junk | Anyone holding a valid pass can use it: it is a bearer ticket (one report, then chat). Sharing one pass shares one report |
| Fake "I paid" | The signature alone is not trusted: the server also fetches the order from Razorpay and requires `paid`, full amount, INR | Razorpay's signature formula and API are used as documented, **not yet exercised against Razorpay** |
| Another product's payment used here | Only orders carrying our `sd_product` note are accepted | none known |
| Changing the price | Price comes from `SD_REPORT_PRICE_INR` on the server; the order is created server-side | none |
| Using one payment twice | "used" mark on the Razorpay order, in-memory memory of it, one report at a time per order | One server assumed. If Razorpay cannot be written to after a report, this server still remembers, but a restart within the pass lifetime forgets it (ERROR logged, shown on the admin tab) |
| Razorpay down | New passes, report starts and admin changes are refused with a clear message; nothing is used | Customers wait; chat and chart pages are unaffected |
| Refund / chargeback | Not detected automatically | **Press Remove after refunding** |
| Stolen pass (XSS) | Strict CSP: scripts only from this site or hash-listed inline; the pass holds no personal data | A stolen pass = one report |
| Abuse of the endpoints | Order creation and claim rate-limited (10 per 10 min per connection); callback body capped at 8 KB and the signature is checked before any call to Razorpay; ids validated before use in a URL; fixed API host | Unpaid orders still show in Razorpay's dashboard |
| Redirect / injection | The callback always redirects to `/report.html`; the pass travels in the URL fragment, which is never sent to any server or logged; every field is validated | none known |
| Secrets | Read only in `config.py`; sent only as HTTPS Basic auth to Razorpay; never in logs, responses or error text (tests check this); key *id* is public by design | Rotate keys in Razorpay if ever exposed |
| Admin | Same token gate as the rest of the admin API (rate-limited, fails closed if weak). E-mail shown only there; phone masked to last 4. CLI never takes the token as an argument | The admin token is still one shared secret |
| Personal data | We keep none. Razorpay holds e-mail and phone | **Your privacy page should say Razorpay processes payments and holds the e-mail and phone the customer enters.** Not checked in this work |
| Prompts | The reading's prompt is built on the server from validated fields; the browser cannot supply or change it (deliberate: that would let a visitor spend your model budget or inject instructions) | none |

## What is *not* gated

Only the full report (`/api/report`). The live demo's chat, horoscope, Guna Milan and chart pages stay free on the demo
allowance, as before. A customer with a pass also gets chat and a few horoscopes for the pass's lifetime. If you want
those paid too, say so; it is a small change.

## If a customer pays and loses the report

The pass is only in their browser. If they clear it before using it they will write to you; you can see the payment in
the admin tab / Razorpay. The simplest fix is a refund (then Remove) or a Razorpay payment-link for a fresh order. There
is no "re-issue pass" button because that would need the very customer list this design avoids. Say if you want one.

## Not done / needs a decision

* A real test against Razorpay (test mode), including the hosted-checkout form field names and whether Razorpay merges
  or replaces notes on update (the code works either way).
* Webhooks (`payment.captured`): not used. If a customer is charged but never returns to the site, the order is still
  paid at Razorpay and you see it in the admin tab.
* GST / invoicing: not handled here.
