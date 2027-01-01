"""Monthly KIPRIS sync for the patent tab of the STEAM2 Lab homepage (runs in GitHub Actions).

Searches KIPRIS Plus (the patent office's open API) for patents and utility models whose
inventor is NAME and whose applicant is one of APPLICANTS, then writes patents.json:
application and registration numbers and dates, title, applicant, status and inventors.

The API key is read from the KIPRIS_KEY environment variable (a GitHub Actions secret).
Application numbers listed in patents_exclude.txt (one per line) are left out: use it for
a namesake's patents. If the request fails or returns far fewer records than last time,
the script exits with an error and leaves patents.json untouched.
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

NAME = "박남수"
APPLICANTS = ["한국생산기술연구원", "울산대학교"]
OUT = "patents.json"
EXCLUDE = "patents_exclude.txt"
BASE = "http://plus.kipris.or.kr/kipo-api/kipi/patUtiModInfoSearchSevice/"
ROWS = 100
KST = timezone(timedelta(hours=9))

key = urllib.parse.unquote(os.environ.get("KIPRIS_KEY", "").strip())
if not key:
    sys.exit("KIPRIS_KEY is not set (add it under Settings > Secrets and variables > Actions).")


def local(tag):
    return tag.rsplit("}", 1)[-1]


def call(operation, **params):
    query = urllib.parse.urlencode({**params, "ServiceKey": key})
    req = urllib.request.Request(BASE + operation + "?" + query, headers={"User-Agent": "steam2lab-homepage"})
    with urllib.request.urlopen(req, timeout=90) as r:
        root = ET.fromstring(r.read())
    texts = {local(e.tag): (e.text or "").strip() for e in root.iter() if len(e) == 0}
    code = texts.get("resultCode", "")
    ok = texts.get("successYN", "").upper() == "Y" or code in ("", "00")
    if not ok:
        sys.exit(f"KIPRIS error in {operation}: {code} {texts.get('resultMsg', '')}".replace(key, "***"))
    return root


def day(s):
    d = re.sub(r"\D", "", s or "")
    return f"{d[:4]}.{d[4:6]}.{d[6:8]}" if len(d) >= 8 else ""


def number(s):
    return re.sub(r"\D", "", s or "")


def search(applicant):
    found, page = [], 1
    while True:
        root = call("getAdvancedSearch", applicant=applicant, inventors=NAME, patent="true", utility="true",
                    numOfRows=ROWS, pageNo=page)
        items = [e for e in root.iter() if local(e.tag) == "item"]
        for it in items:
            f = {local(c.tag): (c.text or "").strip() for c in it}
            if number(f.get("applicationNumber")):
                found.append(f)
        total = next((int(e.text) for e in root.iter() if local(e.tag) == "totalCount" and (e.text or "").strip().isdigit()), 0)
        if not items or page * ROWS >= total or page >= 20:
            return found
        page += 1
        time.sleep(0.4)


def inventors(app_no):
    """Inventor names in the order of the application (the first one is the principal inventor)."""
    try:
        root = call("getBibliographyDetailInfoSearch", applicationNumber=app_no)
    except SystemExit:
        raise
    except Exception as err:  # a failed detail request must not stop the whole update
        print(f"  inventors not read for {app_no}: {err}")
        return []
    names = []
    for e in root.iter():
        if local(e.tag) == "inventorInfo":
            n = next(((c.text or "").strip() for c in e if local(c.tag) == "name"), "")
            if n and n not in names:
                names.append(n)
    return names


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


skip = set()
try:
    with open(EXCLUDE, encoding="utf-8") as f:
        skip = {number(line.split("#")[0]) for line in f} - {""}
except OSError:
    pass

rows = {}
for applicant in APPLICANTS:
    hits = search(applicant)
    print(f"{applicant} + {NAME}: {len(hits)} records")
    for f in hits:
        rows.setdefault(number(f["applicationNumber"]), f)

old = load(OUT, {})
known = {p.get("appNo"): p for p in old.get("items", []) if isinstance(p, dict)}
items = []
for app_no, f in rows.items():
    if app_no in skip:
        continue
    prev = known.get(app_no, {})
    names = prev.get("inventors") or inventors(app_no)
    if names and NAME not in names:      # the search matched something else than the inventor field
        print(f"  left out (inventor list has no {NAME}): {app_no}")
        continue
    items.append({
        "title": f.get("inventionTitle", ""),
        "applicant": f.get("applicantName", ""),
        "appNo": app_no,
        "appDate": day(f.get("applicationDate")),
        "openNo": number(f.get("openNumber")),
        "openDate": day(f.get("openDate")),
        "regNo": number(f.get("registerNumber")),
        "regDate": day(f.get("registerDate")),
        "status": f.get("registerStatus", ""),
        "inventors": names,
        "lead": bool(names) and names[0] == NAME,
    })
    if not prev.get("inventors"):
        time.sleep(0.3)

if not items:
    sys.exit("No patents were returned; patents.json was left as it is.")
if len(items) < 0.6 * len(known):
    sys.exit(f"Only {len(items)} records against {len(known)} last time; patents.json was left as it is.")

items.sort(key=lambda p: (p["appDate"], p["appNo"]), reverse=True)
doc = {
    "_readme": "Written by update_patents.py from KIPRIS Plus. Do not edit by hand; list a namesake's application number in patents_exclude.txt instead.",
    "updated": datetime.now(KST).strftime("%Y-%m-%d"),
    "source": "KIPRIS Plus",
    "query": {"inventor": NAME, "applicants": APPLICANTS},
    "counts": {"applications": len(items), "registered": sum(1 for p in items if p["regNo"]),
               "lead_applications": sum(1 for p in items if p["lead"]),
               "lead_registered": sum(1 for p in items if p["lead"] and p["regNo"])},
    "items": items,
}
with open(OUT, "w", encoding="utf-8") as f:
    json.dump(doc, f, ensure_ascii=False, indent=1)
    f.write("\n")
added = sorted(set(p["appNo"] for p in items) - set(known))
print(f"patents.json: {len(items)} applications, {doc['counts']['registered']} registered; new this run: {len(added)}")
