# U.S. Job Postings Tracker (starter)

A low-cost pipeline that takes weekly snapshots of open U.S. job postings from
a sector-stratified sample of employers' **public** job boards (Greenhouse,
Lever, Ashby), tags skills, and builds monthly files for analysis in Stata.
Charts and tables publish to GitHub Pages from `docs/`.

## Layout

```
config/
  employers.csv        the employer sample: sector (NAICS), ATS, board slug
  skills.csv           skills dictionary: one regex per skill (edit freely)
src/
  fetch_postings.py    weekly: pull every board, keep U.S. postings, tag skills,
                       save data/snapshots/YYYY-MM-DD.csv (no description text)
  build_monthly.py     stack snapshots -> data/monthly/posting_months.csv
  skills.py            skill-tagging helpers used by fetch_postings.py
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

## Caveats

* The sample over-represents tech-forward, venture-backed firms. Large
  hospitals, retailers, manufacturers and governments mostly use Workday,
  iCIMS, SuccessFactors or Taleo, which are not covered here.
* Counts are postings, not hires or vacancies. Some employers post one
  "evergreen" ad for many openings; others post one ad per store.
* Compare against BLS JOLTS openings and the Indeed Hiring Lab index before
  drawing conclusions about the overall labor market.
