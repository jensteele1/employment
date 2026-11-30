"""
get_onet.py  --  Download the O*NET 31.0 reference files this project uses.

WHAT THIS DOES
    Downloads seven CSV files from the O*NET Resource Center into config/onet/.
    Run it once now, and again whenever O*NET publishes a new release (change
    ONET_VERSION below). The files are small enough to keep in the repository,
    so every later step (and GitHub Actions) works offline from them.

    File                          What we use it for
    occupation_data.csv           official occupation titles and descriptions
    job_titles.csv                ~54,000 alternate job titles -> O*NET-SOC code
    sample_of_reported_titles.csv titles workers actually report -> O*NET-SOC code
    software_skills.csv           named software by occupation (Hot Technology flags)
    work_activities.csv           importance/level of the 41 GWAs by occupation
    career_interest_types.csv     RIASEC scores by occupation (high-point code)
    content_model_reference.csv   names and IDs of all O*NET elements (for labels)

LICENSE
    O*NET 31.0 Database by the U.S. Department of Labor, Employment and
    Training Administration (USDOL/ETA), used under the CC BY 4.0 license.
    Modified by this project (cleaned and merged). See README for attribution.

HOW TO RUN
    python src/get_onet.py
"""

from pathlib import Path

import requests

ONET_VERSION = "31_0"      # O*NET 31.0
BASE = f"https://www.onetcenter.org/dl_files/database/db_{ONET_VERSION}_csv/"
FILES = [
    "occupation_data.csv",
    "job_titles.csv",
    "sample_of_reported_titles.csv",
    "software_skills.csv",
    "work_activities.csv",
    "career_interest_types.csv",
    "content_model_reference.csv",
]
OUT_DIR = Path(__file__).resolve().parents[1] / "config" / "onet"
HEADERS = {"User-Agent": "job-postings-research/0.1"}


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        r = requests.get(BASE + name, headers=HEADERS, timeout=120)
        r.raise_for_status()
        (OUT_DIR / name).write_bytes(r.content)
        print(f"{name:<32} {len(r.content) / 1e6:6.2f} MB")
    (OUT_DIR / "VERSION.txt").write_text(
        f"O*NET {ONET_VERSION.replace('_', '.')} Database, USDOL/ETA, CC BY 4.0\n"
        f"Source: {BASE}\n")
    print(f"\nSaved to {OUT_DIR}")


if __name__ == "__main__":
    main()
