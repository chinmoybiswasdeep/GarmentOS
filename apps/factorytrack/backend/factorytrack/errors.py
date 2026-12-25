class DomainError(Exception):
    """A rule refused the request. ``code`` is stable, so clients can branch on it."""

    status = 422

    def __init__(self, code: str, message: str, **detail: object) -> None:
        super().__init__(message)
        self.code, self.message, self.detail = code, message, detail


class NotFound(DomainError):
    status = 404

    def __init__(self, what: str) -> None:
        super().__init__("not_found", f"{what} was not found")


class Conflict(DomainError):
    status = 409


class Forbidden(DomainError):
    status = 403


class Unauthenticated(DomainError):
    status = 401


class Unavailable(DomainError):
    status = 503
