import re
from difflib import SequenceMatcher

STREET_ABBR = {
    "street": "st", "str": "st", "avenue": "ave", "av": "ave", "road": "rd", "drive": "dr",
    "boulevard": "blvd", "lane": "ln", "court": "ct", "place": "pl", "parkway": "pkwy",
    "highway": "hwy", "circle": "cir", "terrace": "ter", "trail": "trl", "way": "way",
    "north": "n", "south": "s", "east": "e", "west": "w",
    "northeast": "ne", "northwest": "nw", "southeast": "se", "southwest": "sw",
    "suite": "ste", "route": "rte", "pike": "pike", "square": "sq",
}
NAME_NOISE = {"the", "of", "at", "and", "llc", "inc", "senior", "living", "community", "communities",
              "center", "centre", "healthcare", "health", "care"}
CORP_SUFFIX = re.compile(r"\b(llc|inc|corp|corporation|corporate|office|hq|headquarters|co|parent|account)\b")


def _clean(s):
    s = (s or "").lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9 ]+", " ", s)


def norm_text(s):
    return " ".join(_clean(s).split())


def norm_street(s):
    toks = _clean(s).split()
    toks = [STREET_ABBR.get(t, t) for t in toks]
    # drop unit designators that often differ ("ste 100", "unit b", "#2")
    out = []
    skip = False
    for t in toks:
        if skip:
            skip = False
            continue
        if t in ("ste", "unit", "apt", "bldg"):
            skip = True
            continue
        out.append(t)
    return " ".join(out)


def street_number(s):
    m = re.match(r"\s*(\d+)", s or "")
    return m.group(1) if m else None


def zip5(z):
    m = re.search(r"\d{5}", str(z or ""))
    return m.group(0) if m else None


def digits(p):
    d = re.sub(r"\D", "", str(p or ""))
    return d[-10:] if len(d) >= 10 else (d or None)


def name_core(s):
    """Name with brand/filler words removed, for fuzzy comparison."""
    return " ".join(t for t in norm_text(s).split() if t not in NAME_NOISE and t != "bellhaven")


def similarity(a, b):
    a, b = name_core(a), name_core(b)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def token_jaccard(a, b):
    x, y = set(a.split()), set(b.split())
    return len(x & y) / len(x | y) if x and y else 0.0


def is_bellhaven_corporate_name(name):
    n = " ".join(CORP_SUFFIX.sub(" ", norm_text(name)).split())
    return n in ("bellhaven senior living", "bellhaven", "bellhaven senior living group")


def care_set(v):
    if v is None:
        return set()
    if isinstance(v, str):
        v = re.split(r"[,;|/]", v)
    return {norm_text(x) for x in v if norm_text(x)}
