*==============================================================================
* 01_monthly_trends.do
*
* PURPOSE
*   Turn the monthly posting file built by Python into:
*     (1) a sector-by-month table of open and new postings, with an index
*         (first month = 100) like the Indeed Hiring Lab job postings index;
*     (2) the share of postings that mention each skill, by month;
*     (3) median advertised pay where employers post it;
*   and export charts (PNG) and small CSV tables to docs/ for the website.
*
* INPUTS  (made by: python src/build_monthly.py)
*   data/monthly/posting_months.csv   one row per posting per month it was open
*   data/monthly/employer_months.csv  whether each employer's board was reached
*
* OUTPUTS
*   docs/img/*.png         charts for the dashboard and Substack posts
*   docs/data/*.csv        tidy tables the dashboard can link to
*
* HOW TO RUN
*   Edit the global "root" below to the folder where the repository lives,
*   then: do analysis/01_monthly_trends.do
*==============================================================================

version 15
clear all
set more off

*--- Where the repository lives on your computer (EDIT THIS LINE) -------------
global root "C:/Users/YOURNAME/Documents/job-postings"

global monthly "$root/data/monthly"
global img     "$root/docs/img"
global out     "$root/docs/data"
cap mkdir "$img"
cap mkdir "$out"

* Common look for every chart
set scheme s2color
local gopts graphregion(color(white)) bgcolor(white)


*==============================================================================
* STEP 1. Build a "constant panel" of employers
*   Problem: if an employer's board fails to load in a month, or the employer
*   joins the sample later, counts jump for reasons that have nothing to do
*   with hiring. Fix: keep only employers whose board was reached in EVERY
*   month. (This is the same logic as a balanced panel.)
*==============================================================================
import delimited using "$monthly/employer_months.csv", clear varnames(1)

gen byte reached = (n_ok > 0)
bysort employer: egen months_reached = total(reached)

quietly levelsof month
local n_months : word count `r(levels)'
display as text "Months of data so far: " as result `n_months'

keep if months_reached == `n_months'
keep employer
duplicates drop
display as text "Employers in the constant panel: " as result _N

tempfile panel
save `panel'


*==============================================================================
* STEP 2. Load the posting-month file and keep the constant panel
*==============================================================================
import delimited using "$monthly/posting_months.csv", clear varnames(1) ///
    bindquote(strict) maxquotedrows(unlimited)

* job_id is text for Lever/Ashby and numbers for Greenhouse; keep it as text
capture tostring job_id, replace

merge m:1 employer using `panel', keep(match) nogenerate

* Turn "2026-11" into a Stata monthly date (like 2026m11)
gen mdate = monthly(month, "YM")
format mdate %tm
label variable mdate "Month"

* Labels so tables and charts read well
label variable new_this_month "Posting first published this month"
label variable remote         "Posting is remote"
label variable salary_min     "Advertised pay, low end (USD/yr)"
label variable salary_max     "Advertised pay, high end (USD/yr)"

* A short sector label for legends
gen sector_short = sector
replace sector_short = "Prof./Technical"   if naics2 == 54
replace sector_short = "Health care"       if naics2 == 62
replace sector_short = "Finance/Insurance" if naics2 == 52
replace sector_short = "Transport/Wareh."  if naics2 == 48
replace sector_short = "Food/Lodging"      if naics2 == 72
replace sector_short = "Education"         if naics2 == 61
replace sector_short = "Energy"            if naics2 == 22

save "$monthly/posting_months.dta", replace


*==============================================================================
* STEP 3. Open and new postings by sector and month, with an index
*==============================================================================
preserve
    gen byte one = 1
    collapse (sum) open_postings = one new_postings = new_this_month ///
             (mean) share_remote = remote, by(naics2 sector_short mdate)

    * Index: each sector's first month = 100.
    * Read as "postings are X% above/below where they started".
    bysort naics2 (mdate): gen index_open = 100 * open_postings / open_postings[1]

    label variable open_postings "Open U.S. postings"
    label variable new_postings  "New U.S. postings"
    label variable index_open    "Open postings index (first month = 100)"

    * Chart: one line per sector
    encode sector_short, gen(sector_id)
    xtset sector_id mdate
    xtline index_open, overlay `gopts'                                  ///
        title("Open job postings by sector")                            ///
        subtitle("Constant panel of employers, first month = 100")      ///
        note("Source: public Greenhouse, Lever and Ashby job boards.")  ///
        legend(size(small) cols(3))
    graph export "$img/index_by_sector.png", replace width(1600)

    * Table for the website
    drop sector_id
    sort naics2 mdate
    export delimited using "$out/sector_month.csv", replace
restore


*==============================================================================
* STEP 4. Skill shares: % of postings mentioning each skill, by month
*   The skill_* columns are 0/1, so their MEAN is the share of postings.
*==============================================================================
preserve
    collapse (mean) skill_*, by(mdate)

    * Go from wide (one column per skill) to long (one row per skill-month)
    reshape long skill_, i(mdate) j(skill) string
    rename skill_ share
    replace share = 100 * share
    label variable share "% of postings mentioning skill"

    export delimited using "$out/skills_month.csv", replace

    * Chart A: top 15 skills in the latest month
    quietly summarize mdate
    local latest = r(max)
    local latest_lbl : display %tmMonth_CCYY `latest'
    * rank skills within the latest month, then chart the top 15
    gsort -share
    gen rank = sum(mdate == `latest') if mdate == `latest'
    graph hbar share if rank <= 15, over(skill, sort(1) descending)        ///
        `gopts' ytitle("% of postings") title("Top 15 skills in postings") ///
        subtitle("`latest_lbl'") note("Keyword match on posting text; see config/skills.csv")
    graph export "$img/top_skills_latest.png", replace width(1600)
    drop rank

    * Chart B: trends for a few skills worth writing about (edit this list)
    local watch "generative_ai machine_learning python excel customer_service"
    gen keep_me = 0
    foreach s of local watch {
        replace keep_me = 1 if skill == "`s'"
    }
    encode skill if keep_me, gen(skill_id)
    xtset skill_id mdate
    xtline share if keep_me, overlay `gopts'                 ///
        title("Selected skills over time") ytitle("% of postings")
    graph export "$img/selected_skills_trend.png", replace width(1600)
restore


*==============================================================================
* STEP 5. Skill shares by sector (latest month) -- good for blog tables
*==============================================================================
preserve
    quietly summarize mdate
    keep if mdate == r(max)
    collapse (mean) skill_generative_ai skill_python skill_sql skill_excel ///
             skill_communication skill_customer_service, by(sector_short)
    foreach v of varlist skill_* {
        replace `v' = round(100 * `v', 0.1)
    }
    list, noobs abbreviate(20) separator(0)
    export delimited using "$out/skills_by_sector_latest.csv", replace
restore


*==============================================================================
* STEP 6. Advertised pay (only where the employer posts a structured range)
*   Coverage is partial: Ashby and some Lever boards provide it; Greenhouse
*   does not in a structured field. Always report the N alongside medians.
*==============================================================================
gen pay_mid = (salary_min + salary_max) / 2 if !missing(salary_min, salary_max)
label variable pay_mid "Midpoint of advertised pay range (USD/yr)"

quietly summarize mdate
tabstat pay_mid if mdate == r(max), by(sector_short) statistics(p50 n) format(%9.0fc)


display as result _n "Done. Charts are in $img and tables in $out"
