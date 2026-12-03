"""Fetch citations / h-index from a Google Scholar profile via SerpApi and write stats.json.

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

params = urllib.parse.urlencode({"engine": "google_scholar_author", "author_id": AUTHOR_ID, "hl": "en", "api_key": key})
with urllib.request.urlopen(f"https://serpapi.com/search.json?{params}", timeout=60) as r:
    data = json.load(r)

if "error" in data:
    sys.exit(f"SerpApi error: {data['error']}")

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
}
with open(OUT, "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=2)
    f.write("\n")
print(json.dumps(out, ensure_ascii=False))
