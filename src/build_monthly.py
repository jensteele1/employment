"""
build_monthly.py  --  Turn weekly snapshots into monthly files for Stata.

WHAT THIS DOES
    1. Stacks every data/snapshots/YYYY-MM-DD.csv into one long table.
       (Stata analogy: -append- all the waves.)
    2. Collapses to ONE ROW PER POSTING PER MONTH in which the posting was
       seen open at least once. (Stata analogy: -collapse (first) ..., by(key month)-.)
    3. Marks whether the posting was NEW that month, using the employer's own
       "first published" date when available.
    4. Spreads the semicolon list of skills into 0/1 indicator columns,
       one per skill (skill_python, skill_sql, ...).
       (Stata analogy: a loop of -gen skill_x = strpos(skills, "x") > 0-.)
    5. Writes:
         data/monthly/posting_months.csv   posting x month panel (main file)
         data/monthly/employer_months.csv  employer x month: was the board
                                           reached, and how many postings
    Analysis and charts happen in Stata: analysis/01_monthly_trends.do

HOW TO RUN
    python src/build_monthly.py
"""

from pathlib import Path

import pandas as pd

from skills import load_skills

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT_DIR = ROOT / "data" / "snapshots"
MONTHLY_DIR = ROOT / "data" / "monthly"


def main():
    # ---- 1. Stack all snapshots ---------------------------------------------
    files = sorted(p for p in SNAPSHOT_DIR.glob("????-??-??.csv"))
    if not files:
        raise SystemExit("No snapshots found. Run src/fetch_postings.py first.")
    snaps = pd.concat(
        (pd.read_csv(f, dtype={"job_id": str, "naics2": str}, keep_default_na=False) for f in files),
        ignore_index=True,
    )
    snaps["month"] = snaps["snapshot_date"].str[:7]          # "2026-11"

    # ---- 2. One row per posting per month ------------------------------------
    key = ["ats", "slug", "job_id"]
    # 'first' keeps the first value seen within the month for descriptive fields;
    # the snapshot count tells us how many weekly snapshots the posting appeared in.
    pm = (snaps.sort_values("snapshot_date")
               .groupby(key + ["month"], as_index=False)
               .agg(naics2=("naics2", "first"), sector=("sector", "first"),
                    employer=("employer", "first"), title=("title", "first"),
                    department=("department", "first"), location=("location", "first"),
                    remote=("remote", "max"), posted_date=("posted_date", "first"),
                    salary_min=("salary_min", "first"), salary_max=("salary_max", "first"),
                    skills=("skills", "last"), n_snapshots=("snapshot_date", "nunique")))

    # Date each posting was first seen across ALL snapshots (not just this month).
    first_seen = snaps.groupby(key)["snapshot_date"].min().rename("first_seen")
    pm = pm.merge(first_seen, on=key, how="left")

    # ---- 3. New this month? ------------------------------------------------------
    # Prefer the ATS's own publish date. Fall back to the first snapshot we saw it in.
    # Note: in the very first month of collection, "first seen" is meaningless
    # (everything is first seen), which is why the publish date matters.
    start = pm["posted_date"].where(pm["posted_date"] != "", pm["first_seen"])
    pm["new_this_month"] = (start.str[:7] == pm["month"]).astype(int)

    # ---- 4. Skill indicator columns -------------------------------------------
    skill_names = [name for name, _ in load_skills()]
    skill_sets = pm["skills"].str.split(";")
    for s in skill_names:
        pm[f"skill_{s}"] = skill_sets.apply(lambda lst, s=s: int(s in lst))
    pm = pm.drop(columns="skills")

    # ---- 5. Employer x month coverage file ------------------------------------
    log = pd.read_csv(SNAPSHOT_DIR / "fetch_log.csv", keep_default_na=False)
    log["month"] = log["snapshot_date"].str[:7]
    log["ok"] = (log["status"] == "ok").astype(int)
    em = (log.groupby(["employer", "ats", "slug", "month"], as_index=False)
             .agg(n_fetches=("ok", "size"), n_ok=("ok", "sum"),
                  max_postings_us=("n_postings_us", "max")))

    MONTHLY_DIR.mkdir(parents=True, exist_ok=True)
    pm.to_csv(MONTHLY_DIR / "posting_months.csv", index=False)
    em.to_csv(MONTHLY_DIR / "employer_months.csv", index=False)
    print(f"posting_months.csv : {len(pm):,} rows, {pm['month'].nunique()} month(s)")
    print(f"employer_months.csv: {len(em):,} rows")


if __name__ == "__main__":
    main()
