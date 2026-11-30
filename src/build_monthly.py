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
       one per skill (skill_python, skill_sql, ...), plus one per skill
       family (fam_coding, fam_writing, fam_teaching, ...).
       (Stata analogy: a loop of -gen skill_x = strpos(skills, "x") > 0-.)
    5. Gives each posting an O*NET occupation from its title
       (src/classify_titles.py): onet_soc, onet_title, soc2, soc2_name,
       soc_score (match confidence, 0-1), soc_margin, soc_method.
       Skipped with a warning if the O*NET files are not in config/onet/.
    6. Writes:
         data/monthly/posting_months.csv   posting x month panel (main file)
         data/monthly/employer_months.csv  employer x month: was the board
                                           reached, and how many postings
    Analysis and charts happen in Stata: analysis/01_monthly_trends.do

HOW TO RUN
    python src/build_monthly.py
"""

from pathlib import Path

import pandas as pd

from skills import load_families, load_skills

try:                                   # needs scikit-learn and config/onet/
    from classify_titles import ONET, TitleMatcher
except ImportError:
    TitleMatcher = None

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

    # ---- 4. Skill and skill-family indicator columns --------------------------
    skill_names = [name for name, _ in load_skills()]
    skill_sets = pm["skills"].str.split(";").apply(set)
    dummies = pd.DataFrame({f"skill_{s}": skill_sets.apply(lambda st, s=s: int(s in st))
                            for s in skill_names}, index=pm.index)
    # A posting asks for a FAMILY (e.g. fam_writing) if it asks for any skill
    # in that family. Families and their variable names: config/family_gwa.csv
    # (Stata analogy: egen fam_writing = rowmax(skill_technical_writing ...)).
    families = load_families()
    fam_file = ROOT / "config" / "family_gwa.csv"
    if families and fam_file.exists():
        fam_var = (pd.read_csv(fam_file).drop_duplicates("family")
                     .set_index("family")["family_var"])
        for fam, var in fam_var.items():
            members = [f"skill_{s}" for s, f in families.items()
                       if f == fam and f"skill_{s}" in dummies]
            dummies[var] = dummies[members].max(axis=1) if members else 0
    pm = pd.concat([pm.drop(columns="skills"), dummies], axis=1)

    # ---- 5. Occupation from job title -------------------------------------------
    if TitleMatcher is not None and (ONET / "occupation_data.csv").exists():
        soc = TitleMatcher().classify(pm["title"])
        soc = soc.drop(columns=["title_clean", "matched_ref"])
        pm = pm.merge(soc, on="title", how="left")   # like Stata: merge m:1 title
    else:
        print("WARNING: O*NET files or scikit-learn missing; no occupation columns. "
              "Run: python src/get_onet.py")

    # ---- 6. Employer x month coverage file ------------------------------------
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
