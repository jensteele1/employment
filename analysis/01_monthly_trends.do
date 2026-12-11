*==============================================================================
* 01_monthly_trends.do
*
* PURPOSE
*   Turn the monthly posting file built by Python into:
*     (1) a sector-by-month index of open postings that is NOT dominated by
*         one or two very large employers (capped employer weights);
*     (2) the share of postings that mention each skill, by month, weighted
*         the same way (with the unweighted share alongside for comparison);
*     (3) advertised pay where employers post it, with coverage reported and
*         thin cells suppressed;
*   and export charts (PNG) and small CSV tables to docs/ for the website.
*
* INPUTS  (made by: python src/build_monthly.py)
*   data/monthly/posting_months.csv   one row per posting per month it was open
*   data/monthly/employer_months.csv  whether each employer's board was reached
*   config/sector_weights.csv         OPTIONAL: naics2,weight (e.g. JOLTS openings
*                                     shares). If absent, sectors count equally.
*
* OUTPUTS
*   docs/img/ (PNG files)   charts for the dashboard and Substack posts
*   docs/data/ (CSV files)  tidy tables the dashboard can link to
*
* WEIGHTING IN ONE PARAGRAPH
*   Raw counts let one employer drive a sector (Anduril alone is ~70% of our
*   Manufacturing postings). So we (a) give every employer its own index
*   (its first month = 100), (b) average those indexes within a sector using
*   each employer's share of the sector's postings in the base month, CAPPED
*   at $cap (default 25%) and re-spread to the others, and (c) average the
*   sectors using sector weights (equal by default). Skill shares use the same
*   weights, applied per posting: weight = sector weight x employer weight, divided by the
*   employer's postings that month. Every employer therefore counts for at
*   most its capped share, however many ads it posts.
*
* HOW TO RUN
*   Edit the global "root" below to the folder where the repository lives,
*   then: do analysis/01_monthly_trends.do        (written for Stata 15+)
*   Running one section at a time also works, as long as the settings block
*   at the top has been run first: steps pass data through small .dta files
*   in data/monthly (not temporary files, which vanish between runs).
*==============================================================================

version 15
clear all
set more off
// this is where I pull monthly factors and aggregate them into the monthly report

*--- Where the repository lives on your computer (EDIT THIS LINE) -------------
global root "C:/Users/steele/OneDrive - american.edu/Documents/GitHub/employment"

global monthly "$root/data/monthly"
global config  "$root/config"
global img     "$root/docs/img"
global out     "$root/docs/data"
cap mkdir "$img"
cap mkdir "$out"

*--- Analysis settings (change here, not further down) ------------------------
global cap        0.25   // max weight any one employer gets within its sector
global min_pay_n  30     // suppress pay medians built on fewer postings ...
global min_pay_emp 3     // ... or on fewer employers than this

* Common look for every chart
set scheme s2color
local gopts graphregion(color(white)) bgcolor(white)


*==============================================================================
* STEP 1. Build a "constant panel" of employers
*   Keep only employers whose board was reached in EVERY month, so outages
*   or new additions to the sample don't look like hiring swings.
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

save "$monthly/constant_panel.dta", replace


*==============================================================================
* STEP 2. Load the posting-month file and keep the constant panel
*==============================================================================
import delimited using "$monthly/posting_months.csv", clear varnames(1) ///
    bindquote(strict)

* job_id is text for Lever/Ashby and numbers for Greenhouse; keep it as text
capture tostring job_id, replace

merge m:1 employer using "$monthly/constant_panel.dta", keep(match) nogenerate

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
replace sector_short = "Retail"            if naics2 == 44
replace sector_short = "Information"       if naics2 == 51


*==============================================================================
* STEP 3. Employer weights (capped) and sector weights
*==============================================================================
* Read optional sector weights first (Stata can't nest preserve blocks)
global have_sw 0
capture confirm file "$config/sector_weights.csv"
if _rc == 0 {
    preserve
        import delimited using "$config/sector_weights.csv", clear varnames(1)
        keep naics2 weight
        save "$monthly/sector_weights.dta", replace
    restore
    global have_sw 1
}

preserve
    gen byte one = 1
    collapse (sum) open_e = one new_e = new_this_month, ///
        by(naics2 sector_short employer mdate)

    * Base month = first month in the data. An employer's base size is its
    * number of open postings that month.
    quietly summarize mdate
    global base_month = r(min)
    gen base_tmp = open_e if mdate == $base_month
    bysort employer: egen base_e = max(base_tmp)
    drop base_tmp

    * Employers with no U.S. postings in the base month can't be indexed.
    count if missing(base_e) | base_e == 0
    if r(N) > 0 display as text "Note: dropping employer-months with no base-month postings: " r(N)
    drop if missing(base_e) | base_e == 0

    * Raw weight = employer's share of its sector's base-month postings
    bysort naics2 mdate: egen base_sector = total(base_e)
    gen w_raw = base_e / base_sector

    * Cap: no employer above $cap of its sector. A sector with only n
    * employers can't go below 1/n each, so the cap is at least 1/n there.
    bysort naics2 mdate: gen n_emp = _N
    gen capeff = max($cap, 1 / n_emp)

    * Iteratively cap the big employers and spread the excess over the rest
    * in proportion to their size (10 passes is plenty to converge).
    gen w_e = w_raw
    forvalues it = 1/10 {
        quietly {
            gen byte is_capped = (w_e >= capeff - 1e-9)
            replace w_e = capeff if is_capped
            bysort naics2 mdate: egen s_cap = total(w_e * is_capped)
            bysort naics2 mdate: egen s_unc = total(w_e * !is_capped)
            replace w_e = w_e * (1 - s_cap) / s_unc if !is_capped & s_unc > 0
            drop is_capped s_cap s_unc
        }
    }
    label variable w_e "Employer weight within sector (capped)"

    * Show who was capped, so you can mention it in posts
    display as text _n "Employers whose weight was capped (base month):"
    list sector_short employer open_e w_raw w_e ///
        if mdate == $base_month & w_raw > w_e + 0.001, noobs abbreviate(14)

    * Sector weights: from config/sector_weights.csv if you add one
    * (columns naics2,weight; e.g. each sector's share of JOLTS job openings),
    * otherwise every sector counts equally.
    if "$have_sw" == "1" {
        merge m:1 naics2 using "$monthly/sector_weights.dta", keep(master match) nogenerate
        replace weight = 0 if missing(weight)
        display as text "Sector weights read from config/sector_weights.csv"
    }
    else {
        gen weight = 1
        display as text "No config/sector_weights.csv found: sectors weighted equally"
    }
    * Rescale sector weights to sum to 1 over the sectors present each month
    bysort naics2 mdate: gen byte first_in_sector = (_n == 1)
    bysort mdate: egen wsum = total(weight * first_in_sector)
    gen W_s = weight / wsum
    label variable W_s "Sector weight"
    drop weight wsum first_in_sector

    save "$monthly/employer_weights.dta", replace
restore


*==============================================================================
* STEP 4. Sector index (weighted) and the overall index
*==============================================================================
preserve
    use "$monthly/employer_weights.dta", clear

    * Each employer's own index: base month = 100
    gen idx_e = 100 * open_e / base_e

    * Sector index = weighted average of its employers' indexes.
    * Raw totals are kept for reference (they are NOT comparable over time
    * if a giant employer swings).
    gen widx = w_e * idx_e
    collapse (sum) index_open = widx open_postings = open_e new_postings = new_e ///
             (mean) W_s, by(naics2 sector_short mdate)

    label variable index_open    "Open postings index (base month = 100, capped weights)"
    label variable open_postings "Open U.S. postings (raw count)"
    label variable new_postings  "New U.S. postings (raw count)"

    * Overall index across sectors, using sector weights
    bysort mdate: egen index_all = total(W_s * index_open)
    label variable index_all "All-sector index (base month = 100)"

    sort naics2 mdate
    export delimited using "$out/sector_month.csv", replace

    * Chart: one connected line per sector, overall in black.
    * (Built as a list of plots so it works even with one month of data.)
    local plots ""
    local legend ""
    local i = 1
    quietly levelsof sector_short, local(sectors)
    foreach s of local sectors {
        local plots `plots' (connected index_open mdate if sector_short == "`s'", msize(small))
        local legend `legend' `i' "`s'"
        local ++i
    }
    local plots `plots' (connected index_all mdate if naics2 == naics2[1], ///
        lcolor(black) mcolor(black) lwidth(thick))
    local legend `legend' `i' "All sectors"
    twoway `plots', `gopts'                                                  ///
        title("Open job postings by sector")                                 ///
        subtitle("Constant employer panel, base month = 100, employer weight capped at 25%") ///
        ytitle("Index") xtitle("")                                           ///
        note("Source: public Greenhouse, Lever and Ashby job boards.")       ///
        legend(order(`legend') size(small) cols(3))
    graph export "$img/index_by_sector.png", replace width(1600)
restore


*==============================================================================
* STEP 5. Skill shares by month: weighted and unweighted
*   skill_* columns are 0/1, so their mean is the share of postings.
*   Weighted: each posting's weight = sector weight x employer weight
*             / employer's postings that month.
*==============================================================================
merge m:1 employer mdate using "$monthly/employer_weights.dta", keepusing(w_e W_s open_e) ///
    keep(match) nogenerate
gen double pw = W_s * w_e / open_e // this is the posting weight
label variable pw "Posting weight (capped employer, sector-weighted)"

save "$monthly/posting_months.dta", replace

// where did I put the weights
preserve
    * Weighted shares
    collapse (mean) skill_* [pweight = pw], by(mdate)
    reshape long skill_, i(mdate) j(skill) string
    rename skill_ share_weighted
    save "$monthly/skills_weighted.dta", replace
restore
preserve
    * Unweighted shares, for comparison (what raw counts would say)
    collapse (mean) skill_*, by(mdate)
    reshape long skill_, i(mdate) j(skill) string
    rename skill_ share_unweighted
    merge 1:1 mdate skill using "$monthly/skills_weighted.dta", nogenerate

    replace share_weighted   = 100 * share_weighted
    replace share_unweighted = 100 * share_unweighted
    label variable share_weighted   "% of postings mentioning skill (weighted)"
    label variable share_unweighted "% of postings mentioning skill (raw)"
    format share_* %5.1f

    gsort mdate -share_weighted
    export delimited using "$out/skills_month.csv", replace

    * Chart A: top 15 skills in the latest month (weighted)
    quietly summarize mdate
    local latest = r(max)
    local latest_lbl : display %tmMonth_CCYY `latest'
    gsort -share_weighted
    gen rank = sum(mdate == `latest') if mdate == `latest'
    list skill share_weighted share_unweighted if rank <= 15, noobs
    graph hbar share_weighted if rank <= 15, over(skill, sort(1) descending) ///
        `gopts' ytitle("% of postings (weighted)")                         ///
        title("Top 15 skills in postings") subtitle("`latest_lbl'")         ///
        note("Keyword match on posting text (config/skills.csv). Employer weight capped at 25%.")
    graph export "$img/top_skills_latest.png", replace width(1600)
    drop rank

    * Chart B: trends for a few skills worth writing about (edit this list)
    local watch "generative_ai machine_learning python excel customer_service"
    local plots ""
    local legend ""
    local i = 1
    foreach s of local watch {
        local plots `plots' (connected share_weighted mdate if skill == "`s'", msize(small))
        local legend `legend' `i' "`s'"
        local ++i
    }
    twoway `plots', `gopts' title("Selected skills over time")  ///
        ytitle("% of postings (weighted)") xtitle("")           ///
        legend(order(`legend') size(small) cols(3))
    graph export "$img/selected_skills_trend.png", replace width(1600)
restore


*==============================================================================
* STEP 6. Skill shares by sector (latest month, weighted within sector)
*==============================================================================
preserve
    quietly summarize mdate
    keep if mdate == r(max)
    * Within one sector the sector weight is constant, so w_e / open_e is
    * enough; pw gives the same answer.
    * Only use skills that exist in the data (new skills appear after the
    * next Python run picks up config/skills.csv)
    local want "generative_ai python sql excel communication customer_service security_clearance"
    local have ""
    foreach s of local want {
        capture confirm variable skill_`s'
        if _rc == 0 local have `have' skill_`s'
    }
    collapse (mean) `have' [pweight = pw], by(sector_short)
    foreach v of varlist skill_* {
        replace `v' = round(100 * `v', 0.1)
    }
    list, noobs abbreviate(20) separator(0)
    export delimited using "$out/skills_by_sector_latest.csv", replace
restore


*==============================================================================
* STEP 7. Advertised pay, with coverage
*   Only Ashby and some Lever boards post structured ranges, so pay comes
*   from a minority of postings AND a minority of employers. We therefore
*   (a) report coverage, (b) count contributing employers, and
*   (c) blank out medians resting on too few postings or employers.
*==============================================================================
gen pay_mid = (salary_min + salary_max) / 2 if !missing(salary_min, salary_max)
label variable pay_mid "Midpoint of advertised pay range (USD/yr)"
gen byte has_pay = !missing(pay_mid)

preserve
    quietly summarize mdate
    keep if mdate == r(max)

    * Employers contributing pay data in each sector
    bysort sector_short employer: egen emp_has_pay = max(has_pay)
    bysort sector_short employer: gen byte first_emp = (_n == 1)
    gen byte pay_emp = emp_has_pay * first_emp

    collapse (count) n_postings = has_pay (sum) n_with_pay = has_pay   ///
             n_employers_pay = pay_emp (median) median_pay = pay_mid    ///
             (p25) p25_pay = pay_mid (p75) p75_pay = pay_mid, by(sector_short)

    gen pct_with_pay = round(100 * n_with_pay / n_postings, 0.1)
    gen byte suppressed = (n_with_pay < $min_pay_n | n_employers_pay < $min_pay_emp)
    foreach v in median_pay p25_pay p75_pay {
        replace `v' = . if suppressed
    }
    label variable pct_with_pay    "% of postings with a structured pay range"
    label variable n_employers_pay "Employers contributing pay data"
    label variable suppressed      "1 = too few postings or employers to report"

    format median_pay p25_pay p75_pay %9.0fc
    gsort -pct_with_pay
    list sector_short n_postings pct_with_pay n_employers_pay median_pay suppressed, ///
        noobs abbreviate(16) separator(0)
    export delimited using "$out/pay_by_sector_latest.csv", replace
restore

* Overall pay coverage, for the methods note in posts
quietly summarize has_pay
display as text _n "Share of postings with a structured pay range: " ///
    as result %4.1f 100 * r(mean) "%"

display as result _n "Done. Charts are in $img and tables in $out"
