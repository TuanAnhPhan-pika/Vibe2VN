import asyncio
import json
import re

from app.domain.experience import activity_kind, venue_kind
from app.providers.http import ProviderHTTP
from app.schemas import ExperienceDNA, Place, Preferences
from app.services.gemini_vision import request_gemini_json
from app.services.groq_vision import request_groq_json
from app.services.intent_parser import plain

_NIGHT_PATTERNS = re.compile(
    r"\b(cho dem|night market|pho dem|cho am phu|bar|pub|lounge|club|nhac song|acoustic|beer club)\b"
)
_MORNING_PATTERNS = re.compile(r"\b(san may|cho noi|binh minh|sunrise)\b")
_SUNSET_PATTERNS = re.compile(r"\b(hoang hon|sunset|chieu ta)\b")

_SEAFOOD_PATTERNS = re.compile(r"\b(hai san|seafood|oc |tom |cua |ghe |muc |ca hoi|hau )\b")
_PORK_PATTERNS = re.compile(
    r"\b(thit heo|heo quay|nem nuong|banh mi xiu mai|xiu mai|bun thit nuong|com tam|suon nuong|cha lua|gio heo|banh cuon|bun cha|pha lau|tiet canh|long heo|banh canh gio)\b"
)
_MEAT_PATTERNS = re.compile(
    r"\b(thit|heo|bo |ga |vit|hai san|seafood|nuong|lau |pho bo|pho ga|bun bo|bun rieu|nem|cha)\b"
)
_VEG_OK_PATTERNS = re.compile(r"\b(chay|vegetarian|vegan|rau|nam|dau hu)\b")
_STEEP_PATTERNS = re.compile(r"\b(leo nui|trekking|thac|dinh nui|doc|bac thang|hang dong)\b")

_MATCH_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "id": {"type": "string"},
                    "vibeScore": {"type": "number"},
                    "dietaryOk": {"type": "boolean"},
                    "accessibilityOk": {"type": "boolean"},
                    "preferredTimeSlot": {
                        "type": "string",
                        "enum": ["early_morning", "morning", "lunch", "afternoon", "sunset", "evening", "night", "any"],
                    },
                    "activityWeight": {"type": "integer"},
                    "visitDurationMinutes": {"type": "integer"},
                    "venueKind": {
                        "type": "string",
                        "enum": ["restaurant", "cafe", "attraction", "park", "market", "shopping", "nightlife", "beach"],
                    },
                    "mealRole": {
                        "type": "string",
                        "enum": ["breakfast", "lunch", "dinner", "all_meals", "snack", "none"],
                    },
                    "touristRelevant": {"type": "boolean"},
                    "reason": {"type": "string"},
                },
                "required": [
                    "id", "vibeScore", "dietaryOk", "accessibilityOk", "preferredTimeSlot",
                    "activityWeight", "visitDurationMinutes", "venueKind", "mealRole", "touristRelevant", "reason",
                ],
            },
        }
    },
    "required": ["items"],
}


def infer_activity_weight(place: Place) -> int:
    if place.visitDurationMinutes >= 210:
        return 3
    if place.visitDurationMinutes >= 150:
        return 2
    return 1


def infer_preferred_time_slot(place: Place) -> str:
    text = plain(f"{place.name} {place.category} {' '.join(place.tags)} {' '.join(place.reasons)}")
    if _NIGHT_PATTERNS.search(text) or "time_context:night" in place.experienceFeatures:
        return "night"
    if _MORNING_PATTERNS.search(text):
        return "early_morning"
    if _SUNSET_PATTERNS.search(text):
        return "sunset"
    return "any"


def violates_dietary(place: Place, constraints: list[str]) -> bool:
    if not constraints:
        return False
    kind = venue_kind(place)
    text = plain(f"{place.name} {place.category} {' '.join(place.tags)}")
    if "no_seafood" in constraints and (kind == "seafood" or _SEAFOOD_PATTERNS.search(text)):
        return True
    if ("no_pork" in constraints or "halal" in constraints) and _PORK_PATTERNS.search(text):
        return True
    if "vegetarian" in constraints and kind in {"restaurant", "seafood"} and not _VEG_OK_PATTERNS.search(text):
        if _MEAT_PATTERNS.search(text) or kind == "seafood":
            return True
    return False


def _norm_unit(val: float) -> float:
    return max(0.0, min(1.0, val / 100.0 if val > 1.0 else val))


def _recompute_score(place: Place, vibe_score: float, prefs: Preferences) -> Place:
    weights = prefs.weights.model_dump()
    total_w = max(1, sum(weights.values()))
    vibe_unit = _norm_unit(vibe_score)
    price_unit = _norm_unit(float(place.scoreBreakdown.get("price", 0.0)))
    reviews_unit = _norm_unit(float(place.scoreBreakdown.get("reviews", 0.0)))
    proximity_unit = _norm_unit(float(place.scoreBreakdown.get("proximity", 0.0)))
    breakdown = {
        **place.scoreBreakdown,
        "vibe": round(vibe_unit, 3),
    }
    weighted = (
        vibe_unit * weights["vibe"]
        + price_unit * weights["price"]
        + reviews_unit * weights["reviews"]
        + proximity_unit * weights["proximity"]
    ) / total_w * 100.0
    weighted = max(0.0, min(100.0, weighted))
    return place.model_copy(update={"scoreBreakdown": breakdown, "score": round(weighted, 1)})


async def semantic_match_places(
    places: list[Place],
    dna: ExperienceDNA,
    prefs: Preferences,
    http,
    locked: set[str],
) -> list[Place]:
    """Tier 2 AI semantic matching (after deterministic hard filters). Falls back safely if LLM fails."""
    if not places:
        return []

    filtered: list[Place] = []
    for place in places:
        inferred_slot = place.preferredTimeSlot or infer_preferred_time_slot(place)
        inferred_weight = max(place.activityWeight, infer_activity_weight(place))
        updated = place.model_copy(
            update={
                "preferredTimeSlot": inferred_slot,
                "activityWeight": inferred_weight,
            }
        )
        if updated.canonicalId not in locked and violates_dietary(updated, prefs.dietaryConstraints):
            continue
        if (
            updated.canonicalId not in locked
            and (prefs.partyComposition and prefs.partyComposition.seniors > 0 or "avoid_steep_walk" in prefs.accessibilityNotes)
            and _STEEP_PATTERNS.search(plain(updated.name))
        ):
            updated = updated.model_copy(update={"score": round(max(0.0, updated.score - 16.0), 2)})
        filtered.append(updated)

    if not filtered:
        filtered = list(places)

    settings = getattr(http, "settings", None)
    can_llm = (
        isinstance(http, ProviderHTTP)
        and settings is not None
        and not settings.demo_provider
        and bool(getattr(settings, "gemini_api_key", "") or getattr(settings, "groq_api_key", ""))
    )
    if not can_llm:
        return sorted(filtered, key=lambda p: (-p.score, p.canonicalId))

    party = prefs.partyComposition
    party_desc = (
        f"{party.adults} người lớn, {party.children} trẻ em, {party.seniors} người già"
        if party else f"{prefs.travelers} người"
    )
    instructions = (
        "Chỉ đánh giá dựa trên danh sách id được cung cấp, không bịa id mới. "
        "Chợ đêm/bar phải là night và mealRole không phải lunch/dinner/all_meals. "
        "vibeScore đánh giá KHÔNG KHÍ & PHONG CÁCH tổng thể của chuyến đi: điểm tham quan thiên nhiên, đồi thông, nông trại, thung lũng, chợ đêm, bar chill hợp không khí chuyến đi phải được chấm cao (65-88), không chỉ dồn điểm cao cho quán cà phê và quán ăn."
    )
    # Split into parallel chunks of 20 places so multi-day pools (44-68 places) never exceed context or truncate JSON.
    chunks = [filtered[i:i + 20] for i in range(0, min(len(filtered), 80), 20)]
    chunk_sem = asyncio.Semaphore(2)

    async def _match_chunk(chunk: list[Place]) -> dict[str, dict]:
        async with chunk_sem:
            candidate_rows = [
                {
                    "id": p.canonicalId,
                    "name": p.name,
                    "category": p.category,
                    "address": (p.address or "")[:60],
                    "rating": p.rating,
                }
                for p in chunk
            ]
            prompt = (
                "Đánh giá mức độ phù hợp và ngữ cảnh thực tế của các địa điểm du lịch sau với hồ sơ chuyến đi.\n"
                f"- Điểm đến: {prefs.region}, đoàn: {party_desc}, nhịp độ: {prefs.pace}\n"
                f"- Mong muốn: {prefs.wishes or 'Địa điểm lớn nổi bật, văn hóa lịch sử, ẩm thực địa phương'}\n"
                f"- Kiêng kị/dị ứng: {', '.join(prefs.dietaryConstraints) or 'không'}\n"
                f"- Cần tránh / không ghé: {', '.join(prefs.avoid) or 'không'}\n"
                f"- Lưu ý di chuyển: {', '.join(prefs.accessibilityNotes) or 'không'}\n"
                f"- Vibe/hoạt động từ video/chat: {', '.join(a.name for a in dna.activities[:6]) or 'tham quan nổi bật'}\n"
                f"Ứng viên (JSON): {json.dumps(candidate_rows, ensure_ascii=False)}\n\n"
                "Trả về JSON {items:[{id, vibeScore(0-100: chấm theo không khí & trải nghiệm tổng thể của chuyến đi; điểm tham quan/thiên nhiên/nông trại/chợ đêm/bar hợp phong cách chấm 65-88, không chỉ ưu ái cafe/quán ăn), dietaryOk(bool: false nếu vi phạm kiêng kị hoặc thuộc nhóm cần tránh như hải sản/ốc/ghẹ/tôm khi tránh hải sản, bar/pub/lounge khi tránh bar, cafe khi tránh cafe), accessibilityOk(bool), "
                "preferredTimeSlot(early_morning|morning|lunch|afternoon|sunset|evening|night|any), "
                "activityWeight(1=nhỏ/vừa,2=lớn~2-3h,3=nửa ngày 4h), "
                "visitDurationMinutes(tượng đài/cầu/check-in 20-30; cafe 45; quán ăn 60-75; bảo tàng/chùa/di tích lớn 90-120; khu du lịch/đảo/công viên giải trí 180-240), "
                "venueKind(restaurant=quán ăn chính|cafe|attraction|park|market|shopping=cửa hàng đặc sản/quà|nightlife=bar/pub/club|beach), "
                "mealRole(all_meals=MẶC ĐỊNH cho hầu hết nhà hàng/quán ăn dùng được cả trưa & tối; breakfast=chỉ quán ăn sáng phở/bún/bánh mì/điểm tâm; lunch=CHỈ khi tên hoặc ngữ cảnh rõ ràng chỉ bán trưa như cơm trưa/ăn trưa; dinner=CHỈ quán chuyên tối/ăn đêm/lẩu nướng tối; snack=ăn vặt/chợ đêm; none=bar/cafe/tham quan/công viên/shop quà), "
                "touristRelevant(bool: false nếu không đáng ghé du lịch hoặc là điểm con trùng bên trong điểm lớn khác trong danh sách), "
                "reason(<=12 từ tiếng Việt)}]}."
            )
            raw: str | None = None
            prefer_groq = getattr(settings, "chat_provider", "gemini") == "groq"
            order = ("groq", "gemini") if prefer_groq else ("gemini", "groq")
            for provider in order:
                if raw is not None:
                    break
                if provider == "gemini" and getattr(settings, "gemini_api_key", ""):
                    try:
                        raw = await request_gemini_json([{"text": prompt}], http, _MATCH_SCHEMA, instructions, timeout=20)
                    except Exception:
                        raw = None
                elif provider == "groq" and getattr(settings, "groq_api_key", ""):
                    try:
                        raw = await request_groq_json([{"text": prompt}], http, _MATCH_SCHEMA, instructions, timeout=20, max_tokens=4096)
                    except Exception:
                        raw = None
            if not raw:
                return {}
            try:
                parsed = json.loads(raw)
                return {
                    str(item.get("id")): item
                    for item in (parsed.get("items") or [])
                    if isinstance(item, dict) and item.get("id")
                }
            except Exception:
                return {}

    try:
        chunk_results = await asyncio.wait_for(
            asyncio.gather(*(_match_chunk(ch) for ch in chunks), return_exceptions=True),
            timeout=25.0,
        )
    except asyncio.TimeoutError:
        chunk_results = []
    by_id: dict[str, dict] = {}
    for res in chunk_results:
        if isinstance(res, dict):
            by_id.update(res)
    if not by_id:
        return sorted(filtered, key=lambda p: (-p.score, p.canonicalId))

    no_seafood = "no_seafood" in set(prefs.dietaryConstraints or [])
    result: list[Place] = []
    for place in filtered:
        row = by_id.get(place.canonicalId)
        if not row:
            result.append(place)
            continue
        if place.canonicalId not in locked and row.get("dietaryOk") is False:
            continue
        existing_vibe_unit = _norm_unit(float(place.scoreBreakdown.get("vibe", 0.5)))
        llm_vibe_unit = _norm_unit(float(row.get("vibeScore", existing_vibe_unit * 100.0)))
        blended_vibe = 0.65 * llm_vibe_unit + 0.35 * existing_vibe_unit
        updated = _recompute_score(place, blended_vibe, prefs)
        if place.canonicalId not in locked and row.get("accessibilityOk") is False:
            updated = updated.model_copy(update={"score": round(max(0.0, updated.score - 15.0), 2)})
        if place.canonicalId not in locked and row.get("touristRelevant") is False:
            updated = updated.model_copy(update={"score": round(max(0.0, updated.score - 20.0), 2)})
        slot = row.get("preferredTimeSlot") or updated.preferredTimeSlot or "any"
        base_weight = infer_activity_weight(updated)
        base_dur = updated.visitDurationMinutes
        raw_dur = row.get("visitDurationMinutes")
        if updated.groupOffer is None and raw_dur is not None:
            parsed_dur = max(20, min(240, int(raw_dur)))
            # Prevent LLM from inflating ordinary hills/markets/cafes into 3-hour half-day anchors.
            max_allowed_dur = 240 if (base_weight >= 2 or base_dur >= 150) else max(base_dur + 30, 90)
            duration_min = min(parsed_dur, max_allowed_dur)
        else:
            duration_min = base_dur
        raw_weight = min(3, max(1, int(row.get("activityWeight") or updated.activityWeight or 1)))
        weight = raw_weight if (base_weight >= 2 or duration_min >= 150) else 1
        ai_kind = row.get("venueKind") or updated.aiVenueKind
        meal_role = row.get("mealRole") or updated.mealRole
        matches = list(updated.activityMatches)
        if ai_kind in {"attraction", "park", "nightlife", "shopping"} and dna.activities:
            matches = [
                m for m in matches
                if m.activityIndex >= len(dna.activities)
                or activity_kind(dna.activities[m.activityIndex]) not in {"restaurant", "seafood"}
            ]
        if no_seafood and dna.activities:
            matches = [
                m for m in matches
                if m.activityIndex >= len(dna.activities)
                or not (
                    _SEAFOOD_PATTERNS.search(plain(dna.activities[m.activityIndex].name))
                    or "cha ca" in plain(dna.activities[m.activityIndex].name)
                )
            ]
        reason = str(row.get("reason") or "").strip()[:120] or None
        updated = updated.model_copy(
            update={
                "preferredTimeSlot": slot,
                "activityWeight": weight,
                "visitDurationMinutes": duration_min,
                "aiVenueKind": ai_kind,
                "mealRole": meal_role,
                "activityMatches": matches,
                "aiMatchReason": reason,
            }
        )
        result.append(updated)

    if not result:
        return sorted(filtered, key=lambda p: (-p.score, p.canonicalId))
    return sorted(result, key=lambda p: (-p.score, p.canonicalId))
