"""
skills.py  --  Tag job postings with skills using a keyword dictionary.

WHAT THIS DOES
    1. Reads the skill dictionary config/skill_taxonomy.csv: one row per
       skill, with a regular-expression "pattern", the skill FAMILY it
       belongs to (Coding, Writing, Teaching and training, ...), and the
       O*NET 31.0 "Hot Technology" software names it covers.
       (Falls back to the older config/skills.csv if the taxonomy is absent.)
    2. Turns a posting's HTML into plain text, DROPPING boilerplate first:
       benefits, pay-range notices, equal-opportunity statements, privacy
       notices and "About <Company>" blurbs. Otherwise every posting at a
       company with a "mental health benefits" line would be tagged as a
       behavioral-health job.
       Company blurbs that have no heading are found by repetition: a long
       paragraph that appears in half or more of an employer's different
       job titles is dropped (common_blocks()).
    3. Returns the skills whose pattern appears in what is left.

HOW BOILERPLATE IS FOUND
    Job ads are written in sections under headings ("What you'll do",
    "Benefits", "About Anduril"). A heading is an <h1>-<h6> tag, or a short
    line that is entirely bold. Sections whose heading matches BOILER_HEAD
    are skipped. Any single paragraph matching BOILER_PARA (e.g. "equal
    opportunity employer", "salary range") is also skipped, wherever it is.

WHY A DICTIONARY (AND NOT AI / NLP)
    * Transparent: readers can open config/skill_taxonomy.csv and see exactly
      what counts as "Python" or "teaching".
    * Stable: the same text always gets the same tags, so month-to-month
      changes reflect the postings, not a changing model.
    * Free and fast.

STATA ANALOGY
    For each skill:  gen skill_python = regexm(description, "python")
    done once in Python so the raw text never has to be saved or shared.
"""

import csv
import html
import re
from html.parser import HTMLParser
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[1] / "config"
TAXONOMY_FILE = CONFIG / "skill_taxonomy.csv"
OLD_SKILLS_FILE = CONFIG / "skills.csv"

# Section headings whose content is boilerplate, not the job itself.
# "About the role" / "About the team" / "About you" are KEPT.
BOILER_HEAD = re.compile(
    r"^(?:about (?!(?:the|this) (?:role|team|job|position|opportunity)|you\b|the work)|"
    r"benefits|perks|what we offer|our (?:benefits|offer|values|mission|culture|commitment)|"
    r"why (?:join|work)|compensation|pay (?:range|transparency)|salary|equal|eeo|"
    r"diversity|privacy|accommodation|life at|working at|our company|the company|"
    r"who we are|how we work|total rewards|us salary)", re.IGNORECASE)

# Single paragraphs that are boilerplate wherever they appear.
BOILER_PARA = re.compile(
    r"equal (?:employment )?opportunity|regardless of (?:race|age|sex)|"
    r"reasonable accommodation|e-?verify|privacy (?:notice|policy)|applicant privacy|"
    r"base (?:salary|pay) range|salary range|pay range|401\(?k\)?|paid time off|"
    r"medical, dental|health insurance|parental leave|"
    r"we do not accept (?:unsolicited )?resumes|recruitment agenc", re.IGNORECASE)

BLOCK_TAGS = {"p", "li", "div", "br", "tr", "ul", "ol", "section",
              "h1", "h2", "h3", "h4", "h5", "h6"}


def load_skills(path=None):
    """Read the skill dictionary and pre-compile each regular expression.

    Returns a list of (skill_name, compiled_pattern) pairs.
    """
    if path is None:
        path = TAXONOMY_FILE if TAXONOMY_FILE.exists() else OLD_SKILLS_FILE
    skills = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            # case_sensitive = 1 for things like the language "R", where
            # ignoring case would match every stray letter r.
            flags = 0 if row["case_sensitive"].strip() == "1" else re.IGNORECASE
            skills.append((row["skill"], re.compile(row["pattern"], flags)))
    return skills


def load_families(path=TAXONOMY_FILE):
    """Return {skill_name: family} from the taxonomy ('' = no family)."""
    if not path.exists():
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        return {r["skill"]: r["family"] for r in csv.DictReader(f)}


class _Blocks(HTMLParser):
    """Split HTML into text blocks, noting which blocks are headings."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []            # list of (text, is_heading)
        self._text, self._bold, self._bold_depth, self._tag = [], [], 0, ""

    def flush(self):
        text = re.sub(r"\s+", " ", "".join(self._text)).strip()
        bold = re.sub(r"\s+", " ", "".join(self._bold)).strip()
        if text:
            is_head = (self._tag[:1] == "h" and self._tag[1:].isdigit()) or \
                      (len(text) < 80 and len(bold) >= len(text) - 2)
            self.blocks.append((text, is_head))
        self._text, self._bold = [], []

    def handle_starttag(self, tag, attrs):
        if tag in BLOCK_TAGS:
            self.flush()
            self._tag = tag
        if tag in ("strong", "b"):
            self._bold_depth += 1

    def handle_endtag(self, tag):
        if tag in ("strong", "b"):
            self._bold_depth = max(0, self._bold_depth - 1)
        if tag in BLOCK_TAGS:
            self.flush()
            self._tag = ""

    def handle_data(self, data):
        self._text.append(data)
        if self._bold_depth:
            self._bold.append(data)


def job_blocks(raw_html, heading=""):
    """Paragraphs and list items of a job ad, boilerplate sections removed.

    raw_html : the description as HTML (Greenhouse double-escapes it; handled).
    heading  : an outside heading for the whole block (Lever list titles).
    Returns a list of text blocks.
    """
    if not raw_html:
        return []
    if heading and BOILER_HEAD.match(heading.strip()):
        return []
    text = html.unescape(raw_html)
    if "<" not in text and "&lt;" in raw_html:   # was escaped twice
        text = html.unescape(text)
    if "<" not in text:                          # plain text: no sections to read
        text = re.sub(r"\s+", " ", text).strip()
        return [] if BOILER_PARA.search(text) else [text]
    parser = _Blocks()
    parser.feed(text)
    parser.close()
    parser.flush()
    keep, skipping = [], False
    for block, is_head in parser.blocks:
        if is_head:
            skipping = bool(BOILER_HEAD.match(re.sub(r"^[^A-Za-z]+", "", block)))
            if not skipping:
                keep.append(block)      # a heading can itself name a skill
            continue
        if skipping or BOILER_PARA.search(block):
            continue
        keep.append(block)
    return keep


def job_text(raw_html, heading=""):
    """job_blocks() joined into one string."""
    return " ".join(job_blocks(raw_html, heading))


def _norm(block):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z ]", "", block.lower())).strip()


def common_blocks(postings, min_words=30, share=0.5, min_titles=4):
    """Find an employer's repeated company blurbs that carry no heading.

    postings : list of (title, blocks) for ONE employer's postings.
    A long paragraph (min_words+ words) that appears in at least `share` of
    the employer's DIFFERENT job titles is a company blurb ("Anduril is a
    defense technology company..."), not a description of any one job.
    Counting distinct titles (not postings) keeps real requirements of a
    job advertised in many cities, e.g. a restaurant's food-safety line.
    Returns a set of normalized paragraphs to drop.
    """
    titles = {_norm(t) for t, _ in postings}
    if len(titles) < min_titles:
        return set()
    seen = {}
    for title, blocks in postings:
        for b in {_norm(b) for b in blocks if len(b.split()) >= min_words}:
            seen.setdefault(b, set()).add(_norm(title))
    return {b for b, ts in seen.items() if len(ts) / len(titles) >= share}


def drop_common(blocks, common):
    """Join a posting's blocks into text, leaving out the company blurbs."""
    return " ".join(b for b in blocks if _norm(b) not in common)


def html_to_text(raw_html):
    """Turn a job description written in HTML into plain text (everything)."""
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
