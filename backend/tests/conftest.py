import os
import pytest

os.environ["DEMO_PROVIDER"] = "1"
os.environ["REQUIRE_OPENING_HOURS"] = "1"
os.environ["MAP_PROVIDER"] = "geoapify"

from app.config import Settings, get_settings  # noqa: E402
import app.main as main_module  # noqa: E402

get_settings.cache_clear()
main_module.settings = Settings(demo_provider=True, require_opening_hours=True, map_provider="geoapify")


@pytest.fixture(autouse=True)
def _isolated_demo_settings(monkeypatch):
    monkeypatch.setenv("DEMO_PROVIDER", "1")
    monkeypatch.setenv("REQUIRE_OPENING_HOURS", "1")
    monkeypatch.setenv("MAP_PROVIDER", "geoapify")
    get_settings.cache_clear()
    monkeypatch.setattr(main_module, "settings", Settings(demo_provider=True, require_opening_hours=True, map_provider="geoapify"))
