"""Weekly Google Scholar sync for the STEAM2 Lab homepage (runs in GitHub Actions).

- citations / h-index / i10-index and per-paper citation counts (via SerpApi)
- SCI(E) / SCOPUS / KCI paper counts, using journals.json (journal -> index table)
- papers on Scholar that are not yet in publications.json ("new papers", shown with a NEW badge)
- journals not found in journals.json are written to unclassified.txt (the workflow opens an issue)

The API key is read from the SERPAPI_KEY environment variable (a GitHub Actions secret).
If the Scholar request fails, the script exits with an error and leaves stats.json untouched.
"""
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

AUTHOR_ID = "9wyjxv8AAAAJ"
OUT = "stats.json"
KST = timezone(timedelta(hours=9))
TODAY = datetime.now(KST).strftime("%Y-%m-%d")

key = os.environ.get("SERPAPI_KEY", "").strip()
if not key:
    sys.exit("SERPAPI_KEY is not set (add it under Settings > Secrets and variables > Actions).")


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def norm(s):
    s = str(s).lower().replace("&", " and ")
    return re.sub(r"[^0-9a-z가-힣]+", " ", s).strip()


def same_title(a, b):
    if a == b or (len(a) > 40 and a[:40] == b[:40]):
        return True
    wa, wb = set(a.split()), set(b.split())
    return bool(wa and wb) and len(wa & wb) / len(wa | wb) >= 0.75


def fetch(start=0):
    params = urllib.parse.urlencode({"engine": "google_scholar_author", "author_id": AUTHOR_ID, "hl": "en",
                                     "num": 100, "start": start, "api_key": key})
    with urllib.request.urlopen(f"https://serpapi.com/search.json?{params}", timeout=90) as r:
        d = json.load(r)
    if "error" in d:
        sys.exit(f"SerpApi error: {d['error']}")
    return d


# ---------- Scholar ----------
data = fetch(0)
stats = {}
for row in data.get("cited_by", {}).get("table", []):
    for name, vals in row.items():
        if isinstance(vals, dict) and "all" in vals:
            stats[name] = int(vals["all"])
citations, h_index = stats.get("citations"), stats.get("h_index")
if not citations or not h_index:
    sys.exit(f"Could not find citations / h-index in the response: {stats}")

articles, page, start = [], data, 0
while True:
    items = page.get("articles", []) or []
    for a in items:
        cb = a.get("cited_by") or {}
        articles.append({
            "title": a.get("title", ""),
            "authors": a.get("authors", ""),
            "publication": a.get("publication", ""),
            "year": a.get("year", ""),
            "cited_by": int(cb.get("value") or 0),
            "link": cb.get("link") or a.get("link") or "",
        })
    if len(items) < 100 or start >= 200:
        break
    start += 100
    page = fetch(start)

# ---------- classification ----------
jtab = load("journals.json", {"journals": [], "ignore_keywords": []})
journals = []
for j in jtab.get("journals", []):
    names = sorted({norm(n) for n in [j["name"], *j.get("aliases", [])] if n}, key=len, reverse=True)
    journals.append((names, j))
ignore = [norm(k) for k in jtab.get("ignore_keywords", [])]


def classify(venue):
    """Return the journal entry, 'ignore', or None (unknown)."""
    v = norm(re.split(r"\s\d|,|\(", str(venue), maxsplit=1)[0]) or norm(venue)
    full = norm(venue)
    best = None
    for names, j in journals:
        for n in names:
            if v == n or full.startswith(n + " ") or full == n:
                if best is None or len(n) > best[0]:
                    best = (len(n), j)
    if best:
        return best[1]
    if any(k and k in full for k in ignore):
        return "ignore"
    return None


curated = load("publications.json", {"international": [], "domestic": []})
cur = [(norm(p["title"]), p) for p in curated.get("international", []) + curated.get("domestic", [])]
prev = load(OUT, {})
first_seen = {norm(p["title"]): p.get("first_seen") for p in prev.get("new_papers", []) if p.get("title")}

counts = {"SCIE": 0, "SCOPUS": 0, "KCI": 0}


def add_count(j):
    idx = j.get("index", [])
    if "SCIE" in idx:
        counts["SCIE"] += 1
    elif "SCOPUS" in idx:
        counts["SCOPUS"] += 1
    if "KCI" in idx:
        counts["KCI"] += 1


for _, p in cur:
    j = classify(p.get("venue", ""))
    if isinstance(j, dict):
        add_count(j)

new_papers, unclassified, seen = [], set(), set()
for a in articles:
    n = norm(a["title"])
    if not n or n in seen or any(same_title(n, c) for c, _ in cur):
        continue
    seen.add(n)
    j = classify(a["publication"])
    if j == "ignore":
        continue
    if j is None:
        if a["publication"]:
            unclassified.add(re.split(r"\s\d|,", a["publication"], maxsplit=1)[0].strip() or a["publication"])
        continue
    add_count(j)
    if j.get("group") in ("intl", "dom"):
        new_papers.append({**a, "journal": j["name"], "group": j["group"], "index": j.get("index", []),
                           "first_seen": first_seen.get(n) or TODAY})

out = {
    "citations": citations,
    "h_index": h_index,
    "i10_index": stats.get("i10_index"),
    "counts": counts,
    "updated": TODAY,
    "source": f"Google Scholar (user={AUTHOR_ID}) via SerpApi",
    "articles": [{k: a[k] for k in ("title", "year", "cited_by", "link")} for a in articles],
    "new_papers": new_papers,
    "unclassified": sorted(unclassified),
}
with open(OUT, "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=2)
    f.write("\n")
with open("unclassified.txt", "w", encoding="utf-8") as f:
    f.write("".join(f"- {u}\n" for u in sorted(unclassified)))
print(json.dumps({k: out[k] for k in ("citations", "h_index", "counts", "updated")}, ensure_ascii=False),
      f"articles={len(articles)} new={len(new_papers)} unclassified={len(unclassified)}")
