"""
fetch_postings.py  --  Take one "snapshot" of open U.S. job postings.

WHAT THIS DOES (the big picture)
    1. Reads the employer sample from config/employers.csv.
       Each row says which applicant-tracking system (ATS) the employer uses
       (Greenhouse, Lever or Ashby) and its "slug", the short name in its
       public job-board address, e.g. boards.greenhouse.io/<slug>.
    2. Asks each employer's PUBLIC job-board API for every open posting.
       These are the same feeds that power the employers' own careers pages.
       No login or API key is needed.
    3. Puts the three vendors' different formats into ONE common layout
       (one row per posting, same column names for everyone).
    4. Keeps U.S. postings only, tags skills from the description text
       (after dropping benefits, pay and equal-opportunity boilerplate),
       then THROWS AWAY the description text (see "Why no descriptions").
    5. Saves the result as data/snapshots/YYYY-MM-DD.csv, plus a fetch log
       saying whether each employer's board was reached successfully.

    Run it on a schedule (weekly is plenty). Monthly figures are then built
    from all the snapshots by src/build_monthly.py.

WHY NO DESCRIPTIONS ARE SAVED
    Job descriptions are the employers' own writing. Publishing them in a
    public GitHub repository is legally murky and unnecessary. Keeping only
    the facts (title, location, dates, pay range when posted) and our own
    derived skill tags keeps the public dataset clean and small.

HOW TO RUN
    From the repository root:
        python src/fetch_postings.py                  # live pull, today's date
        python src/fetch_postings.py --fixtures tests/fixtures \
            --employers tests/fixtures/employers_test.csv --date 2026-11-01
    The second form reads saved sample responses instead of the internet,
    which is handy for testing changes without hitting anyone's servers.

STATA ANALOGY
    Think of each snapshot as one wave of a panel. The unit is a posting
    (key = ats + slug + job_id) and the time variable is snapshot_date.
"""

import argparse
import csv
import datetime as dt
import json
import re
import sys
import time
from pathlib import Path

import requests

from skills import common_blocks, drop_common, job_blocks, load_skills, tag_skills

# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parents[1]          # repository root
EMPLOYERS_FILE = ROOT / "config" / "employers.csv"
SNAPSHOT_DIR = ROOT / "data" / "snapshots"

# Be a polite visitor: say who we are and pause between requests.
# Replace the contact URL with your own GitHub repo once it exists.
HEADERS = {"User-Agent": "job-postings-research/0.1 (+https://github.com/<your-username>/<your-repo>)"}
PAUSE_SECONDS = 1.0
TIMEOUT_SECONDS = 30

# The public endpoints (checked live in November 2026).
ENDPOINTS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{slug}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true",
}

# Columns of the output file, in order. This is the "codebook".
COLUMNS = [
    "snapshot_date",   # date this snapshot was taken (YYYY-MM-DD)
    "naics2",          # 2-digit NAICS sector code of the employer (our stratum)
    "sector",          # sector name
    "employer",        # employer display name
    "ats",             # greenhouse / lever / ashby
    "slug",            # employer's job-board slug
    "job_id",          # posting id inside that ATS (unique within ats+slug)
    "title",           # job title as posted
    "department",      # department or team, if the employer provides one
    "location",        # location text as posted
    "remote",          # 1 if posting says remote, else 0
    "posted_date",     # date the ATS says the posting was first published
    "salary_min",      # annual pay range low end in USD, if structured data given
    "salary_max",      # annual pay range high end in USD
    "n_skills",        # number of dictionary skills found in the description
    "skills",          # those skills, separated by semicolons
    "url",             # link to the live posting
]

# ---------------------------------------------------------------------------
# Deciding whether a posting is in the United States
# ---------------------------------------------------------------------------
STATE_ABBR = (
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS "
    "MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY"
).split()
STATE_NAMES = [
    "Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado",
    "Connecticut", "Delaware", "Florida", "Hawaii", "Idaho", "Illinois",
    "Indiana", "Iowa", "Kansas", "Kentucky", "Louisiana", "Maine", "Maryland",
    "Massachusetts", "Michigan", "Minnesota", "Mississippi", "Missouri",
    "Montana", "Nebraska", "Nevada", "New Hampshire", "New Jersey",
    "New Mexico", "New York", "North Carolina", "North Dakota", "Ohio",
    "Oklahoma", "Oregon", "Pennsylvania", "Rhode Island", "South Carolina",
    "South Dakota", "Tennessee", "Texas", "Utah", "Vermont", "Virginia",
    "Washington", "West Virginia", "Wisconsin", "Wyoming",
]
US_PATTERN = re.compile(
    r"United States|\bU\.?S\.?A?\b|\bAmerica\b"
    r"|,\s*(" + "|".join(STATE_ABBR) + r")\b"
    r"|\b(" + "|".join(STATE_NAMES) + r")\b"
)


def looks_us(*texts):
    """True if any of the location strings looks like a U.S. location.

    This is a heuristic. Spot-check the 'location' column now and then and
    add patterns if you see misses (e.g. city names with no state).
    """
    return any(t and US_PATTERN.search(t) for t in texts)


# ---------------------------------------------------------------------------
# Getting data: from the internet, or from saved files when testing
# ---------------------------------------------------------------------------
def get_json(ats, slug, fixtures_dir=None):
    """Download (or read from disk) one employer's job-board feed."""
    if fixtures_dir:
        return json.loads((Path(fixtures_dir) / f"{ats}_{slug}.json").read_text())
    url = ENDPOINTS[ats].format(slug=slug)
    for attempt in range(3):                       # retry twice on hiccups
        try:
            r = requests.get(url, headers=HEADERS, timeout=TIMEOUT_SECONDS)
            r.raise_for_status()
            return r.json()
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))          # wait 5s, then 10s


def to_date(value):
    """Turn the vendors' assorted timestamp formats into YYYY-MM-DD."""
    if value in (None, ""):
        return ""
    if isinstance(value, (int, float)):           # Lever: milliseconds since 1970
        return dt.datetime.fromtimestamp(value / 1000, dt.timezone.utc).date().isoformat()
    return str(value)[:10]                         # ISO strings: keep the date part


# ---------------------------------------------------------------------------
# One "normalizer" per vendor: vendor format  ->  our common layout
# Each returns a list of dicts with keys from COLUMNS (minus the employer
# fields, which are added later) plus a temporary 'text' field for tagging.
# ---------------------------------------------------------------------------
def normalize_greenhouse(data):
    rows = []
    for j in data.get("jobs", []):
        location = (j.get("location") or {}).get("name", "")
        offices = "; ".join(o.get("location") or o.get("name", "") for o in j.get("offices", []))
        rows.append({
            "job_id": j["id"],
            "title": j.get("title", ""),
            "department": "; ".join(d["name"] for d in j.get("departments", [])),
            "location": location,
            "remote": int("remote" in location.lower()),
            "posted_date": to_date(j.get("first_published") or j.get("updated_at")),
            "salary_min": "", "salary_max": "",   # Greenhouse has no structured pay field
            "url": j.get("absolute_url", ""),
            "is_us": looks_us(location, offices),
            "blocks": job_blocks(j.get("content", "")),
        })
    return rows


def normalize_lever(data):
    rows = []
    for j in data:                                 # Lever returns a plain list
        cat = j.get("categories") or {}
        location = cat.get("location", "") or ""
        all_locs = "; ".join(cat.get("allLocations") or [])
        pay = j.get("salaryRange") or {}
        yearly = pay.get("interval", "").startswith("per-year") and pay.get("currency") == "USD"
        # Lever splits an ad into a description, titled lists ("What you'll
        # do", "Benefits", ...) and closing text; boilerplate parts are dropped.
        blocks = job_blocks(j.get("description") or j.get("descriptionPlain", ""))
        for l in j.get("lists", []):
            blocks += job_blocks(l.get("content", ""), heading=l.get("text", ""))
        blocks += job_blocks(j.get("additional") or j.get("additionalPlain", ""))
        rows.append({
            "job_id": j["id"],
            "title": j.get("text", ""),
            "department": " / ".join(filter(None, [cat.get("department"), cat.get("team")])),
            "location": location,
            "remote": int((j.get("workplaceType") or "") == "remote" or "remote" in location.lower()),
            "posted_date": to_date(j.get("createdAt")),
            "salary_min": pay.get("min", "") if yearly else "",
            "salary_max": pay.get("max", "") if yearly else "",
            "url": j.get("hostedUrl", ""),
            "is_us": j.get("country") == "US" or looks_us(location, all_locs),
            "blocks": blocks,
        })
    return rows


def normalize_ashby(data):
    rows = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:             # skip unlisted (hidden) jobs
            continue
        country = ((j.get("address") or {}).get("postalAddress") or {}).get("addressCountry", "")
        secondary = "; ".join(s.get("location", "") for s in j.get("secondaryLocations", []))
        # Pull the yearly USD salary range out of Ashby's compensation block.
        smin = smax = ""
        for c in ((j.get("compensation") or {}).get("summaryComponents") or []):
            if c.get("compensationType") == "Salary" and c.get("currencyCode") == "USD" \
                    and c.get("interval") == "1 YEAR":
                smin, smax = c.get("minValue") or "", c.get("maxValue") or ""
        rows.append({
            "job_id": j["id"],
            "title": j.get("title", ""),
            "department": " / ".join(filter(None, [j.get("department"), j.get("team")])),
            "location": j.get("location", ""),
            "remote": int(bool(j.get("isRemote"))),
            "posted_date": to_date(j.get("publishedAt")),
            "salary_min": smin, "salary_max": smax,
            "url": j.get("jobUrl", ""),
            "is_us": looks_us(country, j.get("location", ""), secondary),
            "blocks": job_blocks(j.get("descriptionHtml") or j.get("descriptionPlain", "")),
        })
    return rows


NORMALIZERS = {"greenhouse": normalize_greenhouse, "lever": normalize_lever, "ashby": normalize_ashby}


# ---------------------------------------------------------------------------
# Main routine
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="Take one snapshot of U.S. job postings.")
    parser.add_argument("--date", default=dt.date.today().isoformat(),
                        help="snapshot date to record (default: today)")
    parser.add_argument("--fixtures", default=None,
                        help="folder of saved JSON responses to use instead of the internet")
    parser.add_argument("--employers", default=EMPLOYERS_FILE,
                        help="employer list to use (default: config/employers.csv)")
    args = parser.parse_args()

    skills = load_skills()
    with open(args.employers, newline="", encoding="utf-8") as f:
        employers = list(csv.DictReader(f))

    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    out_rows, log_rows = [], []

    for emp in employers:
        status, n_all, n_us = "ok", 0, 0
        try:
            raw = get_json(emp["ats"], emp["slug"], args.fixtures)
            postings = NORMALIZERS[emp["ats"]](raw)
            n_all = len(postings)
            # company blurbs repeated across this employer's different jobs
            common = common_blocks([(p["title"], p["blocks"]) for p in postings])
            for p in postings:
                blocks = p.pop("blocks")
                if not p.pop("is_us"):
                    continue                        # keep U.S. postings only
                found = tag_skills(drop_common(blocks, common), skills)  # tag, then drop text
                p.update({
                    "snapshot_date": args.date,
                    "naics2": emp["naics2"], "sector": emp["sector"],
                    "employer": emp["employer"], "ats": emp["ats"], "slug": emp["slug"],
                    "n_skills": len(found), "skills": ";".join(found),
                })
                out_rows.append(p)
                n_us += 1
        except Exception as e:                      # one bad board should not stop the run
            status = f"error: {type(e).__name__}"
        log_rows.append({"snapshot_date": args.date, "employer": emp["employer"],
                         "ats": emp["ats"], "slug": emp["slug"], "status": status,
                         "n_postings_all": n_all, "n_postings_us": n_us})
        print(f"{emp['employer']:<28} {emp['ats']:<10} {status:<20} all={n_all:>5}  us={n_us:>5}")
        if not args.fixtures:
            time.sleep(PAUSE_SECONDS)

    # Save the snapshot (one row per U.S. posting).
    snap_file = SNAPSHOT_DIR / f"{args.date}.csv"
    with open(snap_file, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(out_rows)

    # Append to the fetch log, so we can tell "employer had 0 jobs" apart
    # from "we failed to reach the employer" when building monthly figures.
    log_file = SNAPSHOT_DIR / "fetch_log.csv"
    new_log = not log_file.exists()
    with open(log_file, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(log_rows[0].keys()))
        if new_log:
            w.writeheader()
        w.writerows(log_rows)

    n_err = sum(r["status"] != "ok" for r in log_rows)
    print(f"\nSaved {len(out_rows)} U.S. postings to {snap_file.relative_to(ROOT)}"
          f"  ({n_err} employer boards failed)")
    # Fail the scheduled job only if most boards failed (likely a network problem).
    sys.exit(1 if n_err > len(log_rows) / 2 else 0)


if __name__ == "__main__":
    main()
