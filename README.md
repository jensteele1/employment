# U.S. Job Postings Tracker (starter)

A low-cost pipeline that takes weekly snapshots of open U.S. job postings from
a sector-stratified sample of employers' **public** job boards (Greenhouse,
Lever, Ashby), tags skills, and builds monthly files for analysis in Stata.
Charts and tables publish to GitHub Pages from `docs/`.

## Layout

```
config/
  employers.csv        the employer sample: sector (NAICS), ATS, board slug
  skill_taxonomy.csv   skills dictionary: one regex per skill, its family, its
                       O*NET work activities (GWAs), and the O*NET hot
                       technologies it covers (edit freely)
  family_gwa.csv       20 skill families -> O*NET work activities (41 GWAs),
                       their 9 intermediate categories and 4 top groups
  gwa_hierarchy.csv    the 41 GWAs with their 9 categories, 4 groups, and families
  skills.csv           older dictionary, used only if skill_taxonomy.csv is missing
  title_overrides.csv  hand fixes for job title -> O*NET occupation matches
  onet/                O*NET 31.0 files (download with src/get_onet.py; CC BY 4.0)
src/
  fetch_postings.py    weekly: pull every board, keep U.S. postings, tag skills,
                       save data/snapshots/YYYY-MM-DD.csv (no description text)
  build_monthly.py     stack snapshots -> data/monthly/posting_months.csv
  skills.py            skill-tagging helpers used by fetch_postings.py
  get_onet.py          one-time: download O*NET 31.0 files to config/onet/
  classify_titles.py   job title -> O*NET-SOC occupation (used by build_monthly.py)
analysis/
  01_monthly_trends.do Stata: sector index, skill shares, pay; exports to docs/
data/
  snapshots/           one CSV per weekly run + fetch_log.csv
  monthly/             posting x month panel and employer coverage file
docs/                  GitHub Pages site (index.html, img/, data/)
tests/fixtures/        small saved API responses for offline testing
.github/workflows/     weekly scheduled run on GitHub Actions
```

## Quick start (on your computer)

```bash
pip install -r requirements.txt
python src/fetch_postings.py      # takes ~1 minute for 39 employers
python src/build_monthly.py
```

Then in Stata, set `global root` at the top of `analysis/01_monthly_trends.do`
and run it. Charts land in `docs/img/`, tables in `docs/data/`.

Offline test (no internet needed):

```bash
cd src
python fetch_postings.py --fixtures ../tests/fixtures \
    --employers ../tests/fixtures/employers_test.csv --date 2026-11-01
```

## Monthly routine

1. GitHub Actions takes a snapshot every Monday and commits it.
2. Early each month: `git pull`, run the .do file, `git push` the new charts.
3. Write the Substack post from `docs/data/*.csv` and the charts.

## Attribution

Occupation data: O*NET 31.0 Database by the U.S. Department of Labor,
Employment and Training Administration (USDOL/ETA), used under the CC BY 4.0
license. O*NET is a trademark of USDOL/ETA.

## Caveats

* The sample over-represents tech-forward, venture-backed firms. Large
  hospitals, retailers, manufacturers and governments mostly use Workday,
  iCIMS, SuccessFactors or Taleo, which are not covered here.
* Counts are postings, not hires or vacancies. Some employers post one
  "evergreen" ad for many openings; others post one ad per store.
* Compare against BLS JOLTS openings and the Indeed Hiring Lab index before
  drawing conclusions about the overall labor market.
