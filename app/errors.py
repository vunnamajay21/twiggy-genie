"""Errors that are safe to show to a user or an assistant."""


class TwiggyError(Exception):
    """`code` is for programs, `message` is for people, `status` is the HTTP status."""

    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
