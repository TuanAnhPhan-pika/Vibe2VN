import asyncio
import json
from collections import defaultdict

from app.domain.experience import load_taxonomy, venue_kind
from app.providers.cache import BoundedTTLCache
from app.providers.http import ProviderHTTP
from app.providers.key_health import is_cooled_down
from app.schemas import Place
from app.services.gemini_vision import request_gemini_json
from app.services.groq_vision import request_groq_json

_PLACE_TAG_CACHE = BoundedTTLCache(maxsize=512, ttl_seconds=3600)

_TAGGER_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "features": {"type": "array", "items": {"type": "string"}},
                    "quality": {"type": "number"},
                },
                "required": ["id", "features", "quality"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["items"],
    "additionalProperties": False,
}


def _taxonomy_prompt_catalog() -> tuple[str, str]:
    data = load_taxonomy()
    grouped: dict[str, list[str]] = {cat: [] for cat in data["categories"]}
    for sub, spec in data["subcategories"].items():
        grouped.setdefault(spec["category"], []).append(sub)
    sub_catalog = "; ".join(f"{cat}: {', '.join(subs)}" for cat, subs in grouped.items() if subs)
    facet_catalog = "; ".join(
        f"{grp}: {', '.join(vals.keys())}"
        for grp, vals in data["facets"].items()
    )
    return sub_catalog, facet_catalog


_SUB_CATALOG, _FACET_CATALOG = _taxonomy_prompt_catalog()

_TAGGER_INSTRUCTIONS = (
    "You are a Vietnam travel place classifier. For each destination place in the input list, assign "
    "accurate Faceted Hierarchical DNA tags in English snake_case matching the exact same taxonomy used for travel videos:\n"
    f"1) 1-2 hierarchy paths '<category>.<subcategory>.<specific_activity>' using ONLY canonical <category> and <subcategory> slugs: {_SUB_CATALOG}\n"
    f"2) Detailed independent facets '<facet_group>:<value>' from: {_FACET_CATALOG}\n"
    "Always include relevant mood, view, setting, aesthetic, purpose, and time_context facets (e.g., for theme parks/wonderlands include entertainment.amusement, mood:excited/wonder/playful, aesthetic:colorful/artistic; for night markets include shopping.local_market, time_context:evening, time_context:night, crowd_level:crowded; for acoustic/live-music hill cafes include entertainment.live_music or dining.cafe_dessert, view:mountain_view/valley_view, time_context:sunset/evening). "
    "3) 'quality': a tourist appeal score from 1 to 10 (1-3 for non-tourist offices, universities, schools, government centers, generic grocery/convenience stores; 4-6 for ordinary local eateries; 7-10 for iconic landmarks, famous scenic cafes, top theme parks, signature local dining, vibrant night markets/bars). "
    "Use your knowledge of famous Vietnamese tourist attractions, landmarks, theme parks, cafes, and restaurants when the provider category is generic. "
    "Return JSON matching the schema with the exact same 'id' strings."
)


def _select_diverse_places(uncached: list[Place], max_places: int) -> list[Place]:
    if len(uncached) <= max_places:
        return uncached
    buckets: dict[str, list[Place]] = defaultdict(list)
    for place in uncached:
        key = venue_kind(place) or place.category.split(".")[0] or "other"
        buckets[key].append(place)
    selected: list[Place] = []
    keys = list(buckets.keys())
    idx = 0
    while len(selected) < max_places:
        added = False
        for k in keys:
            if idx < len(buckets[k]):
                selected.append(buckets[k][idx])
                added = True
                if len(selected) >= max_places:
                    break
        if not added:
            break
        idx += 1
    return selected


def _clean_features(raw_features) -> list[str]:
    if not isinstance(raw_features, list):
        return []
    cleaned: list[str] = []
    for item in raw_features:
        if not isinstance(item, str):
            continue
        token = item.strip().lower()
        if token and " " not in token and ("." in token or ":" in token) and token not in cleaned:
            cleaned.append(token)
    return cleaned[:16]


def _parse_tagger_response(raw: str) -> dict[str, tuple[list[str], float | None]]:
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:].strip()
    payload = json.loads(text)
    result: dict[str, tuple[list[str], float | None]] = {}
    for entry in payload.get("items") or []:
        if isinstance(entry, dict) and isinstance(entry.get("id"), str):
            features = _clean_features(entry.get("features"))
            raw_q = entry.get("quality")
            quality = max(0.0, min(10.0, float(raw_q))) if isinstance(raw_q, (int, float)) and not isinstance(raw_q, bool) else None
            if features or quality is not None:
                result[entry["id"]] = (features, quality)
    return result


async def tag_places_with_ai(places: list[Place], region: str, http, *, max_places: int = 40) -> None:
    """Batch-tag live map places into the shared 71-subcategory / 13-facet taxonomy using AI."""
    if not places or http.settings.demo_provider or not isinstance(http, ProviderHTTP):
        return
    for place in places:
        if not place.experienceFeatures and (cached := _PLACE_TAG_CACHE.get(place.canonicalId)):
            if isinstance(cached, tuple):
                place.experienceFeatures = list(cached[0])
                if place.touristQuality is None:
                    place.touristQuality = cached[1]
            else:
                place.experienceFeatures = list(cached)
    uncached = [
        place for place in places
        if place.dataStatus != "fixture" and not place.experienceFeatures and place.canonicalId not in _PLACE_TAG_CACHE
    ]
    if not uncached:
        return
    batch = _select_diverse_places(uncached, max_places)
    chunks = [batch[i:i + 32] for i in range(0, len(batch), 32)]
    groq_key = getattr(http.settings, "groq_api_key", "")
    chunk_sem = asyncio.Semaphore(2)

    async def _tag_chunk(chunk: list[Place]) -> None:
        async with chunk_sem:
            lines = [
                f"{p.canonicalId} | {p.name} | {p.category} | {p.address[:80]}"
                for p in chunk
            ]
            prompt = f"Điểm đến: {region}\nDanh sách địa điểm:\n" + "\n".join(lines)
            raw: str | None = None
            prefer_groq = getattr(http.settings, "chat_provider", "gemini") == "groq"
            order = ("groq", "gemini") if prefer_groq else ("gemini", "groq")
            for provider in order:
                if raw is not None:
                    break
                if provider == "gemini" and getattr(http.settings, "gemini_api_key", ""):
                    try:
                        raw = await request_gemini_json(
                            [{"text": prompt}], http, _TAGGER_SCHEMA, _TAGGER_INSTRUCTIONS, timeout=18,
                        )
                    except Exception:
                        raw = None
                elif provider == "groq" and groq_key and not is_cooled_down("groq", groq_key):
                    try:
                        raw = await request_groq_json(
                            [{"text": prompt}], http, _TAGGER_SCHEMA, _TAGGER_INSTRUCTIONS, timeout=18, max_tokens=3000,
                        )
                    except Exception:
                        raw = None
            if not raw:
                return
            try:
                parsed = _parse_tagger_response(raw)
            except (ValueError, TypeError):
                return
            for place in chunk:
                if entry := parsed.get(place.canonicalId):
                    features, quality = entry
                    _PLACE_TAG_CACHE[place.canonicalId] = (list(features), quality)
                    place.experienceFeatures = list(features)
                    if quality is not None:
                        place.touristQuality = quality

    try:
        await asyncio.wait_for(
            asyncio.gather(*(_tag_chunk(ch) for ch in chunks), return_exceptions=True),
            timeout=20.0,
        )
    except asyncio.TimeoutError:
        pass
