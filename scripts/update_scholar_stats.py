"""Fetch citations / h-index and per-paper citation counts from a Google Scholar profile via SerpApi and write stats.json.

The API key is read from the SERPAPI_KEY environment variable (a GitHub Actions secret).
If anything looks wrong, the script exits with an error and leaves stats.json untouched.
"""
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

AUTHOR_ID = "9wyjxv8AAAAJ"
OUT = "stats.json"

key = os.environ.get("SERPAPI_KEY", "").strip()
if not key:
    sys.exit("SERPAPI_KEY is not set (add it under Settings > Secrets and variables > Actions).")

def fetch(start=0):
    params = urllib.parse.urlencode({"engine": "google_scholar_author", "author_id": AUTHOR_ID, "hl": "en",
                                     "num": 100, "start": start, "api_key": key})
    with urllib.request.urlopen(f"https://serpapi.com/search.json?{params}", timeout=90) as r:
        d = json.load(r)
    if "error" in d:
        sys.exit(f"SerpApi error: {d['error']}")
    return d


data = fetch(0)

# per-paper citation counts (Scholar lists up to 100 per page; fetch at most 3 pages)
articles = []
page, start = data, 0
while True:
    items = page.get("articles", []) or []
    for a in items:
        cb = a.get("cited_by") or {}
        articles.append({
            "title": a.get("title", ""),
            "year": a.get("year", ""),
            "cited_by": int(cb.get("value") or 0),
            "link": cb.get("link") or a.get("link") or "",
        })
    if len(items) < 100 or start >= 200:
        break
    start += 100
    page = fetch(start)

stats = {}
for row in data.get("cited_by", {}).get("table", []):
    for name, vals in row.items():
        if isinstance(vals, dict) and "all" in vals:
            stats[name] = int(vals["all"])

citations, h_index = stats.get("citations"), stats.get("h_index")
if not citations or not h_index:
    sys.exit(f"Could not find citations / h-index in the response: {stats}")

kst = timezone(timedelta(hours=9))
out = {
    "citations": citations,
    "h_index": h_index,
    "i10_index": stats.get("i10_index"),
    "updated": datetime.now(kst).strftime("%Y-%m-%d"),
    "source": f"Google Scholar (user={AUTHOR_ID}) via SerpApi",
    "articles": articles,
}
with open(OUT, "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=2)
    f.write("\n")
print(json.dumps({k: v for k, v in out.items() if k != 'articles'}, ensure_ascii=False), f'articles={len(articles)}')
