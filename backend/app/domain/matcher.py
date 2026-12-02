import math
import re
from collections import Counter

from app.domain.experience import (
    activity_kind,
    brand_key,
    classify_activity_profile,
    classify_place_profile,
    dish_family,
    hierarchical_similarity,
    venue_kind,
)
from app.domain.visit_cost import trip_price
from app.errors import PlannerError
from app.schemas import ActivityMatch, ExperienceDNA, Place, Preferences
from app.services.intent_parser import plain


def _matches_avoid(place_name: str, target: str) -> bool:
    norm_target = plain(target).strip()
    if not norm_target:
        return False
    return bool(re.search(rf"(?:^|\b){re.escape(norm_target)}(?:\b|$)", plain(place_name)))


def filter_avoided(candidates, avoid_names, locked, *, dietary_constraints=None):
    avoid_norm = [plain(a).strip() for a in (avoid_names or []) if a]
    diet_norm = [plain(d).strip() for d in (dietary_constraints or []) if d]
    avoid_seafood = "no_seafood" in diet_norm or any(
        k in item for item in (*avoid_norm, *diet_norm) for k in ("hai san", "seafood")
    )
    vegetarian = any(k in item for item in diet_norm for k in ("vegetarian", "vegan", "an chay", "chay"))
    no_pork = any(k in item for item in diet_norm for k in ("no_pork", "halal", "khong thit heo", "khong an heo"))
    avoid_bar = any(re.search(r"\b(bar|pub|lounge|club|nightlife)\b", item) for item in avoid_norm)
    avoid_cafe = any(re.search(r"\b(cafe|ca phe|coffee)\b", item) for item in avoid_norm)
    avoid_karaoke = any("karaoke" in item for item in avoid_norm)

    allowed = []
    for place in candidates:
        text = plain(f"{place.name} {place.category} {' '.join(place.tags)}")
        name_plain = plain(place.name)
        kind = venue_kind(place)
        is_veg_place = bool(re.search(r"\b(chay|vegetarian|vegan|thuan chay)\b", text))
        is_non_veg_food = bool(
            re.search(
                r"\b(mi quang|my quang|pho bo|pho ga|bun bo|bun cha|bun dau|bun thit|com tam|hai san|seafood|bbq|nuong|lau|ech|ga |bo |heo|lon|oc |vit |ngan |de )\b",
                text,
            )
        )
        is_pork_food = bool(
            re.search(r"\b(thit heo|heo quay|suon|com tam|bun cha|bun thit nuong|banh cuon thit|pha lau|long heo|banh trang cuon thit heo)\b", text)
        )
        is_transport_agency = place.canonicalId not in locked and bool(
            re.search(r"\b(nha xe|xe dua don|cho thue xe|cong ty du lich|lu hanh|banaway|travel agency)\b", name_plain)
        )
        is_pure_lodging = place.canonicalId not in locked and bool(
            re.search(r"\b(hotel|khach san|homestay|nha nghi|hostel|motel|guest house|guesthouse)\b", name_plain)
            and not re.search(r"\b(cafe|coffee|ca phe|restaurant|nha hang|bar|pub|lounge|rooftop|spa|onsen|vegetarian|chay|resort)\b", name_plain)
        )
        is_admin_or_office = place.canonicalId not in locked and place.dataStatus != "fixture" and (
            bool(
                re.search(
                    r"\b(ubnd|uy ban|hoi dong nhan dan|hdnd|phong ban|van phong|tru so|co quan|so giao thong|so du lich|so tai chinh|so nong nghiep|cong an|chi cuc|cuc thue|kho bac|trung tam hanh chinh|trung tam xa|trung tam huyen|trung tam phuong|trung tam thi tran|nha van hoa xa|tram y te|buu dien)\b",
                    name_plain,
                )
            )
            or (
                len([seg for seg in place.name.split(",") if seg.strip()]) >= 3
                and not re.search(
                    r"\b(quan|nha hang|bep|cafe|ca phe|coffee|cho|chua|den|thac|bai|bien|doi|nui|vuon|ho|khu du lich|bao tang|cong vien|farm|bar|pub|lounge|retreat|resort|homestay|san may|song lung|thao nguyen|mom|cay|tiem)\b",
                    name_plain,
                )
            )
        )
        category_avoided = (
            is_transport_agency
            or is_pure_lodging
            or is_admin_or_office
            or (vegetarian and (kind in {"restaurant", "seafood"} or is_non_veg_food) and not is_veg_place)
            or (no_pork and kind in {"restaurant", "seafood"} and is_pork_food and not is_veg_place)
            or (avoid_seafood and (
                kind == "seafood"
                or bool(re.search(r"\b(hai san|seafood|quan oc|oc |ghe|cua|tom|muc|hau|van chai|ganh hao|lang chai)\b", text))
            ))
            or (avoid_bar and (
                kind == "nightlife"
                or bool(re.search(r"\b(bar|pub|lounge|club|cocktail|beer club)\b", text))
            ))
            or (avoid_cafe and kind == "cafe")
            or (avoid_karaoke and "karaoke" in text)
        )
        avoided = place.canonicalId in avoid_names or category_avoided or any(
            _matches_avoid(place.name, name) for name in avoid_names if name
        )
        if avoided and place.canonicalId in locked:
            raise PlannerError(
                "CONTRADICTORY_CONSTRAINTS",
                "Một địa điểm vừa bắt buộc vừa nằm trong danh sách tránh. Hãy sửa điều kiện.",
            )
        if not avoided:
            allowed.append(place)
    return allowed


BUDGET_LABELS = {
    "NO_PRICE": "chưa có dữ liệu giá xác minh cho ngân sách cứng",
    "ABOVE_BUDGET": "giá vượt ngân sách cứng",
}


def budget_candidates(candidates, prefs, locked):
    if not prefs.budgetHard:
        return candidates, []
    valid, rejected = [], []
    for place in candidates:
        price = trip_price(place.price, prefs.travelers)
        if price is not None and price[1] <= prefs.budgetVnd:
            valid.append(place)
            continue
        reason = "NO_PRICE" if price is None else "ABOVE_BUDGET"
        if place.canonicalId in locked:
            hint = (
                "Bấm Sửa điều kiện và tắt “Chỉ xếp lượt ghé có giá trong ngân sách”, hoặc bỏ khóa điểm này."
                if reason == "NO_PRICE"
                else "Bấm Sửa điều kiện để tăng ngân sách chuyến đi, tắt ngân sách cứng, hoặc bỏ khóa điểm này."
            )
            raise PlannerError(
                "MUST_VISIT_CONFLICT",
                f"Không thể xếp điểm bắt buộc “{place.name}” vì {BUDGET_LABELS[reason]}.",
                409,
                [{"placeId": place.canonicalId, "name": place.name, "reason": reason}],
                action_hint=hint,
            )
        rejected.append(f"Loại {place.name}: {BUDGET_LABELS[reason]} ({reason}).")
    return valid, rejected


def _is_breakfast_candidate(place: Place) -> bool:
    if getattr(place, "mealRole", None) == "breakfast":
        return True
    return bool(
        re.search(r"\b(phở|bún|cháo|xôi|bánh mì|bánh căn|bánh ướt|bánh cuốn|bánh canh|hủ tiếu|mì quảng|điểm tâm|ăn sáng|lòng gà|bánh bèo|dimsum|dim sum)\b", place.name.lower())
        or re.search(r"\b(pho|bun|chao|xoi|banh mi|banh can|banh uot|banh cuon|banh canh|hu tieu|mi quang|diem tam|an sang|long ga|banh beo|dimsum|dim sum)\b", plain(place.name))
    )


def _pick_diverse_dishes(candidates: list[Place], count: int, existing_places: list[Place]) -> list[Place]:
    if count <= 0 or not candidates:
        return []
    family_counts: Counter[str] = Counter()
    for p in existing_places:
        if fam := dish_family(p):
            family_counts[fam] += 1
    pool = list(candidates)
    picked: list[Place] = []
    while pool and len(picked) < count:
        best_idx = min(
            range(len(pool)),
            key=lambda i: (family_counts[dish_family(pool[i]) or ""] if dish_family(pool[i]) else 0, i),
        )
        chosen_place = pool.pop(best_idx)
        picked.append(chosen_place)
        if fam := dish_family(chosen_place):
            family_counts[fam] += 1
    return picked


def shortlist(ranked, locked, limit, *, prefer_known_hours=False, dna=None, min_restaurants: int = 0, min_breakfast: int = 0):
    if limit is None:
        return ranked
    required = [place for place in ranked if place.canonicalId in locked]
    optional = [place for place in ranked if place.canonicalId not in locked]
    if prefer_known_hours or dna is not None:
        optional.sort(key=lambda place: (not place.openWindows if prefer_known_hours else False, not place.activityMatches, -place.score))
        counts = Counter()
        cluster_counts = Counter()
        groups = {}
        unique = {}
        for place in optional:
            kind = (
                venue_kind(place)
                or (classify_place_profile(place).domain if place.dataStatus != "fixture" else None)
                or place.category
            )
            cluster = (round(place.location.lat, 3), round(place.location.lng, 3))
            groups[place.canonicalId] = (counts[kind], cluster_counts[cluster])
            counts[kind] += 1
            cluster_counts[cluster] += 1
            address = plain(place.address).strip()
            bkey = brand_key(place.name) if place.dataStatus != "fixture" else ""
            if len(bkey) >= 6:
                key = ("brand", bkey)
            else:
                key = (plain(place.name).strip(), address, round(place.location.lat, 4), round(place.location.lng, 4)) if address else place.canonicalId
            unique.setdefault(key, place)
        optional = list(unique.values())
        optional.sort(key=lambda place: (not place.openWindows if prefer_known_hours else False, not place.activityMatches, groups[place.canonicalId], -place.score))
    if dna is None:
        slots = max(0, limit - len(required))
        if len(optional) > slots:
            fam_counts: Counter[str] = Counter()
            for p in required:
                if fam := dish_family(p):
                    fam_counts[fam] += 1
            chosen, deferred_dish = [], []
            for p in optional:
                fam = dish_family(p)
                if fam and fam_counts[fam] >= 2:
                    deferred_dish.append(p)
                    continue
                chosen.append(p)
                if fam:
                    fam_counts[fam] += 1
                if len(chosen) >= slots:
                    break
            if len(chosen) < slots:
                chosen.extend(deferred_dish[: slots - len(chosen)])
        else:
            chosen = optional[:slots]
        if min_breakfast > 0 and len(optional) > slots:
            chosen_ids = {p.canonicalId for p in [*required, *chosen]}
            bf_count = sum(1 for p in [*required, *chosen] if _is_breakfast_candidate(p))
            if bf_count < min_breakfast:
                bf_candidates = [
                    p for p in optional[slots:]
                    if p.canonicalId not in chosen_ids and _is_breakfast_candidate(p)
                ]
                extra_bf = _pick_diverse_dishes(bf_candidates, min_breakfast - bf_count, [*required, *chosen])
                if extra_bf:
                    keep = []
                    dropped = 0
                    for p in reversed(chosen):
                        if dropped < len(extra_bf) and not _is_breakfast_candidate(p):
                            dropped += 1
                            continue
                        keep.append(p)
                    chosen = list(reversed(keep)) + extra_bf
        if min_restaurants > 0 and len(optional) > slots:
            chosen_ids = {p.canonicalId for p in [*required, *chosen]}
            meal_count = sum(1 for p in [*required, *chosen] if venue_kind(p) in {"restaurant", "seafood"})
            if meal_count < min_restaurants:
                meal_candidates = [
                    p for p in optional[slots:]
                    if p.canonicalId not in chosen_ids and venue_kind(p) in {"restaurant", "seafood"}
                ]
                extra_meals = _pick_diverse_dishes(meal_candidates, min_restaurants - meal_count, [*required, *chosen])
                if extra_meals:
                    keep = []
                    dropped = 0
                    for p in reversed(chosen):
                        if dropped < len(extra_meals) and venue_kind(p) not in {"restaurant", "seafood"} and not _is_breakfast_candidate(p):
                            dropped += 1
                            continue
                        keep.append(p)
                    chosen = list(reversed(keep)) + extra_meals
        return required + chosen

    # Reserve a market candidate for a same-venue group without awarding credit for its steps.
    market_group = any(
        group.scope == "same_venue" and
        (any(activity_kind(dna.activities[i]) == "market" for i in group.activityIndices)
         or any(term in plain(group.title + " " + group.context) for term in ("khu cho", "cho hai san", "trong cho")))
        for group in dna.groups
    )
    grouped = _strict_package_group_indices(dna)
    coverage, remaining = [], optional.copy()
    by_score = sorted(remaining, key=lambda place: (not place.openWindows, -place.score, place.canonicalId))
    if market_group and not any(venue_kind(place) == "market" for place in required):
        match = next((place for place in by_score if place in remaining and venue_kind(place) == "market"), None)
        if match is not None:
            coverage.append(match)
            remaining.remove(match)
    for index, activity in enumerate(dna.activities):
        kind = activity_kind(activity)
        if index in grouped or kind == "transit":
            continue
        if any(
            any(m.activityIndex == index and m.score >= 5 for m in place.activityMatches)
            for place in required
        ):
            continue
        match = next((
            place for place in by_score
            if place in remaining
            and any(m.activityIndex == index and m.score >= 5 for m in place.activityMatches)
            and (place.openWindows or any(m.activityIndex == index and m.score >= 8.0 for m in place.activityMatches))
        ), None)
        if match is None:
            match = next((
                place for place in by_score
                if place in remaining and any(m.activityIndex == index and m.score >= 5 for m in place.activityMatches)
            ), None)
        if match is not None:
            coverage.append(match)
            remaining.remove(match)
    if min_breakfast > 0:
        cur_bf = sum(1 for p in [*required, *coverage] if _is_breakfast_candidate(p))
        if cur_bf < min_breakfast:
            bf_candidates = [
                p for p in by_score
                if p in remaining and _is_breakfast_candidate(p)
            ]
            extra_bf = _pick_diverse_dishes(bf_candidates, min_breakfast - cur_bf, [*required, *coverage])
            for bf in extra_bf:
                coverage.append(bf)
                remaining.remove(bf)
    if min_restaurants > 0:
        cur_meals = sum(1 for p in [*required, *coverage] if venue_kind(p) in {"restaurant", "seafood"})
        if cur_meals < min_restaurants:
            meal_candidates = [
                p for p in by_score
                if p in remaining and venue_kind(p) in {"restaurant", "seafood"}
            ]
            extra_meals = _pick_diverse_dishes(meal_candidates, min_restaurants - cur_meals, [*required, *coverage])
            for meal in extra_meals:
                coverage.append(meal)
                remaining.remove(meal)
    result = required + (coverage + remaining)[:max(0, limit - len(required))]
    if len(result) > 4:
        max_markets = max(1, min(2, int(limit * 0.15)))
        market_count = 0
        diversified = []
        deferred = []
        for place in result:
            is_market = place.canonicalId not in locked and venue_kind(place) in {"market", "shopping"}
            if is_market:
                if market_count < max_markets:
                    diversified.append(place)
                    market_count += 1
                else:
                    deferred.append(place)
            else:
                diversified.append(place)
        if len(diversified) < len(result):
            extra_non_market = [p for p in remaining if p not in diversified and venue_kind(p) not in {"market", "shopping"}]
            for p in extra_non_market:
                if len(diversified) >= len(result):
                    break
                diversified.append(p)
            for p in deferred:
                if len(diversified) >= len(result):
                    break
                diversified.append(p)
        available_meals = [p for p in (coverage + remaining) if venue_kind(p) in {"restaurant", "seafood"}]
        target_meals = min(len(available_meals), max(4, limit // 4))
        breakfast_pool = [p for p in available_meals if _is_breakfast_candidate(p) and p not in diversified]
        other_meals_pool = [p for p in available_meals if p not in diversified and p not in breakfast_pool]
        needed_breakfast = max(0, min(len(breakfast_pool), 2 - sum(1 for p in diversified if _is_breakfast_candidate(p) and venue_kind(p) in {"restaurant", "seafood"})))
        needed_total = max(0, target_meals - sum(1 for p in diversified if venue_kind(p) in {"restaurant", "seafood"}))
        inject_meals = (breakfast_pool[:needed_breakfast] + other_meals_pool)[:max(needed_breakfast, needed_total)]
        if inject_meals:
            swap_candidates = [
                i for i in range(len(diversified) - 1, -1, -1)
                if diversified[i].canonicalId not in locked
                and venue_kind(diversified[i]) not in {"restaurant", "seafood"}
            ]
            # Prefer replacing shopping/market items first, then tail items
            swap_candidates.sort(key=lambda idx: (0 if venue_kind(diversified[idx]) in {"market", "shopping"} else 1, -idx))
            for meal, idx in zip(inject_meals, swap_candidates):
                diversified[idx] = meal
        nightlife_pool = [p for p in (coverage + remaining) if venue_kind(p) == "nightlife" and p not in diversified]
        if nightlife_pool:
            existing_nightlife = sum(1 for p in diversified if venue_kind(p) == "nightlife")
            needed_night = max(0, min(len(nightlife_pool), 2 - existing_nightlife))
            if needed_night > 0:
                night_swaps = [
                    i for i in range(len(diversified) - 1, -1, -1)
                    if diversified[i].canonicalId not in locked
                    and venue_kind(diversified[i]) not in {"restaurant", "seafood", "nightlife"}
                ]
                night_swaps.sort(key=lambda idx: (0 if venue_kind(diversified[idx]) in {"market", "shopping"} else 1, -idx))
                for bar_place, idx in zip(nightlife_pool[:needed_night], night_swaps):
                    diversified[idx] = bar_place
        return diversified
    return result


TAG_LABELS = {
    "sea": "biển", "cafe": "cà phê", "nature": "thiên nhiên", "quiet": "yên tĩnh",
    "slow": "thư thả", "food": "ẩm thực", "local": "địa phương", "explore": "khám phá",
    "aesthetic": "cảnh đẹp", "relax": "thư giãn", "stay": "lưu trú", "music": "âm nhạc",
    "seafood": "hải sản", "market": "chợ", "shopping": "mua sắm", "beach": "bãi biển",
    "restaurant": "quán ăn", "boat": "đi thuyền",
}


ACTIVITY_STOPWORDS = {
    "thuong", "thuc", "mon", "quan", "nha", "hang", "tai", "cung", "trong", "ngoai",
    "khu", "diem", "tham", "kham", "pha", "trai", "nghiem", "buoi", "ngay", "check",
    "vung", "tau", "thanh", "pho", "di", "an", "uong", "mua", "choi", "ghe", "lai",
    "cua", "tiem", "shop", "quay", "tien", "loi", "sieu", "thi", "tap", "hoa", "tuoi",
    "va", "co", "la", "tu", "den", "cho", "voi", "ve", "ra", "vo", "do", "bi", "se",
    "da", "so", "vi", "nhu", "ma", "hay", "khi", "sau", "nay", "kia", "day", "ben",
}


def _activity_specificity_bonus(place: Place, activity) -> float:
    name_tokens = [tok for tok in re.findall(r"[a-z0-9]+", plain(activity.name)) if len(tok) >= 2 and tok not in ACTIVITY_STOPWORDS]
    feature_tokens = [tok for tok in re.findall(r"[a-z0-9]+", plain(" ".join(activity.features))) if len(tok) >= 2 and tok not in ACTIVITY_STOPWORDS]
    tokens = list(dict.fromkeys([*name_tokens, *feature_tokens]))
    if not tokens:
        return 0.0
    haystack = plain(f"{place.name} {place.category} {place.address}")
    matched_tokens = sum(1 for tok in tokens if re.search(rf"\b{re.escape(tok)}\b", haystack))
    bigrams = [f"{a} {b}" for a, b in zip(name_tokens, name_tokens[1:])]
    matched_bigrams = sum(1 for bg in bigrams if bg in haystack)
    return min(2.0, 0.7 * matched_tokens + 0.8 * matched_bigrams)


def _strict_package_group_indices(dna: ExperienceDNA) -> set[int]:
    locked_indices: set[int] = set()
    for group in dna.groups:
        context = plain(f"{group.title} {group.context}")
        is_boat = group.scope == "same_service" and bool(re.search(r"\b(thuyen|cano|tau|boat)\b", context))
        is_market = group.scope == "same_venue" and (
            any(activity_kind(dna.activities[i]) == "market" for i in group.activityIndices if i < len(dna.activities))
            or any(term in context for term in ("khu cho", "cho hai san", "trong cho"))
        )
        if is_boat or is_market:
            locked_indices.update(group.activityIndices)
    return locked_indices


def estimate_visit_duration_minutes(place: Place) -> int:
    """Estimate realistic visit duration across 6 tiers from quick check-in (25m) to half-day anchors (240m)."""
    name_lower = place.name.lower()
    text = plain(f"{place.name} {place.category}")
    tags = set(place.tags)
    reviews = place.ratingCount or 0
    if re.search(r"\b(vinwonders|sun world|ba na|fansipan|safari|water park|cong vien nuoc|cu lao)\b", text) or re.search(
        r"\b(hòn\s+\w+|đảo\s+\w+)\b", name_lower
    ):
        return 240
    if re.search(r"\b(cho noi|con son|vuon quoc gia|khu du lich sinh thai|khu sinh thai|trang an|tam coc|du thuyen)\b", text):
        return 180
    if re.search(r"\b(bao tang|dai noi|hoang thanh|lang |nha co|dinh |pho co|thac |suoi |vinh )\b", text) or (
        ("beach" in tags or "chua" in text) and reviews >= 500
    ):
        return 90 if reviews < 1000 else 120
    if re.search(r"\b(cho dem|night market|nha hang|hai san|quan an)\b", text) or venue_kind(place) in {"restaurant", "seafood"}:
        return 75
    if "cafe" in tags or venue_kind(place) == "cafe":
        return 45
    if re.search(r"\b(tuong dai|cong truong|cau di bo|cau tinh yeu|cau rong|quang truong|cot co|cong troi|cong chao|ben ninh kieu|viewpoint|check in|checkin|diem ngam canh)\b", text) or re.search(
        r"\b(tượng\s|tượng đài|công trường)\b", name_lower
    ):
        return 25
    if venue_kind(place) in {"market", "shopping"}:
        return 40
    return 60


def rank(
    candidates: list[Place], dna: ExperienceDNA, prefs: Preferences, soft_tags: list[str], *, preliminary=False,
) -> list[Place]:
    """E. Explain activity similarity and apply the user's independent weights."""
    wanted = set(dna.activityTags + dna.aestheticTags + soft_tags)
    priorities = set(soft_tags)
    weights = prefs.weights.model_dump()
    if preliminary:
        weights["price"] = weights["reviews"] = 0
        if not weights["vibe"] and not weights["proximity"]:
            weights["vibe"] = weights["proximity"] = 1
    total = sum(weights.values())
    wants_lowkey = any(k in plain(prefs.wishes) for k in ("lowkey", "it nguoi", "vang ve", "yen tinh", "hidden gem"))
    kinds = [activity_kind(activity) for activity in dna.activities]
    grouped = _strict_package_group_indices(dna)
    for place in candidates:
        if place.dataStatus != "fixture" and place.groupOffer is None:
            place.visitDurationMinutes = estimate_visit_duration_minutes(place)
        place_tags = set(place.tags)
        overlap = wanted & place_tags
        place.activityMatches = []
        kind = venue_kind(place)
        place_profile = classify_place_profile(place) if place.dataStatus != "fixture" else None
        best_tier_label = None
        best_tier_for_index: dict[int, str] = {}
        for index, (activity, need) in enumerate(zip(dna.activities, kinds)):
            if place.groupOffer:
                if index in place.groupOffer.matchedIndices:
                    place.activityMatches.append(ActivityMatch(activityIndex=index, score=9, matchedTags=[]))
                continue
            if index in grouped:
                continue
            if need == "transit":
                continue
            activity_tags = set(activity.tags)
            matched = activity_tags & place_tags
            act_profile = classify_activity_profile(activity, dna.mood)
            tier_score, tier_label = (
                hierarchical_similarity(act_profile, place_profile)
                if place_profile is not None else (0.0, "")
            )
            if place.dataStatus != "fixture" and not need and place_profile is not None and act_profile.domain and place_profile.domain and tier_score == 0:
                continue
            if need:
                romantic_viewpoint = need == "beach" and tier_score >= 5.5 and ("sea_view" in place_profile.settings or "sunset" in place_profile.time_contexts or "romantic" in place_profile.moods)
                if need != kind and (need, kind) not in {("restaurant", "seafood"), ("shopping", "market")} and not romantic_viewpoint:
                    continue
                if not romantic_viewpoint:
                    matched.add(need)
                    activity_tags.add(need)
            elif kind in {"cafe", "restaurant", "seafood", "shopping", "market"} and (
                act_profile.domain not in {None, "dining", "shopping"} or tier_score < 6.0
            ):
                continue
            if matched or tier_score > 0:
                score = (10 * len(matched) / len(activity_tags)) if matched else 0.0
                if need == kind and need is not None:
                    score = max(8 if need in {"seafood", "beach", "market"} else 7, score)
                elif need:
                    score = min(6, score)
                if tier_score > 0:
                    score = max(score, tier_score) if place.dataStatus == "fixture" else tier_score
                    if tier_label:
                        best_tier_for_index[index] = tier_label
                if place.dataStatus != "fixture":
                    bonus = _activity_specificity_bonus(place, activity)
                    if tier_score > 0:
                        score = min(10.0, score + min(1.0, bonus * 0.8))
                    else:
                        cap = 8.0 if bonus >= 0.7 else 4.0
                        score = min(10.0, min(cap, score) + bonus)
                is_bike_rental = bool(re.search(r"\b(cho thue xe dap|thue xe dap|bicycle rental|bike rental)\b", plain(place.name)))
                has_landmark_act = bool(re.search(r"\b(thap|eiffel|landmark|quang truong|tuong dai|bieu tuong|check in|checkin)\b", plain(activity.name)))
                if is_bike_rental and has_landmark_act:
                    score = min(score, 4.5)
                place.activityMatches.append(ActivityMatch(
                    activityIndex=index, score=round(score, 2),
                    matchedTags=sorted(matched),
                ))
        best = max(place.activityMatches, key=lambda match: match.score, default=None)
        if best is not None:
            best_tier_label = best_tier_for_index.get(best.activityIndex)
        if best is None:
            fallback_tags = priorities if dna.activities else wanted
            vibe = len(fallback_tags & place_tags) / max(1, len(fallback_tags))
        else:
            vibe = best.score / 10
            if priorities:
                vibe = 0.8 * vibe + 0.2 * len(priorities & place_tags) / len(priorities)
        cost = trip_price(place.price, prefs.travelers)
        price = cost[1] if cost else None
        price_confidence = 1.0
        if not prefs.budgetHard and price is None:
            if place.groupOffer:
                price = place.groupOffer.startingPriceVnd if place.groupOffer.priceUnit != "unknown" else None
                if price is not None and place.groupOffer.priceUnit == "person":
                    price *= prefs.travelers
            elif reported := trip_price(place.reportedSpend, prefs.travelers):
                price = reported[1]
                price_confidence = 0.65
        # Unknowns have no positive evidence, rather than being interpreted as free or unrated=5.
        price_score = price_confidence * max(0, 1 - price / prefs.budgetVnd) if price is not None else 0
        rating = place.groupOffer.rating if place.groupOffer else place.rating
        count = (place.groupOffer.ratingCount if place.groupOffer else place.ratingCount) or 0
        if rating is not None:
            if count <= 100:
                volume_factor = 0.85 * (math.log1p(count) / math.log1p(100))
            else:
                volume_factor = 0.85 + 0.15 * min(1.0, math.log1p(count - 100) / math.log1p(1900))
            review = (rating / 5) * volume_factor
        else:
            review = 0
        if rating is None and place.touristQuality is not None:
            review = round(0.25 * (place.touristQuality / 10.0), 3)
        distance = (
            place.distanceFromDestinationMeters
            if prefs.tripEnd == "destination" and place.distanceFromDestinationMeters is not None
            else place.distanceFromOriginMeters
        )
        proximity = max(0, 1 - distance / (prefs.maxOneWayKm * 1000)) if distance is not None else 0
        place.scoreBreakdown = {"vibe": round(vibe, 3), "price": round(price_score, 3), "reviews": round(review, 3), "proximity": round(proximity, 3)}
        base_score = sum(place.scoreBreakdown[key] * weight for key, weight in weights.items()) / total * 100
        if place.touristQuality is not None:
            base_score = base_score + (place.touristQuality - 5.0) * 1.5
        if place.dataStatus != "fixture" and not wants_lowkey:
            if rating is not None and rating >= 4.2 and count >= 500:
                base_score += 5.0
            elif rating is not None and rating >= 4.0 and count >= 100:
                base_score += 3.5
            elif rating is None or count < 10:
                base_score -= 7.0
            if re.search(r"\b(doi dien|take away|quan nuoc)\b", plain(place.name)):
                base_score -= 10.0
        base_score = max(0.0, min(100.0, base_score))
        place.score = round(base_score, 1)
        matched = best.matchedTags if best else sorted(overlap if not dna.activities else priorities & place_tags)
        labels = ", ".join(TAG_LABELS[tag] for tag in matched if tag in TAG_LABELS)
        if place.groupOffer is not None:
            place.reasons = ["Các bước được xác nhận trong cùng gói trải nghiệm."]
        elif best is not None:
            detail_parts = [p for p in (best_tier_label, labels if not best_tier_label else "") if p]
            suffix = f" ({'; '.join(detail_parts)})." if detail_parts else "."
            place.reasons = [f"Khớp hoạt động “{dna.activities[best.activityIndex].name}”{suffix}"]
        else:
            place.reasons = [f"Khớp trải nghiệm {labels}." if labels else "Chưa có đủ dữ liệu để so khớp trải nghiệm."]
        if price is None:
            place.reasons.append("Chưa có giá tham khảo.")
    return sorted(candidates, key=lambda p: (-p.score, p.canonicalId))
