"""Render docs/B2B_API.md into web/developers.html (the public /developers page).

    python scripts/build_developers_page.py

Needs the `markdown` package on the machine that runs it (not on the server: the HTML is committed).
tests/test_b2b_api.py checks the committed page matches the guide's headings.
"""
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
body = markdown.markdown((ROOT / "docs" / "B2B_API.md").read_text(encoding="utf-8"),
                         extensions=["tables", "fenced_code"])
page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Business API — Sanatan Drishti</title>
<meta name="description" content="Sanatan Drishti Business API: authentication, endpoints, errors, limits and examples.">
<style>
body{{margin:0;background:#fbf7ef;color:#2a1a14;font:16px/1.6 system-ui,-apple-system,"Segoe UI",sans-serif}}
main{{max-width:900px;margin:0 auto;padding:28px 18px 60px}}
h1{{font-family:Georgia,serif;color:#4a0f1f;font-size:2rem;margin-top:0}} h2{{font-family:Georgia,serif;color:#4a0f1f;margin-top:2.2em;border-bottom:1px solid #e8dcc6;padding-bottom:6px}}
h3{{color:#4a0f1f}} a{{color:#7a1d33}}
code{{background:#f1e7d6;padding:1px 5px;border-radius:4px;font-size:.88em}}
pre{{background:#1f1412;color:#f4e8d2;padding:14px;border-radius:10px;overflow:auto}} pre code{{background:none;padding:0;color:inherit}}
table{{border-collapse:collapse;width:100%;font-size:.92rem;display:block;overflow-x:auto}} th,td{{border:1px solid #e8dcc6;padding:7px 9px;text-align:left;vertical-align:top}} th{{background:#f4ead8}}
.top{{background:#4a0f1f;color:#f4e8d2;padding:12px 18px}} .top a{{color:#e8d5a5;text-decoration:none;font-weight:600}}
</style></head>
<body><div class="top"><a href="/">&larr; Sanatan Drishti</a> &middot; Business API</div>
<main>
{body}
</main></body></html>
"""
(ROOT / "web" / "developers.html").write_text(page, encoding="utf-8")
print("wrote web/developers.html", len(page), "bytes")
