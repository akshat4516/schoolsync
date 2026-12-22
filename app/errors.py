"""Errors a caller can act on. The API layer turns them into application/problem+json."""


class ServiceError(Exception):
    status = 500
    code = "internal_error"
    title = "Something went wrong"

    def __init__(self, detail: str, **extra):
        super().__init__(detail)
        self.detail = detail
        self.extra = extra


class NotFound(ServiceError):
    status, code, title = 404, "not_found", "Not found"


class Invalid(ServiceError):
    status, code, title = 422, "invalid_request", "The request is not valid"


class InvalidSuggestion(Invalid):
    code, title = "invalid_suggestion", "The suggestion is not valid"


class Conflict(ServiceError):
    status, code, title = 409, "conflict", "The request conflicts with the current state"


class NotBuilt(Conflict):
    code, title = "not_built", "This version has no completed build"


class AlreadyApproved(Conflict):
    code, title = "already_approved", "This suggestion is already approved"


class ChecksFailed(Conflict):
    code, title = "checks_failed", "The data checks still fail"


class ActivationRefused(Conflict):
    code, title = "activation_refused", "This version can't be made active"


class Unavailable(ServiceError):
    status, code, title = 503, "unavailable", "The service is busy"
