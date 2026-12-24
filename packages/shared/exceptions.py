"""Domain errors. `code` is stable for clients; `message` is safe to show to users."""


class PMSError(Exception):
    code = "error"
    status = 400

    def __init__(self, message: str, **details):
        super().__init__(message)
        self.message = message
        self.details = details


class InvalidPDFError(PMSError):
    code = "invalid_pdf"


class PasswordRequiredError(PMSError):
    code = "password_required"
    status = 423


class FontError(PMSError):
    code = "font_error"


class FontEmbeddingForbidden(FontError):
    code = "font_embedding_forbidden"


class OperationError(PMSError):
    code = "operation_failed"
    status = 422


class OCRUnavailable(PMSError):
    code = "ocr_unavailable"
    status = 503


class NotFound(PMSError):
    code = "not_found"
    status = 404


class LimitExceeded(PMSError):
    code = "limit_exceeded"
    status = 413


class JobCancelled(Exception):
    """Raised from progress callbacks to unwind a running job."""
