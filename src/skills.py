"""
skills.py  --  Tag job postings with skills using a simple keyword dictionary.

WHAT THIS DOES
    Reads config/skills.csv (one row per skill, with a regular-expression
    "pattern") and, for any block of posting text, returns the list of skills
    whose pattern appears in that text.

WHY A DICTIONARY (AND NOT AI / NLP) TO START
    * It is transparent: readers of the blog can see exactly what counts as
      "Python" or "generative AI" by opening config/skills.csv.
    * It is stable over time: the same text always gets the same tags, so
      month-to-month changes reflect the postings, not a changing model.
    * It is free and fast.
    Later, you can map skills to a public taxonomy (O*NET or the Lightcast
    Open Skills list) by adding a column to config/skills.csv.

STATA ANALOGY
    This is the same idea as running, for each skill,
        gen skill_python = regexm(lower(description), "python")
    but done once in Python so the raw text never has to be saved or shared.
"""

import csv
import html
import re
from pathlib import Path

# Location of the dictionary, relative to the repository root.
SKILLS_FILE = Path(__file__).resolve().parents[1] / "config" / "skills.csv"


def load_skills(path=SKILLS_FILE):
    """Read the skills dictionary and pre-compile each regular expression.

    Returns a list of (skill_name, compiled_pattern) pairs.
    Compiling once up front is much faster than re-reading the pattern for
    every one of thousands of postings.
    """
    skills = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            # case_sensitive = 1 is used for things like the language "R",
            # where lower-casing would match every stray letter r.
            flags = 0 if row["case_sensitive"].strip() == "1" else re.IGNORECASE
            skills.append((row["skill"], re.compile(row["pattern"], flags)))
    return skills


def html_to_text(raw_html):
    """Turn a job description written in HTML into plain text.

    Greenhouse sends HTML that is itself escaped (&lt;p&gt; instead of <p>),
    so we unescape first, then strip the tags, then collapse extra spaces.
    """
    if not raw_html:
        return ""
    text = html.unescape(html.unescape(raw_html))   # undo double escaping
    text = re.sub(r"<[^>]+>", " ", text)           # drop HTML tags
    return re.sub(r"\s+", " ", text).strip()        # tidy whitespace


def tag_skills(text, skills):
    """Return the skills (as a list of names) whose pattern appears in text."""
    if not text:
        return []
    return [name for name, pattern in skills if pattern.search(text)]
