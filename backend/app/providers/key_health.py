import time

_COOLDOWNS: dict[tuple[str, str, str], float] = {}
_RR_INDEX: dict[tuple[str, str], int] = {}


def _cooldown_until(provider: str, key: str, scope: str = "default") -> float:
    now = time.monotonic()
    until = max(
        _COOLDOWNS.get((provider, key, scope), 0.0),
        _COOLDOWNS.get((provider, "*", scope), 0.0),
        _COOLDOWNS.get((provider, key, "*"), 0.0),
    )
    if until <= now:
        _COOLDOWNS.pop((provider, key, scope), None)
        return 0.0
    return until


def is_cooled_down(provider: str, key: str, *, scope: str = "default") -> bool:
    return _cooldown_until(provider, key, scope) > time.monotonic()


def mark_cooldown(provider: str, key: str, seconds: float, *, scope: str = "default") -> None:
    if seconds <= 0:
        return
    until = time.monotonic() + seconds
    prev = _COOLDOWNS.get((provider, key, scope), 0.0)
    if until > prev:
        _COOLDOWNS[(provider, key, scope)] = until


def mark_healthy(provider: str, key: str, *, scope: str = "default") -> None:
    _COOLDOWNS.pop((provider, key, scope), None)
    _COOLDOWNS.pop((provider, "*", scope), None)


def ordered_keys(
    provider: str, keys: list[str], *, scope: str = "default", offset: int | None = None,
) -> list[str]:
    clean = [k for k in keys if isinstance(k, str)]
    if not clean:
        return []
    if len(clean) == 1:
        return clean
    if offset is None:
        rr_key = (provider, scope)
        idx = _RR_INDEX.get(rr_key, 0) % len(clean)
        _RR_INDEX[rr_key] = (idx + 1) % len(clean)
    else:
        idx = offset % len(clean)
    rotated = clean[idx:] + clean[:idx]
    now = time.monotonic()
    healthy = [k for k in rotated if _cooldown_until(provider, k, scope) <= now]
    cooling = sorted(
        [k for k in rotated if _cooldown_until(provider, k, scope) > now],
        key=lambda k: _cooldown_until(provider, k, scope),
    )
    return healthy + cooling


def reset_health() -> None:
    _COOLDOWNS.clear()
    _RR_INDEX.clear()
