*==============================================================================
* 02_jolts_benchmark.do
*
* PURPOSE
*   Compare the sector mix of our job-postings sample with the sector mix of
*   U.S. job openings in BLS JOLTS, and summarize the gap with a Duncan
*   dissimilarity index:
*
*       D = 1/2 * sum over industries of | share_sample - share_JOLTS |
*
*   D runs from 0 (identical mix) to 1 (no overlap). Read it as "the share of
*   our postings that would have to move to another industry for our mix to
*   match JOLTS".
*
* BENCHMARK
*   JOLTS job openings, May 2026, not seasonally adjusted (series JTU...JOL),
*   from config/jolts_2026may.xlsx (BLS Data Series download, May 2016 to
*   May 2026). All years are saved; May 2026 is the baseline.
*
* OUTPUTS
*   data/benchmarks/jolts_shares.dta        JOLTS openings and shares, all years
*   docs/data/jolts_comparison.csv          industry-by-industry shares
*   docs/data/jolts_dissimilarity.csv       the D indexes
*   config/sector_weights_jolts2026.csv     sector weights for 01_monthly_trends.do
*                                           (rename to sector_weights.csv to use)
*
* HOW TO RUN
*   Run 01_monthly_trends.do first (it saves posting_months.dta with weights),
*   then: do analysis/02_jolts_benchmark.do        (Stata 15+)
*==============================================================================

version 15
clear all
set more off

*--- Where the repository lives on your computer (EDIT THIS LINE) -------------
global root "C:/Users/steele/OneDrive - american.edu/Documents/GitHub/employment"

global config  "$root/config"
global monthly "$root/data/monthly"
global bench   "$root/data/benchmarks"
global out     "$root/docs/data"
cap mkdir "$bench"

global base_year 2026      // JOLTS baseline: May of this year


*==============================================================================
* STEP 1. Read the JOLTS spreadsheet
*   Layout: row 4 holds headers ("Series ID", "May 2016", ... "May 2026");
*   data start in row 5, column A = series ID, columns B-L = May 2016-2026.
*==============================================================================
* cellrange(A5) = start at A5 and read to the end of the data, however many
* rows there are; then keep only real series rows (IDs start with "JTU")
import excel using "$config/jolts_2026may.xlsx", cellrange(A5) clear
keep if substr(A, 1, 3) == "JTU"
keep A-L
rename A series_id

* Columns B..L are May 2016..May 2026: name them jol2016 ... jol2026
local year = 2016
foreach v of varlist B-L {
    rename `v' jol`year'
    local ++year
}

* Wide to long: one row per series per year  (Stata: reshape long)
reshape long jol, i(series_id) j(year)
rename jol openings
label variable openings "JOLTS job openings, May, thousands (NSA)"

* The industry code is characters 4-9 of the series ID (JTU|300000|...|JOL)
gen jolts_code = substr(series_id, 4, 6)


*==============================================================================
* STEP 2. Name the industries and mark a non-overlapping partition
*   JOLTS mixes totals and sub-industries (e.g. 300000 Manufacturing also
*   splits into 320000 Durable and 340000 Nondurable). To compute shares we
*   need industries that add up to total nonfarm exactly once each.
*==============================================================================
gen jolts_name = ""
replace jolts_name = "Total nonfarm"                          if jolts_code == "000000"
replace jolts_name = "Total private"                          if jolts_code == "100000"
replace jolts_name = "Mining and logging"                     if jolts_code == "110099"
replace jolts_name = "Construction"                           if jolts_code == "230000"
replace jolts_name = "Manufacturing"                          if jolts_code == "300000"
replace jolts_name = "Durable goods manufacturing"            if jolts_code == "320000"
replace jolts_name = "Nondurable goods manufacturing"         if jolts_code == "340000"
replace jolts_name = "Trade, transportation, and utilities"   if jolts_code == "400000"
replace jolts_name = "Wholesale trade"                        if jolts_code == "420000"
replace jolts_name = "Retail trade"                           if jolts_code == "440000"
replace jolts_name = "Transportation, warehousing, utilities" if jolts_code == "480099"
replace jolts_name = "Information"                            if jolts_code == "510000"
replace jolts_name = "Financial activities"                   if jolts_code == "510099"
replace jolts_name = "Finance and insurance"                  if jolts_code == "520000"
replace jolts_name = "Real estate and rental and leasing"     if jolts_code == "530000"
replace jolts_name = "Professional and business services"     if jolts_code == "540099"
replace jolts_name = "Private education and health services"  if jolts_code == "600000"
replace jolts_name = "Educational services"                   if jolts_code == "610000"
replace jolts_name = "Health care and social assistance"      if jolts_code == "620000"
replace jolts_name = "Leisure and hospitality"                if jolts_code == "700000"
replace jolts_name = "Arts, entertainment, and recreation"    if jolts_code == "710000"
replace jolts_name = "Accommodation and food services"        if jolts_code == "720000"
replace jolts_name = "Other services"                         if jolts_code == "810000"
replace jolts_name = "Government"                             if jolts_code == "900000"
replace jolts_name = "Federal government"                     if jolts_code == "910000"
replace jolts_name = "State and local government"             if jolts_code == "920000"
replace jolts_name = "State and local government education"   if jolts_code == "923000"
replace jolts_name = "State and local government, excl. education" if jolts_code == "929000"

* The 18 industries that together make up total nonfarm
gen byte partition = inlist(jolts_code, "110099", "230000", "300000", "420000", ///
    "440000", "480099", "510000", "520000", "530000")                            ///
    | inlist(jolts_code, "540099", "610000", "620000", "710000", "720000",       ///
    "810000", "910000", "923000", "929000")
label variable partition "1 = part of the non-overlapping industry partition"

* Share of total openings, within year, over the partition only
bysort year: egen part_total = total(openings * partition)
gen jolts_share = openings / part_total if partition
label variable jolts_share "Share of JOLTS openings (partition industries)"

* Check: the partition should add up to total nonfarm (off by rounding only)
gen nonfarm_tmp = openings if jolts_code == "000000"
bysort year: egen nonfarm = max(nonfarm_tmp)
gen gap = part_total - nonfarm
display as text _n "Partition total minus total nonfarm, by year (thousands):"
tabstat gap, by(year) statistics(mean) nototal format(%6.0f)
drop nonfarm_tmp nonfarm gap part_total

order series_id jolts_code jolts_name partition year openings jolts_share
sort year jolts_code
save "$bench/jolts_shares.dta", replace


*==============================================================================
* STEP 3. Sector mix of our sample, in JOLTS industries
*   Crosswalk from our naics2 to JOLTS:
*     51 Information      -> 510000        52 Finance/insurance -> 520000
*     54 Prof./technical  -> 540099 (JOLTS also includes NAICS 55-56 here)
*     62 Health care      -> 620000        61 Education         -> 610000
*     44 Retail           -> 440000        31 Manufacturing     -> 300000
*     72 Food/lodging     -> 720000
*     48 Transportation AND 22 Utilities -> 480099 (JOLTS combines them)
*   We use the latest month of our data.
*==============================================================================
use "$monthly/posting_months.dta", clear     // saved by 01_monthly_trends.do

quietly summarize mdate
local last = r(max)
global sample_month : display %tmMonth_CCYY `last'
keep if mdate == `last'

gen jolts_code = ""
replace jolts_code = "510000" if naics2 == 51
replace jolts_code = "520000" if naics2 == 52
replace jolts_code = "540099" if naics2 == 54
replace jolts_code = "620000" if naics2 == 62
replace jolts_code = "610000" if naics2 == 61
replace jolts_code = "440000" if naics2 == 44
replace jolts_code = "300000" if naics2 == 31
replace jolts_code = "720000" if naics2 == 72
replace jolts_code = "480099" if inlist(naics2, 48, 22)
assert jolts_code != ""          // stops if a new sector has no crosswalk yet

* Raw mix (each posting counts once) and weighted mix (capped employer
* weights x sector weights, the pw built in 01_monthly_trends.do)
gen byte one = 1
capture confirm variable pw
if _rc gen pw = 1
collapse (sum) n_postings = one wsum = pw, by(jolts_code)
egen tot_n = total(n_postings)
egen tot_w = total(wsum)
gen share_raw = n_postings / tot_n
gen share_wtd = wsum / tot_w
keep jolts_code n_postings share_raw share_wtd

save "$bench/sample_mix.dta", replace


*==============================================================================
* STEP 4. Merge with JOLTS (baseline year) and compute D
*==============================================================================
use "$bench/jolts_shares.dta", clear
keep if year == $base_year & partition
merge 1:1 jolts_code using "$bench/sample_mix.dta"
assert _merge != 2               // every sample industry must exist in JOLTS
gen byte covered = (_merge == 3)
drop _merge
foreach v in n_postings share_raw share_wtd {
    replace `v' = 0 if missing(`v')       // industries we don't sample at all
}
label variable covered "1 = our sample has employers in this industry"

* (a) Whole economy: industries we don't sample count as pure gaps
gen absdiff_raw = abs(share_raw - jolts_share)
gen absdiff_wtd = abs(share_wtd - jolts_share)
quietly summarize absdiff_raw
scalar s_D_all_raw = r(sum) / 2
quietly summarize absdiff_wtd
scalar s_D_all_wtd = r(sum) / 2

* (b) Covered industries only: rescale JOLTS shares to the industries we
*     sample, so D measures the mix WITHIN our coverage
quietly summarize jolts_share if covered
scalar s_covered_share = r(sum)
gen jolts_share_cov = jolts_share / s_covered_share if covered
gen absdiff_cov_raw = abs(share_raw - jolts_share_cov) if covered
gen absdiff_cov_wtd = abs(share_wtd - jolts_share_cov) if covered
quietly summarize absdiff_cov_raw
scalar s_D_cov_raw = r(sum) / 2
quietly summarize absdiff_cov_wtd
scalar s_D_cov_wtd = r(sum) / 2

display as text _n "Sample month: $sample_month   JOLTS baseline: May $base_year"
display as text "Share of JOLTS openings in industries we cover: " ///
    as result %5.1f 100 * s_covered_share "%"
display as text "Dissimilarity, whole economy:   raw " as result %5.3f s_D_all_raw ///
    as text "   weighted " as result %5.3f s_D_all_wtd
display as text "Dissimilarity, covered only:    raw " as result %5.3f s_D_cov_raw ///
    as text "   weighted " as result %5.3f s_D_cov_wtd

* Industry table, biggest gaps first
gen gap_pts = 100 * (share_raw - jolts_share)
label variable gap_pts "Sample minus JOLTS share, percentage points (raw)"
foreach v in jolts_share share_raw share_wtd jolts_share_cov {
    replace `v' = round(100 * `v', 0.1)
}
replace gap_pts = round(gap_pts, 0.1)
gsort -covered -gap_pts
list jolts_name jolts_share share_raw share_wtd gap_pts covered, ///
    noobs abbreviate(14) separator(0)
keep jolts_code jolts_name covered openings jolts_share jolts_share_cov ///
     n_postings share_raw share_wtd gap_pts
export delimited using "$out/jolts_comparison.csv", replace

* One-row file with the indexes, for the dashboard and posts
clear
set obs 1
gen sample_month   = "$sample_month"
gen jolts_baseline = "May $base_year"
gen covered_share  = round(100 * s_covered_share, 0.1)
gen D_all_raw = round(s_D_all_raw, 0.001)
gen D_all_wtd = round(s_D_all_wtd, 0.001)
gen D_cov_raw = round(s_D_cov_raw, 0.001)
gen D_cov_wtd = round(s_D_cov_wtd, 0.001)
export delimited using "$out/jolts_dissimilarity.csv", replace


*==============================================================================
* STEP 5. Sector weights for 01_monthly_trends.do (written, NOT switched on)
*   Each of our sectors gets its JOLTS industry's May $base_year share of
*   openings. 22 Utilities and 48 Transportation share one JOLTS industry, so
*   they split it equally. To use these weights, rename the file to
*   config/sector_weights.csv and re-run 01_monthly_trends.do.
*==============================================================================
use "$bench/jolts_shares.dta", clear
keep if year == $base_year & partition
keep jolts_code jolts_share
save "$bench/jolts_base_shares.dta", replace

clear
input naics2 str6 jolts_code
51 "510000"
52 "520000"
54 "540099"
62 "620000"
61 "610000"
44 "440000"
31 "300000"
72 "720000"
48 "480099"
22 "480099"
end
merge m:1 jolts_code using "$bench/jolts_base_shares.dta", keep(match) nogenerate
bysort jolts_code: gen weight = jolts_share / _N   // split shared industries
keep naics2 weight
sort naics2
export delimited using "$config/sector_weights_jolts2026.csv", replace

display as result _n "Done. See docs/data/jolts_comparison.csv and jolts_dissimilarity.csv"
