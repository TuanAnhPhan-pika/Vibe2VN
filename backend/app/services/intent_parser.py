import re
import unicodedata


def plain(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c)).replace("đ", "d")


def parse_wishes(prefs):
    """Explicitly limited rules; preserve unresolved hard names for provider resolution."""
    text = plain(prefs.wishes)
    tags = []
    for words, tag in [(('bien', 'hoang hon'), 'sea'), (('ca phe', 'cafe'), 'cafe'), (('thien nhien', 'cay xanh'), 'nature'), (('yen tinh', 'tranh dong'), 'quiet'), (('an uong', 'do an'), 'food')]:
        if any(word in text for word in words):
            tags.append(tag)
    must, avoid = list(prefs.mustVisit), list(prefs.avoid)
    # Semicolon/newline-delimited clauses allow predictable, inspectable hard constraints.
    for clause in re.split(r"[;\n]", prefs.wishes):
        match = re.match(r"\s*(?:nhất định ghé|bắt buộc ghé|không đến|tránh địa điểm)\s+(.+)", clause, re.I)
        if match:
            target = avoid if plain(clause).lstrip().startswith(('khong den', 'tranh dia diem')) else must
            if match.group(1).strip() not in target:
                target.append(match.group(1).strip())
    return tags, must, avoid
