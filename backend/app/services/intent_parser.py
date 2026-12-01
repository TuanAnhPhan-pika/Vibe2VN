import re
import unicodedata
from dataclasses import dataclass

from app.schemas import Preferences


@dataclass
class TripIntent:
    soft_tags: list[str]
    must_visit: list[str]
    avoid: list[str]


def plain(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c)).replace("đ", "d")


_NEGATED_CLAUSE_RE = re.compile(
    r"\b(?:khong|ko|k|khoi|dung|ne|tranh|kieng|di ung|bo qua|bo|ghet|chan)\s+"
    r"(?:can\s+)?(?:(?:xep|chon|di|ghe|an|uong)\s+)*[^,;.\n]{1,40}"
)


def strip_negated_clauses(text: str) -> str:
    """Remove negated preference clauses from normalized (plain) text before soft-tag extraction."""
    return _NEGATED_CLAUSE_RE.sub(" ", text)


def parse_wishes(prefs: Preferences) -> TripIntent:
    """B. Extract preferences and unresolved place names from the user's wishes."""
    text = strip_negated_clauses(plain(prefs.wishes))
    tags = []
    for words, tag in [
        (('bien', 'hoang hon'), 'sea'),
        (('ca phe', 'cafe'), 'cafe'),
        (('thien nhien', 'cay xanh'), 'nature'),
        (('yen tinh', 'tranh dong'), 'quiet'),
        (('an uong', 'do an'), 'food'),
        (('hai san',), 'seafood'),
        (('cho hai san', 'di cho'), 'market'),
        (('mua sam', 'dac san'), 'shopping'),
        (('nhac song', 'acoustic', 'am nhac'), 'music'),
        (('nghi duong', 'resort', 'homestay'), 'stay'),
        (('thu gian', 'chill'), 'relax'),
        (('kham pha', 'tham quan'), 'explore'),
        (('dia phuong', 'ban dia'), 'local'),
        (('check in', 'canh dep', 'song ao'), 'aesthetic'),
        (('cheo thuyen', 'kayak', 'di thuyen'), 'boat'),
    ]:
        if any(word in text for word in words):
            tags.append(tag)
    dietary_set = {plain(d) for d in (prefs.dietaryConstraints or [])}
    avoid_set = {plain(a) for a in (prefs.avoid or [])}
    if "no_seafood" in dietary_set or any("hai san" in x for x in (*dietary_set, *avoid_set)):
        tags = [t for t in tags if t != "seafood"]
    must, avoid = list(prefs.mustVisit), list(prefs.avoid)
    # Semicolon/newline-delimited clauses allow predictable, inspectable hard constraints.
    for clause in re.split(r"[;\n]", prefs.wishes):
        match = re.match(r"\s*(?:nhất định ghé|bắt buộc ghé|không đến|tránh địa điểm)\s+(.+)", clause, re.I)
        if match:
            target = avoid if plain(clause).lstrip().startswith(('khong den', 'tranh dia diem')) else must
            if match.group(1).strip() not in target:
                target.append(match.group(1).strip())
    return TripIntent(soft_tags=tags, must_visit=must, avoid=avoid)
