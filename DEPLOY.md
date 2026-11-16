# Putting Sanatan Drishti on a public address

Right now the site runs on your PC and nowhere else. `http://localhost:8000`
means *this computer*, so it works for you and for nobody else on
earth — not your phone on the same wifi, not a customer in Delhi.

This document turns that into a real `https://` address that anyone can
open. There are two ways, and you can do both.

| | **Route A — the tunnel** | **Route B — a host** |
|---|---|---|
| Time | 2 minutes | ~45 minutes |
| Accounts needed | none | GitHub + Render |
| Cost | ₹0 | ₹0 |
| Address | random, changes each start | fixed |
| Up when your PC is off | no | yes |
| Good for | showing people, testing on a phone, sending a link today | a site that stays up |

**Start with Route 0 — your own laptop.** Before anything is public,
see the whole thing working locally.

Double-click **`_RUN_LOCAL.bat`**. It installs what is missing, starts
the server, and opens your browser at:

```
http://localhost:8000/demo
```

That is the complete agent experience — chat on the left, the
calculated chart, both kundli diagrams, the dasha timeline and the full
reading on the right. The control panel is at
`http://localhost:8000/admin`.

Nothing is published. `localhost` means *this computer* and nobody else
on earth can reach it. Stop it with CTRL+C in the black window.

Then **Route A** when you want to show someone: two minutes and a
double-click. Route B is worth doing afterwards, and Part 5 applies to
both.

---

## Route A — a public address in two minutes

Double-click **`_GO_PUBLIC.bat`**.

That is the whole procedure. It prints something like:

```
=====================================================
  YOUR SITE IS LIVE ON THE INTERNET
=====================================================

  https://plates-refer-mounted-arch.trycloudflare.com
```

Open that on your phone **with wifi turned off**, so you can see for
yourself that it is genuinely public and not just your own PC
answering.

**How it works.** A second small container starts next to the site and
makes an outgoing connection to Cloudflare, which gives it a public
address and forwards visitors down that connection. Nothing is opened
on your router, no port is forwarded, and your home IP address is not
published. When you stop it, the address is gone.

**What the script does before it exposes anything.** Your admin token
is a short phrase — fine on your own machine, something someone could
guess once strangers can reach the panel that issues API keys and
approves payments. So the script checks it first, and if it is under 24
characters it generates a strong one, saves it into `.env`, backs the
old file up to `.env.bak.gopublic`, and prints the new token on screen.
**Write that token down** — it is your admin password from then on.

**The honest limits.**

- The address changes every time you start it. It is not something to
  put on a business card.
- The site is up only while this PC is on, awake, and running Docker.
- Cloudflare offers these free tunnels for testing, and they can be
  slow or drop occasionally. That is the trade for needing no account.

**To take it down:** double-click **`_STOP_PUBLIC.bat`**. The address
dies immediately; the site keeps running at `http://localhost:8000` as
before.

---

## Route B — a host, so it stays up when your PC does not

About 45 minutes, most of it waiting for a build, and still free.

Read Part 0 before you start. It is short and it is the part people
skip.

---

## Part 0 — What "free" actually buys, and what it does not

We are deploying to **Render's free instance type**. Three things about
it are true and none of them are hidden in the small print:

**1. The site goes to sleep.** After 15 minutes with no visitors,
Render shuts the container down. The next visitor wakes it, and that
first request takes about a minute — a blank-looking page while it
starts. Every visit after that is instant until it goes quiet again.
For showing the site to people, for testing, for a link in a message,
this is fine. For a customer paying ₹500 it is not a good first
impression.

**2. The database is wiped every time it sleeps or redeploys.** The
free instance has no disk. Everything in `sanatan_drishti.db` — the
model providers and API keys you added in the control panel, your
edited system prompt, issued business keys, usage counts, and every
enquiry sent through the contact form — is gone on every restart.

For showing the agent to people this is survivable: set
`GEMINI_API_KEY` as an environment variable rather than in the panel,
and the agent comes back up on its own every time. But an enquiry a
business sends you at 9pm may not be there in the morning. Part 5 item
1 is what fixes that, and it is worth doing before you send the link to
anyone whose reply you care about.

**3. 750 instance-hours a month**, which is enough for one service
running full time. You will not hit it.

What works perfectly well on the free tier: every marketing page, the
birth chart, the kundli diagrams, the written report, the API docs —
everything a visitor sees. It is a genuine public site. It is just not
a shop yet.

---

## Part 1 — Before you upload anything

### 1.1 Rotate the Gemini key

Your current key was printed in plain text during our session, which
means it should be treated as public. It is also about to be typed into
a hosting dashboard.

1. Go to https://aistudio.google.com/apikey
2. Delete the existing key.
3. Create a new one. Keep the tab open — you will paste it in Part 3.

### 1.2 Use the long admin token

Your admin token is currently a short phrase. On your own PC that is
fine. On a public address it is a phrase a person could guess, and the
admin panel is what issues API keys and approves payments.

The app now refuses to open the admin panel on a public deployment if
the token is shorter than 24 characters. That is deliberate: it fails
closed rather than quietly leaving the door ajar.

Generate one:

```
python -c "import secrets; print(secrets.token_urlsafe(30))"
```

Keep it in your password manager. You will paste it in Part 3.

### 1.3 What is about to become public — already sorted

A GitHub repository is readable by everyone, and "drag in everything
except…" is exactly how a `.env` ends up published. So rather than ask
you to filter by hand, there is now a folder containing **only** the
files that should be uploaded:

```
Desktop\my python\demo,py\_deploy_to_github\
```

48 files. It was built by copying in the things the app needs, not by
copying everything and deleting — so a file can only be in there on
purpose. It was then scanned for API-key patterns, Razorpay keys, live
tokens and private keys. The only matches were documentation
placeholders like `rzp_live_xxxxxxxxxxxx`.

The payment system has since been removed from the project entirely —
there is no UPI address, no Razorpay key and no checkout page left to
leak. `_FIX_AND_START.bat` also no longer prints your admin token on
screen.

One new thing does need care: **API keys you add in the control panel
are stored in the database, encrypted.** The encryption passphrase is
`SD_SECRET_KEY` (or, if you do not set one, `ADMIN_TOKEN`). Neither
belongs in the repository — both are typed into Render in Part 3.

**Upload that folder. Not the project folder.**

---

## Part 2 — Get the code onto GitHub

Render deploys from a Git repository. You need a free GitHub account.

1. Sign up at https://github.com if you have not already.
2. Click **+** (top right) → **New repository**.
3. Name it `sanatan-drishti`. Leave it **Public** (Render's free tier
   can read private repos too, but public is simpler and there is
   nothing secret in it).
4. Do **not** tick "Add a README".
5. Click **Create repository**.

On the empty repository page, click **uploading an existing file**.

Open `_deploy_to_github`, select everything inside it — `Ctrl+A` —
and drag it onto the page. Include the `web` folder; GitHub keeps the
folder structure.

Wait for all 48 files to finish uploading. Type a message like
`first version` and click **Commit changes**.

> **Later changes.** When I change the code I will refresh
> `_deploy_to_github`, and you repeat this upload — or install GitHub
> Desktop (https://desktop.github.com), point it at that folder once,
> and afterwards get a Commit and Push button instead. Render redeploys
> on its own whenever the repository changes.

> **Later changes.** Every time I change the code you will repeat this
> upload, or install GitHub Desktop (https://desktop.github.com) and
> get a Commit and Push button instead. Render redeploys on its own
> whenever the repository changes.

---

## Part 3 — Create the Render service

1. Sign up at https://render.com — choose **Sign in with GitHub** so it
   can see your repository.
2. **New** → **Web Service**.
3. Pick your `sanatan-drishti` repository → **Connect**.
4. Render reads `render.yaml` and fills most of this in. Check:

   | Field | Value |
   |---|---|
   | Language / Runtime | **Docker** |
   | Region | **Singapore** (closest to India) |
   | Instance type | **Free** |
   | Health check path | `/api/health` |

5. Open **Environment Variables** and add these three:

   | Key | Value |
   |---|---|
   | `GEMINI_API_KEY` | the new key from 1.1 |
   | `ADMIN_TOKEN` | the long token from 1.2 |
   | `SD_SECRET_KEY` | a second long random value — generate it the same way |

   `SD_SECRET_KEY` encrypts any API key you later add in the control
   panel. Setting it now means you can change `ADMIN_TOKEN` later
   without losing those stored credentials. Skip it and the admin token
   does that job instead, and changing the admin token will make them
   unreadable.

   `GEMINI_API_KEY` is optional if you would rather add a provider in
   the control panel after the first deploy — but the agent is offline
   until you do. The chart, the kundli and the dasha still work, since
   none of them involve a model.

   Leave `PUBLIC_BASE_URL` out for now. You do not know the address
   yet — that is Part 4.

6. **Create Web Service**.

The first build takes 5–10 minutes, because `astropy` and
`timezonefinder` are large. Watch the log. You want to end on:

```
astronomy engine loaded
Uvicorn running on http://0.0.0.0:10000
```

When it finishes, Render shows your address at the top of the page —
something like `https://sanatan-drishti.onrender.com`.

**That is your public URL.** Open it on your phone, on mobile data
rather than wifi, to prove to yourself it is really on the internet.

### If the build fails

- **"No module named astropy"** — the build ran out of memory. Retry;
  it usually succeeds on the second attempt.
- **"unable to open database file"** — tell me, this should now be
  impossible; the app creates the folder itself.
- **Service starts then immediately stops** — almost always a missing
  environment variable. The log says which.

---

## Part 4 — Tell the site its own address

The site now works, but every canonical URL, Open Graph tag and sitemap
entry still points at a placeholder. Google treats a wrong canonical
tag worse than a missing one, so this step is not cosmetic.

1. In Render → **Environment** → add:

   | Key | Value |
   |---|---|
   | `PUBLIC_BASE_URL` | `https://sanatan-drishti.onrender.com` (your real one, no trailing slash) |

2. On your PC, put the same line in `.env`, then run:

   ```
   python build_site.py
   ```

   This rewrites the eight pages in `web\` with the correct URLs.

3. Upload the changed `web` folder to GitHub the same way as Part 2.
   Render redeploys by itself.

4. Check three things on the live site:

   - `https://your-url/api/health` → `"public_base_url"` is your address
   - `https://your-url/sitemap.xml` → lists your address, not localhost
   - `https://your-url/robots.txt` → `Disallow: /admin`

Only now submit anything to Google Search Console. `SEO.md` Part 2 has
those steps.

---

## Part 5 — Before this is more than a demo

In order. Do not skip the first one.

1. **Give it a real database.** The free instance wipes everything on
   restart. That now costs you more than it used to: the API keys you
   add in the control panel, the model provider you activated, your
   edited system prompt and every enquiry from the contact form all
   live in that database. On the free tier you will be re-entering them
   after each restart. Two ways out: Render's **Starter** instance with
   a persistent disk (about $7/month), or a free hosted Postgres such
   as Neon — which needs a change to `store.py` that I can make.

2. **Stop it sleeping.** A business you have sent the link to should
   not meet a sixty-second blank page. The same Starter instance solves
   it.

3. **Set `SD_SECRET_KEY` if you have not.** Without it, rotating the
   admin token silently orphans every stored credential. The panel
   warns you about this on the Integrations tab.

4. **Get a real domain.** `sanatandrishti.com` costs around ₹900/year
   and is what a company expects to see before taking you seriously.
   Render attaches a custom domain and its HTTPS certificate for free.

5. **Then think about billing.** There is deliberately no payment code
   in the project now. When you want it, it goes back in as its own
   module against the plan tiers in `plans.py`, which are still there.

## The short version

| | |
|---|---|
| Right now | `localhost:8000/demo` — your PC only |
| After `_RUN_LOCAL.bat` | the full demo on your own laptop, nothing published |
| After `_GO_PUBLIC.bat` | a public `https://…trycloudflare.com`, in two minutes |
| After Route B Part 3 | `https://sanatan-drishti.onrender.com`, stays up without your PC |
| After Route B Part 4 | same URL, correct SEO, ready for Search Console |
| Keeps its settings? | not until Part 5 item 1 |
| Cost so far | ₹0 |

---

## Part 6 — Operating it (added in Stage 2)

* **Persistence.** The free Render instance has no disk: everything in the database is lost on every
  restart and deploy. Before issuing API keys to a customer use `render.persistent.example.yaml`
  (paid instance + disk mounted at `/data`) or an external database.
* **Backup / check / prune** (run in the Render shell, or locally):
  `python store.py check`, `python store.py backup /data/backups/<name>.db`,
  `python store.py prune 400` (dry run; add `--yes` to delete old usage rows only).
* **CI.** `.github/workflows/ci.yml` runs the full test suite, rebuilds the generated pages and fails
  if they are stale, scans for committed credentials, and builds the Docker image. It never deploys.
* **Pinning dependencies.** Open a green CI run, download the `resolved-requirements` artifact,
  commit it as `requirements.lock`, and change the Dockerfile's `pip install -r requirements.txt` to
  use it. Until then builds take whatever versions are newest.
* **Page addresses.** Pages carry `__BASE_URL__`; the server fills in `PUBLIC_BASE_URL` (or the
  request's own host) when it serves them, so changing the domain needs no rebuild.
* Full status and open items: `docs/BUG_REGISTER_STAGE2.md`, `docs/PRODUCTION_READINESS.md`.
