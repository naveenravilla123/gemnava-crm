"""Small error type shared by the API and domain helpers."""


class ApiError(Exception):
    """An error that maps to an HTTP JSON response."""

    def __init__(self, status, message, fields=None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.fields = fields or {}

    def to_dict(self):
        data = {"error": self.message}
        if self.fields:
            data["fields"] = self.fields
        return data
