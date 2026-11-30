"""
classify_titles.py  --  Match job titles to O*NET-SOC occupations.

WHAT THIS DOES
    Gives every posting title an O*NET-SOC occupation code (e.g. 15-1252.00
    Software Developers), the 2-digit SOC major group (15 Computer and
    Mathematical), and a confidence score, using only free O*NET files.

HOW THE MATCH WORKS (plain language)
    1. Reference list: every title O*NET links to an occupation, from three
       files: official occupation titles, ~54,000 alternate job titles, and
       ~8,000 titles workers reported. Each reference title carries a code.
    2. Clean the posting title: drop seniority words ("Senior", "II"),
       work-arrangement notes ("Remote", "Hybrid"), anything in brackets,
       and team names after a dash or comma ("Engineer - Payments").
    3. Score similarity between the cleaned title and every reference title
       using TF-IDF (words and 3-5 letter fragments, so "Engineer" and
       "Engineering" still match). TF-IDF gives rare, informative words like
       "Phlebotomist" more weight than common ones like "Specialist".
    4. Take the best-scoring occupation. Its score (0 to 1) is the confidence.
       "margin" is how far ahead it is of the best DIFFERENT occupation:
       a small margin means the title is ambiguous.
    5. Overrides in config/title_overrides.csv are applied first. Add a row
       whenever a recurring title is matched wrongly.

STATA ANALOGY
    Like -matchit- (fuzzy string matching), keeping the single best match per
    title together with its similarity score.

HOW TO RUN
    python src/classify_titles.py          # classifies titles in data/monthly
    Output: data/monthly/title_soc.csv (one row per distinct title)
"""

import re
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.sparse import hstack
from sklearn.feature_extraction.text import TfidfVectorizer

ROOT = Path(__file__).resolve().parents[1]
ONET = ROOT / "config" / "onet"
OVERRIDES = ROOT / "config" / "title_overrides.csv"

# 2018 SOC major groups (first two digits of the code)
SOC2_NAMES = {
    "11": "Management", "13": "Business and Financial Operations",
    "15": "Computer and Mathematical", "17": "Architecture and Engineering",
    "19": "Life, Physical, and Social Science", "21": "Community and Social Service",
    "23": "Legal", "25": "Educational Instruction and Library",
    "27": "Arts, Design, Entertainment, Sports, and Media",
    "29": "Healthcare Practitioners and Technical", "31": "Healthcare Support",
    "33": "Protective Service", "35": "Food Preparation and Serving Related",
    "37": "Building and Grounds Cleaning and Maintenance",
    "39": "Personal Care and Service", "41": "Sales and Related",
    "43": "Office and Administrative Support", "45": "Farming, Fishing, and Forestry",
    "47": "Construction and Extraction", "49": "Installation, Maintenance, and Repair",
    "51": "Production", "53": "Transportation and Material Moving",
    "55": "Military Specific",
}

# Words that describe level or arrangement rather than the occupation
NOISE = re.compile(
    r"\b(senior|sr|junior|jr|lead|principal|staff|associate|assoc|intern(ship)?|"
    r"entry[- ]level|mid[- ]level|i{1,3}|iv|v|[0-9]+|remote|hybrid|"
    r"onsite|on-site|part[- ]time|full[- ]time|contract(or)?|temporary|temp|"
    r"seasonal|us|usa|new grad|apprentice)\b", re.IGNORECASE)

# ...but when one of these is the LAST word it is the job itself
# ("Operations Associate", "Shift Lead"), so it is kept.
KEEP_LAST = {"associate", "lead", "apprentice", "intern"}

# "Director, Product Finance" -> "Product Finance Director": when the text
# before the first comma is only a rank, move it after the next segment.
RANK_FIRST = re.compile(
    r"((senior|sr\.?|associate|assistant|deputy|executive|group|regional)\s+)*"
    r"(manager|director|vice president|vp|svp|evp|head|chief|lead|supervisor|"
    r"president|officer|counsel|associate|analyst|specialist|principal)", re.IGNORECASE)

# Light plural -> singular so "Data Scientists" (an O*NET occupation title)
# matches "Data Scientist" (a posting title).
PLURAL = re.compile(r"\b(\w+?(er|or|ist|ian|ant|ent|ive|ee|yst|ect))s\b")

# Common last words of job titles. Used to tell "Altius - Product Engineer"
# (brand first, job second) from "Engineer - Payments" (job first, team second).
JOB_NOUN = re.compile(
    r".*\b(engineer|manager|director|analyst|specialist|designer|developer|"
    r"scientist|technician|associate|representative|coordinator|administrator|"
    r"architect|consultant|counsel|attorney|lawyer|nurse|physician|therapist|"
    r"teacher|instructor|writer|editor|recruiter|accountant|planner|operator|"
    r"mechanic|driver|lead|supervisor|executive|officer|advisor|strategist|"
    r"assistant|agent|clerk|cook|chef|server|cashier|programmer|researcher|"
    r"partner|owner|buyer|inspector|machinist|welder|electrician|worker)s?$",
    re.IGNORECASE)

GENERIC = {"associate", "lead", "manager", "director", "specialist", "analyst",
           "engineer", "owner", "deputy", "principal", "partner", "consultant",
           "coordinator", "assistant", "executive", "officer", "supervisor",
           "chief", "head", "staff", "member", "team member", "agent",
           "representative", "technician", "operator", "worker", "operations",
           "developer", "scientist", "strategist", "administrator", "advisor"}

SEPARATORS = r"\s[-–—|/]\s|,\s|:\s|\s[-–—]|[-–—]\s"


def clean_title(title):
    """Reduce a posting title to its occupational core."""
    t = str(title).strip()
    t = re.sub(r"[\(\[\{].*?[\)\]\}]", " ", t)        # drop bracketed notes
    t = re.sub(r"\bhead of\s+([^,|/:\-–—]+)", r"\1 director ", t, flags=re.IGNORECASE)
    parts = [p.strip() for p in re.split(SEPARATORS, t) if p.strip()]
    # skip leading segments that are only level words ("Senior / Staff / ...")
    while len(parts) > 1 and not NOISE.sub("", parts[0]).strip(" ."):
        parts = parts[1:]
    if not parts:
        return ""
    t = parts[0]
    if len(parts) > 1 and RANK_FIRST.fullmatch(t):   # rank first, job second
        t = parts[1] + " " + t
    elif len(parts) > 1 and not JOB_NOUN.match(t) and JOB_NOUN.match(parts[1]):
        t = parts[1]                                 # brand/team first, job second
    words = t.split()
    last = words[-1].lower() if words else ""
    t = NOISE.sub(" ", " ".join(words[:-1])) + " " + (
        words[-1] if last in KEEP_LAST else NOISE.sub(" ", words[-1] if words else ""))
    t = re.sub(r"[^A-Za-z&+# ]", " ", t)             # keep letters (and C#, C++)
    t = re.sub(r"\s+", " ", t).strip().lower()
    return PLURAL.sub(r"\1", t)


def load_reference():
    """All O*NET titles with their occupation codes, one row per title."""
    occ = pd.read_csv(ONET / "occupation_data.csv")
    alt = pd.read_csv(ONET / "job_titles.csv")
    rep = pd.read_csv(ONET / "sample_of_reported_titles.csv")
    ref = pd.concat([
        occ.rename(columns={"Title": "ref_title"})[["O*NET-SOC Code", "ref_title"]]
           .assign(source="occupation"),
        alt.rename(columns={"Job Title": "ref_title"})[["O*NET-SOC Code", "ref_title"]]
           .assign(source="alternate"),
        alt.dropna(subset=["Short Title"])
           .rename(columns={"Short Title": "ref_title"})[["O*NET-SOC Code", "ref_title"]]
           .assign(source="alternate_short"),
        rep.rename(columns={"Reported Job Title": "ref_title"})[["O*NET-SOC Code", "ref_title"]]
           .assign(source="reported"),
    ], ignore_index=True)
    ref = ref.rename(columns={"O*NET-SOC Code": "onet_soc"})
    ref["clean"] = ref["ref_title"].map(clean_title)
    ref = ref[ref["clean"] != ""].drop_duplicates(["onet_soc", "clean"])
    # One-word reference titles that say nothing about the occupation
    # ("Owner" is listed only under Urologists, "Director" under Producers
    # and Directors) would otherwise attract every title containing them.
    ref = ref[~ref["clean"].str.replace(r"\b\w\b|&", "", regex=True)
                            .str.strip().isin(GENERIC)]
    titles = occ.set_index("O*NET-SOC Code")["Title"]
    return ref.reset_index(drop=True), titles


def load_overrides():
    """Manual fixes: regex on the raw title -> O*NET-SOC code."""
    if not OVERRIDES.exists():
        return []
    ov = pd.read_csv(OVERRIDES, comment="#")
    return [(re.compile(r.pattern, re.IGNORECASE), r.onet_soc) for r in ov.itertuples()]


class TitleMatcher:
    """Fit once on the O*NET reference titles, then classify any titles."""

    def __init__(self):
        ref, self.occ_titles = load_reference()
        # Sort reference titles by occupation so each occupation is one
        # contiguous block of columns (lets us take the max within blocks).
        self.ref = ref.sort_values("onet_soc", kind="stable").reset_index(drop=True)
        codes = self.ref["onet_soc"].to_numpy()
        self.starts = np.flatnonzero(np.r_[True, codes[1:] != codes[:-1]])
        self.occ = codes[self.starts]                     # one code per block
        self.overrides = load_overrides()
        # Two views of each title: whole words (and word pairs), and
        # 3-5 character fragments that tolerate spelling variants.
        self.word = TfidfVectorizer(analyzer="word", ngram_range=(1, 2), sublinear_tf=True)
        self.char = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)
        self.R = self._embed(self.ref["clean"], fit=True)
        # Official occupation titles, used only to break ties (below).
        self.O = self._embed(pd.Series([clean_title(self.occ_titles.get(c, ""))
                                        for c in self.occ]))

    def _embed(self, texts, fit=False):
        if fit:
            w, c = self.word.fit_transform(texts), self.char.fit_transform(texts)
        else:
            w, c = self.word.transform(texts), self.char.transform(texts)
        X = hstack([w, c]).tocsr().astype(np.float32)
        # re-normalize so the dot product is a cosine similarity in [0, 1]
        norms = np.sqrt(X.multiply(X).sum(axis=1)).A1
        norms[norms == 0] = 1
        return X.multiply(1 / norms[:, None]).tocsr()

    def classify(self, titles, batch=500):
        titles = pd.Series(pd.unique(pd.Series(titles).dropna().astype(str)))
        cleaned = titles.map(clean_title)
        occ_index = {c: k for k, c in enumerate(self.occ)}
        out = []
        for start in range(0, len(titles), batch):
            t_raw = titles.iloc[start:start + batch]
            t_clean = cleaned.iloc[start:start + batch]
            Q = self._embed(t_clean)
            S = (Q @ self.R.T).toarray()                       # title x reference title
            occ_max = np.maximum.reduceat(S, self.starts, axis=1)  # title x occupation
            # Many O*NET titles appear in several occupations ("Systems
            # Engineer" is listed under 12). Break such ties toward the
            # occupation whose OFFICIAL title is closest to the posting title.
            rank = occ_max + 0.05 * (Q @ self.O.T).toarray()
            for i, (raw, cl) in enumerate(zip(t_raw, t_clean)):
                method = "tfidf"
                k = int(rank[i].argmax())
                for pat, ov_code in self.overrides:            # overrides win
                    if pat.search(raw):
                        method, k = "override", occ_index.get(ov_code, -1)
                        code = ov_code
                        break
                else:
                    code = self.occ[k]
                if method == "override":                      # set by hand
                    score, margin = 1.0, np.nan
                else:
                    score = float(occ_max[i, k])
                    margin = score - float(np.delete(occ_max[i], k).max())
                # the reference title that produced the match
                if k >= 0:
                    lo = self.starts[k]
                    hi = self.starts[k + 1] if k + 1 < len(self.starts) else S.shape[1]
                    matched = self.ref.at[lo + int(S[i, lo:hi].argmax()), "ref_title"]
                else:
                    matched = ""
                out.append({
                    "title": raw, "title_clean": cl, "onet_soc": code,
                    "onet_title": self.occ_titles.get(code, ""),
                    "matched_ref": matched if method == "tfidf" else "",
                    "soc2": code[:2], "soc2_name": SOC2_NAMES.get(code[:2], ""),
                    "soc_score": round(score, 3), "soc_margin": round(margin, 3),
                    "soc_method": method,
                })
        return pd.DataFrame(out)


def main():
    pm = pd.read_csv(ROOT / "data" / "monthly" / "posting_months.csv",
                     usecols=["title"], keep_default_na=False)
    res = TitleMatcher().classify(pm["title"])
    res.to_csv(ROOT / "data" / "monthly" / "title_soc.csv", index=False)
    print(f"Classified {len(res):,} distinct titles")
    print(res["soc2_name"].value_counts().head(12).to_string())
    print(f"\nMedian score {res.soc_score.median():.2f}; "
          f"share with score < 0.5: {(res.soc_score < 0.5).mean():.1%}")


if __name__ == "__main__":
    main()
