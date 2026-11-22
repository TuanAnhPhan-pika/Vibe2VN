import math


def rank(candidates, dna, prefs, soft_tags):
    wanted = set(dna.activityTags + dna.aestheticTags + soft_tags)
    weights = prefs.weights.model_dump()
    total = sum(weights.values())
    for place in candidates:
        overlap = wanted & set(place.tags)
        vibe = len(overlap) / max(1, len(wanted))
        price = place.price.maxVnd
        # Unknowns have no positive evidence, rather than being interpreted as free or unrated=5.
        price_score = max(0, 1 - price * prefs.travelers / prefs.budgetVnd) if price is not None else 0
        count = place.ratingCount or 0
        review = (place.rating / 5) * min(1, math.log1p(count) / math.log1p(500)) if place.rating is not None else 0
        proximity = max(0, 1 - (place.distanceFromOriginMeters or 0) / (prefs.maxOneWayKm * 1000))
        place.scoreBreakdown = {"vibe": round(vibe, 3), "price": round(price_score, 3), "reviews": round(review, 3), "proximity": round(proximity, 3)}
        place.score = round(sum(place.scoreBreakdown[key] * weight for key, weight in weights.items()) / total * 100, 1)
        place.reasons = [f"Khớp trải nghiệm: {', '.join(sorted(overlap))}." if overlap else "Chưa có đủ bằng chứng khớp trải nghiệm."]
        if price is None:
            place.reasons.append("Chưa có giá tham khảo.")
    return sorted(candidates, key=lambda p: (-p.score, p.canonicalId))
