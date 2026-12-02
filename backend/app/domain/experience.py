from dataclasses import dataclass, field
from functools import lru_cache
import json
from pathlib import Path
import re

from app.services.intent_parser import plain, strip_negated_clauses

_TAXONOMY_PATH = Path(__file__).resolve().with_name("experience_taxonomy.json")


@lru_cache(maxsize=1)
def load_taxonomy() -> dict:
    return json.loads(_TAXONOMY_PATH.read_text(encoding="utf-8"))


def _compile_pattern(keywords: list[str]) -> tuple[re.Pattern | None, re.Pattern | None]:
    ascii_kws = [re.escape(kw.lower()) for kw in keywords if kw and kw.isascii()]
    diacritic_kws = [re.escape(kw.lower()) for kw in keywords if kw and not kw.isascii()]
    ascii_pat = re.compile(r"\b(?:" + "|".join(ascii_kws) + r")\b") if ascii_kws else None
    diacritic_pat = re.compile(r"\b(?:" + "|".join(diacritic_kws) + r")\b") if diacritic_kws else None
    return ascii_pat, diacritic_pat


def _pattern_matches(pats: tuple[re.Pattern | None, re.Pattern | None], plain_text: str, raw_lower: str) -> bool:
    ascii_pat, diacritic_pat = pats
    return bool((ascii_pat and ascii_pat.search(plain_text)) or (diacritic_pat and diacritic_pat.search(raw_lower)))


@lru_cache(maxsize=1)
def _compiled_index() -> dict:
    data = load_taxonomy()
    sub_patterns = {
        key: _compile_pattern(spec.get("keywords", [key]))
        for key, spec in data["subcategories"].items()
    }
    facet_patterns = {
        group: {
            tag: _compile_pattern(spec.get("keywords", [tag]))
            for tag, spec in tags.items()
        }
        for group, tags in data["facets"].items()
    }
    compatible = set()
    for a, b in data.get("compatible_domains", []):
        compatible.add((a, b))
        compatible.add((b, a))
    adjacent = tuple(set(group) for group in data.get("adjacent_subcategories", []))
    domain_default_sub: dict[str, str] = {}
    for sub_key, spec in data["subcategories"].items():
        domain_default_sub.setdefault(spec["category"], sub_key)
    return {
        "data": data,
        "sub_patterns": sub_patterns,
        "facet_patterns": facet_patterns,
        "compatible": compatible,
        "adjacent": adjacent,
        "domain_default_sub": domain_default_sub,
    }


def activity_kind(activity):
    """Select the venue a visitor needs for the action shown in the video."""
    raw_name = activity.name.lower()
    name = plain(activity.name)
    features = plain(" ".join(activity.features))
    if re.search(r"\b(tại chợ|đi chợ|dạo chợ|khám phá chợ|tham quan chợ|ghé chợ|chợ)\b", raw_name) or re.search(
        r"\b(cho hai san|cho dem|cho truyen thong|cho noi|night market)\b", name,
    ):
        return "market"
    if re.search(r"\b(thuyen|tau thuy|lan cano|ca no|lang noi)\b", name) or re.search(
        r"\b(tren thuyen|tren tau thuy|tren cano|tren ca no)\b", features,
    ):
        return "boat"
    if name.startswith(("di chuyen ", "lai xe ", "chay xe ", "quay ve ", "thue xe ", "ra san bay", "len may bay", "di tau cao toc")):
        return "transit"
    if re.search(
        r"\b(cua hang tien loi|tien loi|tap hoa|tiem tap hoa|cay xang|do xang|tram dung|atm|rut tien|hieu thuoc|nha thuoc|circle k|familymart|gs25|7 eleven|ministop|tai phong khach san|trong phong khach san|nhan phong|check in khach san|check in resort|nghi ngoi tai khach san|tau cao toc)\b",
        name,
    ):
        return "transit"
    if re.search(r"\b(tam bien|boi bien|dao bien|dao bai bien|bai bien|bai tam|di dao tren bai bien|ngam bien|jet ?ski|mo to nuoc|luot song)\b", name):
        return "beach"
    if re.search(r"\b(sieu thi|mua sam|do luu niem|mua qua|mua hai san tuoi)\b", name):
        return "shopping"
    if re.search(r"\b(hai san|an oc|an tom|an cua|an muc|thuong thuc oc|thuong thuc tom|thuong thuc cua)\b", name):
        return "seafood"
    if re.search(r"\b(ca phe|cafe|coffee|tra sua|bingsu|dessert|tiem banh|banh kem|banh ngot)\b", name):
        return "cafe"
    if re.search(r"\b(an |thuong thuc |bua )(mi|pho|bun|com|hu tieu|banh canh|chao|lau|nuong|dimsum|banh mi|ga ran)\b", name) or re.search(r"\b(nha hang|quan an|mon an|an uong|am thuc|bua an|bua trua|bua toi|an toi|an sang|chon mon|mua com)\b", name):
        return "restaurant"
    if "cafe" in activity.tags and "food" not in activity.tags:
        return "cafe"
    if "food" in activity.tags:
        return "restaurant"
    return None


NON_TOURIST_CATEGORIES = (
    "commercial.florist", "commercial.chemist", "commercial.medical",
    "commercial.vehicle", "commercial.pet", "commercial.gas", "commercial.agrarian",
    "commercial.houseware_and_hardware", "commercial.elektronics",
    "commercial.convenience", "commercial.discount_store", "commercial.department_store",
    "accommodation", "service.", "office.", "healthcare.", "education.",
)
NON_TOURIST_NAMES = (
    "cua hang hoa", "shop hoa", "tiem hoa", "hoa tuoi", "dien hoa",
    "nha thuoc", "hieu thuoc", "phong nam duoc", "nam duoc", "dong y", "duoc pham", "phong kham", "nha khoa", "tram y te", "co so y te",
    "cay xang", "vat lieu xay dung", "sua xe", "rua xe", "cam do",
    "tap hoa", "bach hoa", "cua hang tien loi", "cong ty", "tnhh", "doanh nghiep",
    "van phong", "chi nhanh", "nha nghi", "khach san", "buu dien", "ngan hang", "benh vien", "truong hoc",
)


_SOUVENIR_NAME_RE = re.compile(
    r"\b(cua hang dac san|mua sam dac san|dac san ngon la|dac san da lat|qua luu niem|qua tang|sieu thi dac san|dalavi|huong da|trung tam mua sam|shop qua|cua hang qua)\b"
)
_FOOD_NAME_RE = re.compile(
    r"\b(quan|nha hang|com|pho|bun|lau|nuong|banh|nem|oc|hai san|ga|vit|bo|chao|mi|hu tieu|bep|tiem an|am thuc)\b"
)
_CAFE_NAME_RE = re.compile(r"\b(ca phe|cafe|coffee|tra sua|tiem banh|bakery)\b")
_BEACH_NAME_RE = re.compile(
    r"\b(bai bien|bai tam|beach|bai truong|bai sao|bai dai|bai khem|bai ong lang|bai cat vang|bai non nuoc|bai my khe)\b"
)
_TEMPLE_NAME_RE = re.compile(r"\b(chua|thien vien|den tho|nha tho|pagoda|temple)\b")
_PARK_NAME_RE = re.compile(r"\b(cong vien|park)\b")
_AMUSEMENT_PARK_RE = re.compile(r"\b(cong vien nuoc|cong vien giai tri|cong vien chu de|water park|theme park)\b")
_BRAND_BRANCH_RE = re.compile(r"\s*(?:-|–|\||\(|\bchi nhanh\b|\bco so\b|\bcn\b|\bcs\b).*$")


def brand_key(name: str) -> str:
    """Normalize a place name to its core brand stem to deduplicate multi-branch chains."""
    stem = _BRAND_BRANCH_RE.sub("", plain(name)).strip()
    stem = re.sub(r"^(?:doi dien diem du lich|diem tham quan du lich|diem du lich|cong)\s+", "", stem).strip()
    stem = re.sub(r"\bbai tam bien\b", "bai bien", stem)
    stem = re.sub(r"\bbai tam\b", "bai bien", stem)
    return " ".join(stem.split()[:4])


def is_temple_place(place) -> bool:
    return bool(_TEMPLE_NAME_RE.search(plain(place.name))) or place.category.lower() in {"place_of_worship", "religion.place_of_worship"}


_NIGHTLIFE_NAME_RE = re.compile(
    r"\b(cocktail|lounge|beer club|nightclub|night club|pub|bar|nobar|speakeasy|acoustic bar)\b"
)


def venue_kind(place):
    category = place.category.lower()
    name_plain = plain(place.name)
    if category.startswith(NON_TOURIST_CATEGORIES) or any(term in name_plain for term in NON_TOURIST_NAMES):
        return None
    if _SOUVENIR_NAME_RE.search(name_plain) or ("dac san" in name_plain and not _FOOD_NAME_RE.search(name_plain)):
        return "shopping"
    tags = set(place.tags)
    ai_kind = getattr(place, "aiVenueKind", None)
    if ai_kind == "restaurant":
        return "seafood" if "seafood" in tags else "restaurant"
    if ai_kind in {"cafe", "park", "market", "shopping", "beach", "nightlife"}:
        return ai_kind
    if ai_kind == "attraction":
        return "nightlife" if _NIGHTLIFE_NAME_RE.search(name_plain) else None
    if (
        category in {"bar", "pub", "nightclub", "catering.bar", "catering.pub"}
        or bool({"nightlife", "bar"} & tags)
        or _NIGHTLIFE_NAME_RE.search(name_plain)
    ):
        return "nightlife"
    if _CAFE_NAME_RE.search(name_plain) and not re.search(r"\b(hai san|nha hang|quan an|lau|nuong|com )\b", name_plain):
        return "cafe"
    if _BEACH_NAME_RE.search(name_plain):
        return "beach"
    for kind in ("market", "seafood", "shopping", "beach"):
        if kind in tags:
            return kind
    if category in {"beach", "seafood_restaurant"}:
        return "beach" if category == "beach" else "seafood"
    if category in {"cafe", "coffee_shop"} or "cafe" in tags:
        return "cafe"
    if (category in {"park", "leisure.park"} or _PARK_NAME_RE.search(name_plain)) and not _AMUSEMENT_PARK_RE.search(name_plain):
        return "park"
    if category in {"commercial.supermarket", "commercial.gift_and_souvenir", "commercial.shopping_mall", "commercial.food_and_drink.seafood", "store", "supermarket", "shopping_mall"}:
        return "shopping"
    if category.startswith(("catering.restaurant", "restaurant")) or "food" in tags:
        return "restaurant"
    return None


_NON_FOOD_PHO_RE = re.compile(r"\b(pho co|pho di bo|pho dem|pho tay|thanh pho|khu pho)\b")
DISH_FAMILY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("pho", re.compile(r"\bpho\b")),
    ("bun_cha_ca", re.compile(r"\b(bun cha ca|bun ca)\b")),
    ("bun", re.compile(r"\bbun\b")),
    ("banh_mi", re.compile(r"\bbanh mi\b")),
    ("banh_cuon", re.compile(r"\b(banh cuon|banh uot|banh beo|banh xeo|banh can|banh khot|banh canh)\b")),
    ("hu_tieu_mi", re.compile(r"\b(hu tieu|mi quang|my quang|cao lau|mi van than)\b")),
    ("com", re.compile(r"\b(com tam|com ga|com nieu|com suon|com hen|com binh dan|com gia dinh)\b")),
    ("chao_xoi", re.compile(r"\b(chao|xoi)\b")),
    ("lau", re.compile(r"\blau\b")),
    ("nuong_bbq", re.compile(r"\b(nuong|bbq)\b")),
    ("hai_san", re.compile(r"\b(hai san|seafood|oc|cua|ghe)\b")),
    ("dimsum", re.compile(r"\b(dimsum|dim sum|ha cao)\b")),
)
_CORE_DISH_CAFE_GUARD_RE = re.compile(
    r"\b(bun|pho|mi quang|my quang|cao lau|hu tieu|banh canh|banh khot|banh xeo|com tam)\b"
)


def dish_family(place) -> str | None:
    kind = venue_kind(place)
    cleaned = _NON_FOOD_PHO_RE.sub(" ", plain(getattr(place, "name", "") or ""))
    if kind not in {"restaurant", "seafood", None}:
        if not (kind == "cafe" and _CORE_DISH_CAFE_GUARD_RE.search(cleaned)):
            return None
    for family, pattern in DISH_FAMILY_PATTERNS:
        if pattern.search(cleaned):
            return family
    return None


def user_requested_dish(family: str, wishes_plain: str) -> bool:
    if not family or not wishes_plain:
        return False
    positive = _NON_FOOD_PHO_RE.sub(" ", strip_negated_clauses(wishes_plain))
    for key, pattern in DISH_FAMILY_PATTERNS:
        if key == family:
            return bool(pattern.search(positive))
    return False


@dataclass(frozen=True)
class ExperienceProfile:
    domain: str | None
    subtypes: tuple[str, ...]
    specific_activities: tuple[str, ...] = ()
    facets: dict[str, tuple[str, ...]] = field(default_factory=dict)

    @property
    def settings(self) -> tuple[str, ...]:
        return (*self.facets.get("view", ()), *self.facets.get("setting", ()))

    @property
    def moods(self) -> tuple[str, ...]:
        return self.facets.get("mood", ())

    @property
    def time_contexts(self) -> tuple[str, ...]:
        return self.facets.get("time_context", ())


_SUBCATEGORY_ALIASES = {
    "architecture": "architecture_exploration",
    "landmark": "architecture_exploration",
    "monument": "architecture_exploration",
    "heritage": "historical_exploration",
    "palace": "historical_exploration",
    "castle": "historical_exploration",
    "park": "leisure_walk",
    "street_walk": "leisure_walk",
    "city_walk": "leisure_walk",
    "beach_walk": "leisure_walk",
    "viewpoint": "scenic_viewing",
    "tower": "architecture_exploration",
    "sightseeing": "scenic_viewing",
    "theme_park": "amusement",
    "disneyland": "amusement",
    "roller_coaster": "height_adventure",
    "coaster_ride": "height_adventure",
    "show": "performance",
    "parade": "performance",
    "parade_show": "performance",
    "fireworks_show": "performance",
    "restaurant": "main_meal",
    "european": "main_meal",
    "dinner": "main_meal",
    "lunch": "main_meal",
    "breakfast": "main_meal",
    "bakery": "cafe_dessert",
    "bakery_eating": "cafe_dessert",
    "croissant": "cafe_dessert",
    "coffee": "cafe_dessert",
    "milk_tea": "cafe_dessert",
    "market": "local_market",
    "night_market": "local_market",
    "souvenir_shop": "souvenir_shopping",
    "gift_shopping": "souvenir_shopping",
    "zoo": "wildlife_observation",
    "aquarium": "wildlife_observation",
    "temple": "religious_site_visit",
    "church": "religious_site_visit",
    "cathedral": "religious_site_visit",
    "pagoda": "religious_site_visit",
    "boat_tour": "boat_cruise",
    "cable_car_ride": "cable_car",
}


_PROVIDER_CATEGORY_SUBTYPES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("tourism.sights.castle", ("historical_exploration", "architecture_exploration")),
    ("tourism.sights.memorial", ("historical_exploration", "architecture_exploration")),
    ("tourism.sights.monument", ("historical_exploration", "architecture_exploration")),
    ("tourism.sights.fort", ("historical_exploration",)),
    ("tourism.sights.ruines", ("historical_exploration",)),
    ("tourism.sights.archaeological_site", ("historical_exploration",)),
    ("tourism.sights.tower", ("architecture_exploration", "scenic_viewing")),
    ("tourism.sights.bridge", ("architecture_exploration", "scenic_viewing")),
    ("tourism.sights.city_hall", ("architecture_exploration",)),
    ("tourism.sights.square", ("architecture_exploration", "leisure_walk")),
    ("tourism.sights.place_of_worship", ("religious_site_visit", "architecture_exploration")),
    ("tourism.attraction.viewpoint", ("scenic_viewing",)),
    ("tourism.attraction.artwork", ("architecture_exploration",)),
    ("tourism.attraction.fountain", ("architecture_exploration",)),
    ("entertainment.theme_park", ("amusement",)),
    ("entertainment.water_park", ("water_amusement",)),
    ("entertainment.zoo", ("wildlife_observation",)),
    ("entertainment.aquarium", ("wildlife_observation",)),
    ("entertainment.museum", ("museum_gallery",)),
    ("entertainment.culture.gallery", ("museum_gallery", "interactive_art")),
    ("entertainment.culture.theatre", ("performance",)),
    ("entertainment.cinema", ("cinema",)),
    ("entertainment.bowling_alley", ("arcade_game",)),
    ("entertainment.escape_game", ("arcade_game",)),
    ("entertainment.miniature_golf", ("recreational_sport",)),
    ("entertainment.nightclub", ("night_party",)),
    ("religion.place_of_worship", ("religious_site_visit",)),
    ("natural.water", ("scenic_viewing", "leisure_walk")),
    ("natural.mountain", ("scenic_viewing", "hiking_trekking")),
    ("natural.forest", ("nature_exploration",)),
    ("natural.protected_area", ("nature_exploration",)),
    ("natural.sand", ("swimming", "leisure_walk")),
    ("leisure.park", ("leisure_walk",)),
    ("leisure.garden", ("garden_exploration",)),
    ("leisure.spa", ("spa_massage",)),
    ("leisure.picnic", ("picnic",)),
    ("sport", ("recreational_sport",)),
    ("catering.bar", ("beverage_social",)),
    ("catering.pub", ("beverage_social",)),
    ("catering.biergarten", ("beverage_social",)),
    ("catering.ice_cream", ("cafe_dessert",)),
    ("catering.cafe", ("cafe_dessert",)),
    ("catering.restaurant", ("main_meal",)),
    ("catering.fast_food", ("quick_meal", "main_meal")),
    ("commercial.marketplace", ("local_market",)),
    ("commercial.gift_and_souvenir", ("souvenir_shopping",)),
    ("commercial.shopping_mall", ("mall_exploration",)),
    ("commercial.supermarket", ("mall_exploration",)),
    ("commercial.clothing", ("fashion_shopping",)),
    ("commercial.art", ("craft_shopping",)),
    ("camping", ("camping",)),
    ("public_transport.aerialway", ("cable_car",)),
    ("public_transport.train", ("scenic_train",)),
)

_PROVIDER_CATEGORY_FACETS: tuple[tuple[str, dict[str, tuple[str, ...]]], ...] = (
    ("natural.water", {"view": ("lake_view",)}),
    ("natural.mountain", {"view": ("mountain_view",)}),
    ("natural.forest", {"view": ("forest_view",)}),
    ("leisure.garden", {"view": ("garden_view",), "setting": ("garden_space",)}),
    ("tourism.attraction.viewpoint", {"view": ("panoramic_view",), "setting": ("outdoor",)}),
    ("tourism.sights.square", {"setting": ("outdoor", "city_center")}),
    ("catering.bar", {"time_context": ("evening", "night")}),
    ("catering.pub", {"time_context": ("evening", "night")}),
    ("entertainment.nightclub", {"time_context": ("evening", "night")}),
)


def _provider_category_signals(cat_lower: str) -> tuple[list[str], dict[str, list[str]]]:
    subs: list[str] = []
    facets: dict[str, list[str]] = {}
    for prefix, additions in _PROVIDER_CATEGORY_SUBTYPES:
        if cat_lower == prefix or cat_lower.startswith(f"{prefix}.") or prefix in cat_lower:
            for item in additions:
                if item not in subs:
                    subs.append(item)
    for prefix, f_map in _PROVIDER_CATEGORY_FACETS:
        if cat_lower == prefix or cat_lower.startswith(f"{prefix}.") or prefix in cat_lower:
            for group, vals in f_map.items():
                facets.setdefault(group, [])
                for val in vals:
                    if val not in facets[group]:
                        facets[group].append(val)
    return subs, facets


def _parse_structured_tokens(
    tokens: list[str], data: dict, domain_default_sub: dict[str, str],
) -> tuple[list[str], list[str], list[str], dict[str, list[str]]]:
    domains: list[str] = []
    subtypes: list[str] = []
    specifics: list[str] = []
    facets: dict[str, list[str]] = {}
    categories = data["categories"]
    subcategories = data["subcategories"]
    facet_groups = data["facets"]

    for raw in tokens:
        token = str(raw).strip().lower()
        if not token:
            continue
        if "." in token and " " not in token:
            parts = [p.strip() for p in token.split(".") if p.strip()]
            if parts and parts[0] in categories:
                domains.append(parts[0])
            if len(parts) >= 2:
                sub_key = (
                    parts[1] if parts[1] in subcategories
                    else _SUBCATEGORY_ALIASES.get(parts[1])
                    or (len(parts) >= 3 and _SUBCATEGORY_ALIASES.get(parts[2]))
                )
                if sub_key and sub_key in subcategories:
                    subtypes.append(sub_key)
                    if not domains:
                        domains.append(subcategories[sub_key]["category"])
                elif parts[0] in domain_default_sub:
                    subtypes.append(domain_default_sub[parts[0]])
            if len(parts) >= 3:
                specifics.append(parts[2])
        elif ":" in token and " " not in token:
            group, _, val = token.partition(":")
            group, val = group.strip(), val.strip()
            if group in facet_groups and val:
                facets.setdefault(group, [])
                if val not in facets[group]:
                    facets[group].append(val)
    return domains, subtypes, specifics, facets


def _classify_text(
    text: str,
    structured_tokens: list[str] = (),
    extra_subtypes: list[str] = (),
    extra_facets: dict[str, list[str]] | None = None,
    mood_text: str | None = None,
    raw_text: str | None = None,
    raw_mood_text: str | None = None,
) -> ExperienceProfile:
    idx = _compiled_index()
    data = idx["data"]
    raw_lower = raw_text if raw_text is not None else text
    raw_mood_lower = raw_mood_text if raw_mood_text is not None else (mood_text if mood_text is not None else raw_lower)
    s_domains, s_subs, s_specs, s_facets = _parse_structured_tokens(
        list(structured_tokens), data, idx["domain_default_sub"],
    )

    matched_subs = [
        key for key, pats in idx["sub_patterns"].items()
        if _pattern_matches(pats, text, raw_lower)
    ]
    if s_domains:
        primary_domain = s_domains[0]
        allowed_domains = {primary_domain} | {
            b for a, b in idx["compatible"] if a == primary_domain
        }
        matched_subs = [
            key for key in matched_subs
            if data["subcategories"][key]["category"] in allowed_domains
        ]
    subtypes = list(dict.fromkeys([*s_subs, *matched_subs, *extra_subtypes]))

    domain = s_domains[0] if s_domains else (
        data["subcategories"][subtypes[0]]["category"] if subtypes else None
    )

    facets: dict[str, tuple[str, ...]] = {}
    for group, patterns in idx["facet_patterns"].items():
        source_text = mood_text if group == "mood" and mood_text is not None else text
        source_raw = raw_mood_lower if group == "mood" else raw_lower
        matched = [
            tag for tag, pats in patterns.items()
            if _pattern_matches(pats, source_text, source_raw)
        ]
        merged = list(dict.fromkeys([*s_facets.get(group, ()), *matched, *(extra_facets or {}).get(group, ())]))
        if merged:
            facets[group] = tuple(merged)
    for group, vals in s_facets.items():
        if group not in facets and vals:
            facets[group] = tuple(vals)

    return ExperienceProfile(
        domain=domain,
        subtypes=tuple(subtypes),
        specific_activities=tuple(dict.fromkeys(s_specs)),
        facets=facets,
    )


def classify_activity_profile(activity, dna_mood=()) -> ExperienceProfile:
    raw_act = " ".join([activity.name, *activity.features, *activity.tags]).lower()
    raw_mood = " ".join([raw_act, *dna_mood]).lower()
    act_text = plain(raw_act)
    mood_text = plain(raw_mood)
    kind = activity_kind(activity)
    extra_sub = {
        "cafe": ["cafe_dessert"],
        "seafood": ["main_meal"],
        "restaurant": ["main_meal"],
        "market": ["local_market"],
        "shopping": ["souvenir_shopping"],
        "beach": ["swimming"],
    }.get(kind, [])
    if re.search(r"\btháp\b", raw_act) or re.search(
        r"\b(toa thap|ngon thap|thap co|thap cham|thap buu dien|thap truyen hinh|thap eiffel|eiffel|landmark|quang truong|tuong dai|bieu tuong|check in|checkin)\b",
        act_text,
    ):
        extra_sub = ["architecture_exploration", *extra_sub]
    extra_facets: dict[str, list[str]] = {"food_style": ["seafood"]} if kind == "seafood" else {}
    if re.search(r"\b(ve dem|ban dem|buoi toi|len den|night|evening)\b", act_text):
        extra_facets["time_context"] = ["night"]
    return _classify_text(
        act_text,
        structured_tokens=list(activity.features),
        extra_subtypes=extra_sub,
        extra_facets=extra_facets or None,
        mood_text=mood_text,
        raw_text=raw_act,
        raw_mood_text=raw_mood,
    )


def classify_place_profile(place) -> ExperienceProfile:
    # Match against place name, category, tags, AI experienceFeatures, and live review highlights (not street/city addresses).
    ai_features = list(getattr(place, "experienceFeatures", None) or [])
    snippets = [place.name, place.category, *place.tags, *ai_features]
    for rev in (getattr(place, "reviewHighlights", None) or [])[:2]:
        text_val = rev.get("snippet") or rev.get("text") if isinstance(rev, dict) else getattr(rev, "text", None)
        if isinstance(text_val, str) and text_val.strip():
            snippets.append(text_val[:240])
    raw_text = " ".join(snippets).lower()
    text = plain(raw_text)
    kind = venue_kind(place)
    name_cat_plain = plain(f"{place.name} {place.category}")
    if kind not in {"cafe", "restaurant", "seafood"} and re.search(
        r"\b(the gioi xe|cua hang|tiem ban|showroom|sieu thi|phu tung|mua ban|bicycle shop|bike shop|shop xe|xe dien)\b",
        name_cat_plain,
    ):
        return ExperienceProfile("shopping", ("specialty_shopping",), (), {"setting": ("indoor",)})
    extra_sub = {
        "cafe": ["cafe_dessert"],
        "seafood": ["main_meal"],
        "restaurant": ["main_meal"],
        "market": ["local_market"],
        "shopping": ["souvenir_shopping"],
        "beach": ["swimming"],
    }.get(kind, [])
    cat_lower = place.category.lower()
    cat_subs, cat_facets = _provider_category_signals(cat_lower)
    extra_sub = [*cat_subs, *extra_sub]
    if any(k in cat_lower for k in ("castle", "historic", "memorial", "monument")) or re.search(
        r"\b(dinh i|dinh ii|dinh iii|dinh 1|dinh 2|dinh 3|dinh bao dai|dinh toan quyen)\b", text,
    ):
        extra_sub.append("historical_exploration")
    if any(k in cat_lower for k in ("artwork", "memorial", "monument")) or re.search(
        r"\b(toa thap|ngon thap|thap co|thap cham|thap buu dien|thap truyen hinh|quang truong|nha ga|tuong dai|french quarter|khu pho phap)\b", text,
    ) or re.search(r"\btháp\b", raw_text):
        extra_sub.append("architecture_exploration")
    if "museum" in cat_lower or "gallery" in cat_lower:
        extra_sub.append("museum_gallery")
    if "theme_park" in cat_lower:
        extra_sub.append("amusement")
    extra_facets: dict[str, list[str]] = {k: list(v) for k, v in cat_facets.items()}
    if re.search(r"\b(quang truong|cau di bo|bo ho|pho di bo|cho dem)\b", text) or re.search(r"\btháp\b", raw_text):
        extra_facets.setdefault("time_context", []).append("night")
    if kind == "beach" or "sea" in place.tags:
        extra_facets.setdefault("view", []).append("sea_view")
    if kind == "seafood" or "seafood" in place.tags:
        extra_facets.setdefault("food_style", []).append("seafood")
    profile = _classify_text(
        text,
        structured_tokens=ai_features,
        extra_subtypes=extra_sub,
        extra_facets=extra_facets,
        raw_text=raw_text,
    )
    if profile.domain is None and ("explore" in place.tags or place.category.startswith("tourism")):
        profile = ExperienceProfile("nature_sightseeing", ("scenic_viewing",), profile.specific_activities, profile.facets)
    elif profile.domain is None and ("nature" in place.tags or place.category.startswith(("leisure", "natural"))):
        profile = ExperienceProfile("nature_sightseeing", ("leisure_walk",), profile.specific_activities, profile.facets)
    return profile


def infer_time_contexts(item) -> tuple[str, ...]:
    if hasattr(item, "canonicalId"):
        prof = classify_place_profile(item)
    else:
        prof = classify_activity_profile(item)
    contexts = list(prof.time_contexts)
    subs = set(prof.subtypes)
    if "local_market" in subs and "cho dem" in plain(getattr(item, "name", "")):
        if "night" not in contexts:
            contexts.extend(["evening", "night"])
    if "night_party" in subs or "beverage_social" in subs:
        contexts.extend(["evening", "night"])
    if "cafe_dessert" in subs and not contexts:
        contexts.extend(["morning", "afternoon"])
    return tuple(dict.fromkeys(contexts))


def _are_adjacent(act_subtypes: tuple[str, ...], place_subtypes: tuple[str, ...]) -> bool:
    act_set, place_set = set(act_subtypes), set(place_subtypes)
    return any((act_set & grp) and (place_set & grp) for grp in _compiled_index()["adjacent"])


def hierarchical_similarity(act: ExperienceProfile, place: ExperienceProfile) -> tuple[float, str]:
    if not act.domain or not place.domain:
        return 0.0, ""
    idx = _compiled_index()
    data = idx["data"]
    same_domain = act.domain == place.domain
    cross_domain = (act.domain, place.domain) in idx["compatible"]
    if not same_domain and not cross_domain:
        return 0.0, ""

    shared_sub = [s for s in act.subtypes if s in place.subtypes]
    adjacent = not shared_sub and _are_adjacent(act.subtypes, place.subtypes)
    shared_views = [v for v in act.facets.get("view", ()) if v in place.facets.get("view", ())]
    shared_settings = [s for s in act.facets.get("setting", ()) if s in place.facets.get("setting", ())]
    shared_moods = [m for m in act.facets.get("mood", ()) if m in place.facets.get("mood", ())]
    shared_aesthetics = [a for a in act.facets.get("aesthetic", ()) if a in place.facets.get("aesthetic", ())]
    shared_other_facets = sum(
        len(set(act.facets.get(g, ())) & set(place.facets.get(g, ())))
        for g in ("purpose", "time_context", "food_style", "crowd_level", "social_context")
    )

    compatible_cross = cross_domain and (adjacent or bool(shared_views) or bool(shared_settings) or bool(shared_sub))
    if same_domain and not shared_sub and not adjacent and act.domain == "dining":
        return 0.0, ""
    if cross_domain and not compatible_cross:
        return 0.0, ""

    score = 4.5 if same_domain else 4.0
    sub_specs = data["subcategories"]
    tier2_label = None
    if shared_sub:
        score += 3.0
        tier2_label = shared_sub[0]
    elif adjacent or compatible_cross:
        score += 1.8
        tier2_label = place.subtypes[0] if place.subtypes else None
    else:
        score += 1.2
        tier2_label = place.subtypes[0] if place.subtypes else None

    if shared_views or shared_settings:
        score += min(1.8, 0.9 * (len(shared_views) + len(shared_settings)))
    if shared_moods:
        score += min(1.2, 0.6 * len(shared_moods))
    if shared_aesthetics:
        score += min(1.0, 0.5 * len(shared_aesthetics))
    if shared_other_facets:
        score += min(0.8, 0.4 * shared_other_facets)

    parts = [sub_specs[tier2_label]["category"] if tier2_label and tier2_label in sub_specs else place.domain]
    if tier2_label:
        parts[0] = f"{parts[0]}.{tier2_label}"
    for tag in (*shared_views[:1], *shared_settings[:1], *shared_moods[:1], *shared_aesthetics[:1]):
        parts.append(tag)
    return min(9.8, score), " · ".join(parts)


def compositional_search_queries(dna, *, limit: int = 8) -> list[str]:
    if dna is None or not getattr(dna, "activities", None):
        return []
    data = load_taxonomy()
    subcategories = data["subcategories"]
    views = data["facets"]["view"]
    time_ctx = data["facets"]["time_context"]
    queries: list[str] = []
    seen_subs: set[str] = set()
    mood = getattr(dna, "mood", ())
    for activity in dna.activities:
        if activity_kind(activity) == "transit":
            continue
        profile = classify_activity_profile(activity, mood)
        if not profile.subtypes:
            continue
        sub = next((s for s in profile.subtypes if s not in seen_subs), profile.subtypes[0])
        seen_subs.add(sub)
        base = subcategories[sub]["search"]
        modifiers = []
        for v in profile.facets.get("view", ()):
            if v in views and views[v].get("search"):
                modifiers.append(views[v]["search"])
                break
        if "sunset" in profile.facets.get("time_context", ()):
            modifiers.append(time_ctx["sunset"]["search"])
        query = " ".join([base, *modifiers[:1]]).strip()
        if query not in queries:
            queries.append(query)
        if len(queries) >= limit:
            break
    return queries


archetype_queries = compositional_search_queries
