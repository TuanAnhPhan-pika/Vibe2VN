from collections import OrderedDict
import time
from typing import Any

_MISSING = object()


class BoundedTTLCache:
    """In-memory LRU + TTL cache to prevent unbounded growth in long-lived processes."""

    def __init__(self, *, maxsize: int = 512, ttl_seconds: float = 1800.0):
        self.maxsize = max(1, int(maxsize))
        self.ttl_seconds = float(ttl_seconds)
        self._data: OrderedDict[Any, tuple[float, Any]] = OrderedDict()

    def _is_expired(self, expires_at: float, now: float) -> bool:
        return self.ttl_seconds > 0 and now >= expires_at

    def get(self, key: Any, default: Any = None) -> Any:
        entry = self._data.get(key)
        if entry is None:
            return default
        expires_at, value = entry
        if self._is_expired(expires_at, time.monotonic()):
            self._data.pop(key, None)
            return default
        self._data.move_to_end(key)
        return value

    def __contains__(self, key: Any) -> bool:
        return self.get(key, _MISSING) is not _MISSING

    def __getitem__(self, key: Any) -> Any:
        value = self.get(key, _MISSING)
        if value is _MISSING:
            raise KeyError(key)
        return value

    def __setitem__(self, key: Any, value: Any) -> None:
        now = time.monotonic()
        expires_at = (now + self.ttl_seconds) if self.ttl_seconds > 0 else float("inf")
        if key in self._data:
            self._data.move_to_end(key)
        self._data[key] = (expires_at, value)
        while len(self._data) > self.maxsize:
            self._data.popitem(last=False)

    def setdefault(self, key: Any, default: Any = None) -> Any:
        value = self.get(key, _MISSING)
        if value is not _MISSING:
            return value
        self[key] = default
        return default

    def pop(self, key: Any, default: Any = _MISSING) -> Any:
        entry = self._data.pop(key, None)
        if entry is None:
            if default is _MISSING:
                raise KeyError(key)
            return default
        expires_at, value = entry
        if self._is_expired(expires_at, time.monotonic()):
            if default is _MISSING:
                raise KeyError(key)
            return default
        return value

    def clear(self) -> None:
        self._data.clear()

    def __len__(self) -> int:
        now = time.monotonic()
        expired = [k for k, (exp, _) in self._data.items() if self._is_expired(exp, now)]
        for k in expired:
            self._data.pop(k, None)
        return len(self._data)
