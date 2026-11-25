import re

from app.services.intent_parser import plain

CAPABILITIES = {
    "raw_fish": (r"\b(sashimi|raw fish|raw seafood)\b",),
    "eat": (r"\b(lunch|dinner|meal|food tasting|eat|dine|dining|enjoy.{1,25}seafood)\b",),
    "fish": (r"\b(fishing|fish with.{1,20}rod|cast.{1,12}line|catch.{1,12}fish)\b",),
    "paddle": (r"\b(kayak\w*|paddle\w*|stand.up paddle|sup)\b",),
    "boat": (r"\b(boat ride|boat trip|canoe|speedboat|cruise|kayak\w*)\b",),
    "market": (r"\b(market visit|visit.{1,24}market|explore.{1,24}market|walk.{1,24}market)\b",),
    "shop": (r"\b(shop(ping)?|buy|purchase|choose.{1,24}seafood|select.{1,20}seafood)\b",),
    "swim": (r"\b(swim\w*|bathing|water park)\b",),
    "cable_car": (r"\b(cable car|cable system|gondola)\b",),
    "zipline": (r"\b(zip ?lin\w*)\b",),
    "slide": (r"\b(water slides?|ultimate slide|waterslides?)\b",),
    "games": (r"\b(games|rides|amusement|entertainment area)\b",),
    "show": (r"\b(show|water show|performance|fountain show)\b",),
    "drink": (r"\b(beverage|drink|coffee|tea|water bottle)\b",),
}
ACTIVITY_RULES = (
    ("raw_fish", r"\b((?:an|thuong thuc|nem).{0,30}(?:ca song|hai san song)|sashimi)\b"),
    ("fish", r"\b(cau ca|tha cau|danh bat ca)\b"),
    ("paddle", r"\b(cheo|kayak|sup)\b"),
    ("market", r"\b(di cho|tham quan cho|ghe cho|kham pha cho)\b"),
    ("shop", r"\b(mua|chon hang|chon hai san)\b"),
    ("drink", r"\b(uong|nuoc giai khat|ca phe)\b"),
    ("eat", r"\b(an|thuong thuc|bua|am thuc)\b"),
    ("boat", r"\b(thuyen|cano|tau thuy)\b"),
    ("swim", r"\b(tam bien|boi|ho boi)\b"),
    ("cable_car", r"\b(cap treo)\b"),
    ("zipline", r"\b(zipline|du day)\b"),
    ("slide", r"\b(mang truot|truot nuoc|cau truot)\b"),
    ("games", r"\b(tro choi|vui choi|cong vien)\b"),
    ("show", r"\b(nhac nuoc|bieu dien|trinh dien)\b"),
)
ONBOARD = r"\b(on board|onboard|aboard|on the (?:boat|vessel|yacht))\b"
AT_MARKET = r"\b(at|inside|within|in)\s+(?:the\s+)?(?:[a-z-]+\s+){0,4}market\b"
NEGATIVE = r"\b(not included|not provided|excluded|own expense|optional add.on|extra charge|bring your own)\b"


def action_kind(activity):
    name = plain(activity.name)
    return next((kind for kind, pattern in ACTIVITY_RULES if re.search(pattern, name)), None)


def viator_term(group, dna):
    context = plain(group.context + " " + group.title)
    if re.search(r"\b(cho|market)\b", context):
        return "seafood market" if "hai san" in context else "local market"
    kinds = {action_kind(dna.activities[index]) for index in group.activityIndices}
    if "fish" in kinds or "raw_fish" in kinds:
        return "fishing"
    if "paddle" in kinds:
        return "kayak"
    if "boat" in kinds:
        return "boat tour"
    if kinds & {"cable_car", "zipline", "slide", "games", "show"}:
        return "theme park"
    return group.title


def location_ref(row):
    return (row.get("location") or {}).get("ref")


def match_package(detail, group, dna, wishes=""):
    logistics = detail.get("logistics") or {}
    starts = {location_ref(item) for item in logistics.get("start") or []} - {None}
    ends = {location_ref(item) for item in logistics.get("end") or []} - {None}
    meeting = next(iter(starts)) if len(starts) == 1 and starts == ends else None
    itinerary = detail.get("itinerary") or {}
    visits = [item for item in itinerary.get("itineraryItems") or []
              if not item.get("passByWithoutStopping") and item.get("admissionIncluded") == "YES"]
    refs = {location_ref(item.get("pointOfInterestLocation") or {}) for item in visits}
    same_venue = bool(meeting and visits and refs == {meeting})
    texts = [row.get("otherDescription", "") for row in detail.get("inclusions") or []]
    texts.extend(item.get("description", "") for item in visits)
    sentences = [plain(sentence) for text in texts if isinstance(text, str)
                 for sentence in re.split(r"(?<=[.!?])\s+|[\n;]+", text)]
    sentences = [sentence for sentence in sentences if not re.search(NEGATIVE, sentence)]
    context = plain(group.context + " " + group.title)
    onboard = group.scope == "same_service" and bool(re.search(r"\b(thuyen|cano|tau|bien|boat)\b", context))
    wanted = plain(wishes)
    explicit_meal = onboard and bool(re.search(r"\b(?:an|thuong thuc).{0,40}tren (?:thuyen|tau|cano|ca no)\b", wanted))
    explicit_raw = explicit_meal and bool(re.search(ACTIVITY_RULES[0][1], wanted))
    market = group.scope == "same_venue" and bool(re.search(r"\b(cho|market)\b", context))
    matched = []
    for index in group.activityIndices:
        kind = action_kind(dna.activities[index])
        if kind is None:
            continue
        candidates = sentences
        if onboard and kind in {"eat", "raw_fish", "drink"}:
            candidates = [text for text in candidates if re.search(ONBOARD, text)]
        if market and kind in {"shop", "eat", "raw_fish", "drink"}:
            candidates = [text for text in candidates if re.search(AT_MARKET, text)]
        if any(re.search(CAPABILITIES[kind][0], sentence) for sentence in candidates):
            matched.append(index)
    all_required = set(group.requiredIndices) <= set(matched)
    if explicit_meal:
        meal = "raw_fish" if explicit_raw else "eat"
        all_required &= any(re.search(ONBOARD, text) and re.search(CAPABILITIES[meal][0], text) for text in sentences)
    verified = group.status == "confirmed" and all_required and (group.scope == "same_service" or same_venue)
    return matched, verified, meeting
