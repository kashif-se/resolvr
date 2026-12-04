"""Name keys and URL canonicalisation, shared by every stage and by the evaluator."""
from __future__ import annotations

import re
import unicodedata
from urllib.parse import unquote, urlparse

from unidecode import unidecode

ORG_FIELDS = ["domain", "linkedin", "crunchbase", "x"]
PEOPLE_FIELDS = ["linkedin", "crunchbase", "x"]

# Legal forms and fillers that never tell two organizations apart.
LEGAL_FORMS = {
    "llc", "ltd", "limited", "inc", "incorporated", "corp", "corporation", "co", "company", "gmbh", "ag", "sa",
    "sas", "sarl", "srl", "spa", "bv", "nv", "plc", "lp", "llp", "pte", "pty", "oy", "oyj", "ab", "as", "asa",
    "aps", "kg", "se", "kk", "sl", "group", "holding", "holdings",
}
TLD_TAIL = re.compile(r"\.(io|ai|com|co|vc|app|xyz|gg|net|org|tech|so|dev)$")


def link_fields(kind: str) -> list[str]:
    return ORG_FIELDS if kind == "organizations" else PEOPLE_FIELDS


def fold(s: str) -> str:
    """Lowercase ASCII: 'Ørsted' -> 'orsted'."""
    return unidecode(unicodedata.normalize("NFKC", s or "")).lower().strip()


def org_key(name: str) -> str:
    """Comparable organization name: folded, punctuation and a leading 'the' dropped, legal forms stripped."""
    s = TLD_TAIL.sub("", fold(name)).replace("/", "")  # "A/S" -> "as", a legal form
    s = re.sub(r"[^a-z0-9& ]+", " ", s)
    toks = s.split()
    if len(toks) > 1 and toks[0] == "the":
        toks = toks[1:]
    while len(toks) > 1 and toks[-1] in LEGAL_FORMS:
        toks.pop()
    return " ".join(toks)


def person_key(name: str) -> str:
    """Comparable person name: folded, dots dropped ('J.D. Smith' -> 'jd smith')."""
    s = fold(name).replace(".", "")
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", s).split())


def name_key(kind: str, name: str) -> str:
    return org_key(name) if kind == "organizations" else person_key(name)


# ------------------------------------------------------------------ URLs

def host(url: str) -> str:
    try:
        h = urlparse(url if "://" in url else "https://" + url).hostname or ""
    except ValueError:
        return ""
    return h.lower().removeprefix("www.")


# Hosts that are never an organization's own website.
NOT_A_WEBSITE = ("linkedin.com", "crunchbase.com", "twitter.com", "x.com", "facebook.com", "instagram.com",
                 "youtube.com", "wikipedia.org", "wikidata.org", "bloomberg.com", "pitchbook.com", "github.com",
                 "medium.com", "tiktok.com", "google.com", "glassdoor.com", "zoominfo.com", "techcrunch.com",
                 "reuters.com", "forbes.com", "apple.com", "craft.co", "cbinsights.com", "dnb.com", "archive.org")


def canon_domain(url: str) -> str:
    """'https://www.acme.io/about' -> 'acme.io'. Social and news hosts give ''."""
    h = host(url)
    if "." not in h or any(h == s or h.endswith("." + s) for s in NOT_A_WEBSITE):
        return ""
    return h


# Second-level suffixes where the registrable domain has three labels (acme.co.uk).
TWO_PART_SUFFIXES = {"co.uk", "org.uk", "ac.uk", "com.au", "co.jp", "co.nz", "co.za", "com.br", "co.in", "com.cn",
                     "co.kr", "com.sg", "com.mx", "com.tr", "go.jp", "ne.jp", "or.jp"}


def base_domain(domain: str) -> str:
    """'careers.oatly.com' -> 'oatly.com'; 'shop.acme.co.uk' -> 'acme.co.uk'."""
    parts = domain.split(".")
    n = 3 if ".".join(parts[-2:]) in TWO_PART_SUFFIXES else 2
    return ".".join(parts[-n:])


_LI_ORG = re.compile(r"linkedin\.com/(?:company|school|showcase)/([^/?#\s]+)", re.I)
_LI_IN = re.compile(r"linkedin\.com/in/([^/?#\s]+)", re.I)
_CB = re.compile(r"crunchbase\.com/(organization|person)/([^/?#\s]+)", re.I)
_X = re.compile(r"(?:^|//|\.)(?:x|twitter)\.com/(?:#!/)?([A-Za-z0-9_]{1,15})(?:[/?#]|$)", re.I)
X_RESERVED = {"home", "share", "intent", "search", "hashtag", "i", "explore", "login", "signup", "settings",
              "messages", "notifications", "tos", "privacy", "status", "about", "jobs", "compose"}


def canon(field: str, url: str, kind: str) -> str:
    """The URL in the database's own canonical form for that field, or '' if it is not such a page."""
    url = url or ""
    if field == "domain":
        return canon_domain(url)
    if field == "linkedin":
        m = (_LI_ORG if kind == "organizations" else _LI_IN).search(url)
        path = "company" if kind == "organizations" else "in"
        return f"https://www.linkedin.com/{path}/{unquote(m.group(1))}" if m else ""
    if field == "crunchbase":
        m = _CB.search(url)
        want = "organization" if kind == "organizations" else "person"
        return f"https://www.crunchbase.com/{want}/{unquote(m.group(2))}" if m and m.group(1).lower() == want else ""
    if field == "x":
        m = _X.search(url)
        return f"https://x.com/{m.group(1)}" if m and m.group(1).lower() not in X_RESERVED else ""
    raise ValueError(f"unknown link field {field!r}")


def link_id(url: str) -> str:
    """Comparison form for links: no scheme, www, query or trailing slash, lowercase, twitter.com -> x.com."""
    v = unicodedata.normalize("NFC", unquote((url or "").strip())).lower()
    v = re.sub(r"^[a-z][a-z0-9+.-]*://", "", v)
    v = re.split(r"[?#]", v)[0]
    v = re.sub(r"^(www\.|[a-z]{2}\.(?=linkedin\.com))", "", v)
    v = re.sub(r"^(mobile\.)?twitter\.com/", "x.com/", v)
    return v.rstrip("/")
