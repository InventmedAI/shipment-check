class InventMedError(Exception):
    def __init__(self, message: str, *, code: str = "error", status_code: int | None = None):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


class AccessDenied(InventMedError):
    pass


class NotFound(InventMedError):
    pass


class Unavailable(InventMedError):
    pass


class Timeout(InventMedError):
    pass


class SchemaError(InventMedError):
    pass
