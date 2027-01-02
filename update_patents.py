"""Daily KIPRIS sync for the patent tab of the STEAM2 Lab homepage (runs in GitHub Actions).

Searches KIPRIS Plus (the patent office's open API) for patents and utility models whose
inventor is NAME and whose applicant is one of APPLICANTS, then writes patents.json:
application and registration numbers and dates, title (Korean and, when KIPRIS has it, English),
applicant, status and inventors.

The API key is read from the KIPRIS_KEY environment variable (a GitHub Actions secret).
Application numbers listed in patents_exclude.txt (one per line) are left out: use it for
a namesake's patents. If the request fails or returns far fewer records than last time,
the script exits with an error and leaves patents.json untouched.
"""
import http.client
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


def call(operation, tries=5, **params):
    """One API request. The server sometimes drops a connection or answers with a broken page,
    so a failed request is repeated after a pause; the key never appears in what is printed."""
    query = urllib.parse.urlencode({**params, "ServiceKey": key})
    req = urllib.request.Request(BASE + operation + "?" + query, headers={"User-Agent": "steam2lab-homepage"})
    for attempt in range(1, tries + 1):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                root = ET.fromstring(r.read())
            break
        except (OSError, ET.ParseError, http.client.HTTPException) as err:   # reset, timeout, HTTP 5xx, cut-off reply
            if attempt == tries:
                raise RuntimeError(f"{operation} failed {tries} times ({type(err).__name__})") from None
            wait = 5 * attempt * attempt
            print(f"  {operation}: {type(err).__name__}, trying again in {wait} s ({attempt}/{tries - 1})")
            time.sleep(wait)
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
    """All records for one applicant. The server may return fewer rows per page than asked for,
    so pages are read until one brings nothing new (or the reported total is reached)."""
    found, seen, page = [], set(), 1
    while page <= 60:
        root = call("getAdvancedSearch", applicant=applicant, inventors=NAME, patent="true", utility="true",
                    numOfRows=ROWS, pageNo=page)
        fresh = 0
        for it in (e for e in root.iter() if local(e.tag) == "item"):
            f = {local(c.tag): (c.text or "").strip() for c in it}
            n = number(f.get("applicationNumber"))
            if n and n not in seen:
                seen.add(n)
                found.append(f)
                fresh += 1
        total = next((int(e.text) for e in root.iter() if local(e.tag) == "totalCount" and (e.text or "").strip().isdigit()), 0)
        if not fresh or (total and len(found) >= total):
            break
        page += 1
        time.sleep(0.4)
    return found


def detail(app_no):
    """Inventor names in the order of the application (the first one is the principal inventor)
    and the English title, when KIPRIS has one. Returns None when the request fails."""
    try:
        root = call("getBibliographyDetailInfoSearch", tries=3, applicationNumber=app_no)
    except SystemExit:
        raise
    except Exception as err:  # a failed detail request must not stop the whole update
        print(f"  details not read for {app_no}: {err}")
        return None
    names, title_en = [], ""
    for e in root.iter():
        tag = local(e.tag)
        if tag == "inventorInfo":
            n = next(((c.text or "").strip() for c in e if local(c.tag) == "name"), "")
            if n and n not in names:
                names.append(n)
        elif tag.lower() == "inventiontitleeng" and not title_en:
            title_en = " ".join((e.text or "").split())
    return names, title_en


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
    try:
        hits = search(applicant)
    except RuntimeError as err:
        sys.exit(f"KIPRIS could not be reached: {err}. patents.json was left as it is; the next run will try again.")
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
    names, title_en, asked = prev.get("inventors") or [], prev.get("titleEn"), False
    retry = title_en == "" and datetime.now(KST).day == 1   # look again for an English title once a month
    if not names or title_en is None or retry:      # otherwise details are read once per patent and kept
        got, asked = detail(app_no), True
        if got:
            names, title_en = names or got[0], got[1]
    if names and NAME not in names:      # the search matched something else than the inventor field
        print(f"  left out (inventor list has no {NAME}): {app_no}")
        continue
    items.append({
        "title": f.get("inventionTitle", ""),
        **({} if title_en is None else {"titleEn": title_en}),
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
    if asked:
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
