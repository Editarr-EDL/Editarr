"""Protected restart endpoints; acknowledgment precedes control-channel commit."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from scanner.models import RestartCapability
from scanner.security.access.capability_ids import Capability as C
from scanner.security.audit.actions import AuditAction
from scanner.security.auth_origin import PublicOrigin
from scanner.settings.deployment_config import (
    DeploymentConfigurationError,
    DeploymentConfigurationUnavailable,
    DeploymentSnapshot,
)
from scanner.settings.deployment_model import LOOPBACK_HOST

from .deployment_api import (
    _next_start_snapshot,
    _restart_capability,
    _store,
    _unavailable_response,
)
from .operations_access import Operator, operation

router = APIRouter()


def _reconnect_base(request: Request, snapshot: DeploymentSnapshot) -> str:
    """Return where this browser should reconnect after the next service starts.

    When both the active and next services use the localhost default and the next
    one listens beyond loopback, the browser's address (such as this computer's LAN
    IP) still reaches it, so keep that address. Any other transition, such as
    clearing an HTTPS Base URL, must use the resolved next-start Base URL.
    """

    origin = getattr(request.state, "authentication_origin", None)
    active = getattr(request.app.state, "deployment_snapshot", None)
    if (
        snapshot.base_url_source != "local_default"
        or getattr(active, "base_url_source", None) != "local_default"
        or snapshot.bind_host == LOOPBACK_HOST
        or not isinstance(origin, PublicOrigin)
    ):
        return snapshot.base_url
    return PublicOrigin(origin.scheme, origin.host, snapshot.listening_port).serialized


@router.get(
    "/api/system/restart",
    response_model=RestartCapability,
    dependencies=[Depends(operation(C.SYSTEM_RESTART))],
)
def get_restart(request: Request):
    return _restart_capability(request)


@router.post("/api/system/restart", status_code=202)
def post_restart(
    request: Request,
    caller: Operator = Depends(operation(C.SYSTEM_RESTART, AuditAction.RESTART)),
):
    """Validate a restart request and ask the controller to activate pending settings."""
    client = getattr(request.app.state, "restart_client", None)
    if client is None:
        capability = _restart_capability(request)
        detail = (
            "In-app restart is unavailable under Uvicorn development reload; "
            "use file reload or restart the development command"
            if capability.reason == "development_reload"
            else "Restart Editarr requires the standalone editarr launcher"
        )
        return JSONResponse(
            status_code=409,
            content={
                "code": "restart_unsupported",
                "detail": detail,
            },
        )
    try:
        snapshot = _next_start_snapshot(request, _store().read())
    except (DeploymentConfigurationError, DeploymentConfigurationUnavailable):
        return _unavailable_response()
    error = client.reserve()
    if error:
        return JSONResponse(
            status_code=503 if error == "restart_unavailable" else 409,
            content={
                "code": error,
                "detail": (
                    "The standalone controller is unavailable"
                    if error == "restart_unavailable"
                    else "A restart is already in progress"
                ),
            },
        )
    request.scope["editarr.restart_after_response"] = client.commit
    request.scope["editarr.restart_cancel_response"] = client.cancel
    caller.record(AuditAction.RESTART, {})
    return JSONResponse(
        status_code=202,
        content={
            "status": "accepted",
            "target_generation": client.capability.target_generation,
            "reconnect_url": f"{_reconnect_base(request, snapshot)}/#/settings/general",
        },
    )
