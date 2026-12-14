"""Assemble the Editarr FastAPI application, its middleware, and core routers."""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from scanner import __version__
from scanner.runtime.production_frontend import ProductionFrontendMiddleware
from scanner.security.access.request_access import install_access_errors
from scanner.security.auth_policy import AuthPolicyMiddleware
from scanner.settings.config import settings

from .api_errors import scan_name_validation_error
from .api_http import (
    PrefixRoutingMiddleware,
    RequestLoggingMiddleware,
    _default_deployment_snapshot,
    cors_options,
)
from .api_key_api import router as api_key_users_router
from .archive_api import router as archive_router
from .audit_history_api import router as audit_history_router
from .auth_api import router as authentication_router
from .backup_api import router as backup_router
from .backup_schedule_api import router as backup_schedule_router
from .community_api import router as community_router
from .deployment_api import router as deployment_router
from .filter_policy_api import router as filter_policy_router
from .jellyfin_accounts_api import router as jellyfin_accounts_router
from .jellyfin_login_api import router as jellyfin_login_router
from .jellyfin_quick_connect_api import router as jellyfin_quick_connect_router
from .macos_dock_api import router as macos_dock_router
from .openapi import configure_api_documentation
from .restart_api import router as restart_router
from .review_policy_errors import install_review_policy_errors
from .setup_restore_api import router as setup_restore_router
from .users_routes import ROUTERS as USERS_ROUTERS

_CORE_ROUTERS = (
    authentication_router,
    jellyfin_login_router,
    jellyfin_quick_connect_router,
    api_key_users_router,
    audit_history_router,
    archive_router,
    filter_policy_router,
    *USERS_ROUTERS,
    jellyfin_accounts_router,
    backup_router,
    backup_schedule_router,
    community_router,
    setup_restore_router,
    deployment_router,
    macos_dock_router,
    restart_router,
)


def create_app(lifespan: Callable[[FastAPI], AbstractAsyncContextManager[None]]) -> FastAPI:
    """Build the application with its middleware stack and core routers.

    Feature routers that share ``scanner.api`` state are registered afterwards by
    the entry point, in their established order.
    """
    snapshot = _default_deployment_snapshot()
    app = FastAPI(
        title="Editarr",
        version=__version__,
        root_path=snapshot.prefix,
        lifespan=lifespan,
    )
    configure_api_documentation(app)
    app.state.deployment_snapshot = snapshot
    app.state.frontend_assets = None
    install_access_errors(app)
    install_review_policy_errors(app)
    app.add_middleware(CORSMiddleware, **cors_options(snapshot))
    app.add_middleware(AuthPolicyMiddleware, configuration=settings)
    for router in _CORE_ROUTERS:
        app.include_router(router)
    app.add_exception_handler(RequestValidationError, scan_name_validation_error)
    # Prefix routing must remain outermost: the public static layer below it must never
    # create a root copy of a prefixed deployment.  The frontend layer sits ahead of
    # authentication only for its intentionally tiny shell/asset surface.
    app.add_middleware(ProductionFrontendMiddleware)
    app.add_middleware(PrefixRoutingMiddleware)
    app.add_middleware(RequestLoggingMiddleware)
    return app
