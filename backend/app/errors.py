class PlannerError(Exception):
    def __init__(self, code: str, message: str, status: int = 409, details=None):
        self.code, self.message, self.status = code, message, status
        self.details = details or []
        super().__init__(message)
