import math

from app.schemas import Preferences, Price


def transport_cost(prefs: Preferences, distance_meters: int) -> int | None:
    if prefs.travelMode == "WALK":
        return 0
    transport = prefs.transport
    if transport is None or transport.method == "self":
        return None
    if transport.method == "rental":
        if transport.fuelLitersPer100Km is None or transport.fuelVndPerLiter is None or transport.rentalVndPerDay is None:
            return None
        fuel = distance_meters * transport.fuelLitersPer100Km * transport.fuelVndPerLiter / 100_000
        amount = fuel + transport.rentalVndPerDay * prefs.days
    elif transport.fareVnd is not None:
        amount = transport.fareVnd
    elif transport.fareVndPerKm is not None:
        amount = distance_meters * transport.fareVndPerKm / 1000
    else:
        return None
    return math.ceil(amount + transport.extraVnd)


def trip_price(price: Price | None, travelers: int) -> tuple[int, int] | None:
    """Convert a complete visit price to a group total."""
    if price is None or price.minVnd is None or price.maxVnd is None or price.unit not in {"person", "group"}:
        return None
    units = travelers if price.unit == "person" else 1
    return price.minVnd * units, price.maxVnd * units
