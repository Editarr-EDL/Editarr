"""Shared OpenAPI error responses and request-validation handling for the API."""

from fastapi.exceptions import RequestValidationError
from starlette.requests import Request
from starlette.responses import JSONResponse

from scanner.models import RequestValidationErrorResponse, ReviewError, ReviewErrorDetail


async def scan_name_validation_error(request: Request, exc: RequestValidationError):
    """Return useful validation locations without reflecting request values.

    Pydantic includes the complete failing input by default.  That can expose a
    nested scanner-host path, even when the validation error itself belongs to
    the enclosing object.
    """
    path = request.url.path.rstrip("/")
    if path.endswith("/api/credits-detections"):
        return JSONResponse(
            status_code=400,
            content={
                "detail": ReviewErrorDetail(
                    code="invalid_credits_target",
                    message="Credits detection request is invalid",
                ).model_dump(mode="json")
            },
        )
    if "/api/credits-detections/" in path and path.endswith("/accept"):
        boundary_error = any(
            error.get("loc", ())[-1:] == ("accepted_boundary_seconds",) for error in exc.errors()
        )
        return JSONResponse(
            status_code=422 if boundary_error else 400,
            content={
                "detail": ReviewErrorDetail(
                    code=(
                        "invalid_credits_boundary" if boundary_error else "invalid_credits_target"
                    ),
                    message=(
                        "Accepted credits boundary is invalid"
                        if boundary_error
                        else "Credits detection target is invalid"
                    ),
                ).model_dump(mode="json")
            },
        )
    return JSONResponse(
        status_code=422,
        content={
            "detail": [
                {key: error[key] for key in ("type", "loc", "msg") if key in error}
                for error in exc.errors()
            ]
        },
    )


def _review_error_responses(*status_codes: int):
    return {status_code: {"model": ReviewError} for status_code in status_codes}


def _import_error_responses(*status_codes: int):
    responses = _review_error_responses(*status_codes)
    responses[422] = {"model": ReviewError | RequestValidationErrorResponse}
    return responses
