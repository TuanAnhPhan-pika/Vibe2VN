class FoodyProvider:
    """Extension point only. No crawler is shipped without a licensed data source."""
    def __init__(self, settings):
        self.settings = settings

    def status(self):
        return {"provider": "foody", "status": "unavailable", "enabled": self.settings.foody_enabled, "authorized": self.settings.foody_authorized, "message": "Chưa có connector được cấp phép; không thu thập dữ liệu Foody."}

    async def search_food(self, *args, **kwargs):
        return [], self.status()
