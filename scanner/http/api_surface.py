"""Compatibility namespace re-exported by :mod:`scanner.api`.

Route modules resolve shared services through ``scanner.api`` at call time, and
tests replace those names there.  Keeping the imports here lets ``api.py`` stay a
thin entry point while preserving that namespace.
"""

# ruff: noqa: F401

import hashlib as hashlib
import json
import logging
import math
import os
import shutil as shutil
import time
import unicodedata
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Event, Lock, Thread, current_thread
from typing import Literal
from urllib.parse import quote as quote
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, TypeAdapter, ValidationError, model_validator
from sqlalchemy.orm import Session
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse

from scanner import __version__
from scanner.credits.credits_detector import default_configuration
from scanner.db import MediaItemRow as MediaItemRow
from scanner.db import get_db, get_session_factory, init_db
from scanner.entry import scan_worker_command
from scanner.formats.edl import EdlParseError
from scanner.http.api_http import (
    PrefixRoutingMiddleware,
    RequestLoggingMiddleware,
    _default_deployment_snapshot,
    active_deployment_snapshot,
    configure_http_service,
    cors_options,
)
from scanner.http.api_key_api import router as api_key_users_router
from scanner.http.archive_api import router as archive_router
from scanner.http.audit_history_api import router as audit_history_router
from scanner.http.auth_api import router as authentication_router
from scanner.http.backup_api import router as backup_router
from scanner.http.backup_schedule_api import router as backup_schedule_router
from scanner.http.community_api import router as community_router
from scanner.http.deployment_api import router as deployment_router
from scanner.http.filter_policy_api import router as filter_policy_router
from scanner.http.jellyfin_accounts_api import router as jellyfin_accounts_router
from scanner.http.jellyfin_login_api import router as jellyfin_login_router
from scanner.http.jellyfin_quick_connect_api import router as jellyfin_quick_connect_router
from scanner.http.macos_dock_api import router as macos_dock_router
from scanner.http.openapi import configure_api_documentation
from scanner.http.restart_api import router as restart_router
from scanner.http.review_policy_errors import install_review_policy_errors
from scanner.http.setup_restore_api import router as setup_restore_router
from scanner.http.users_routes import ROUTERS as USERS_ROUTERS
from scanner.integrations.jellyfin import JellyfinClient, JellyfinError
from scanner.integrations.jellyfin_server_url import normalize_server_url as normalize_server_url
from scanner.mcf import (
    MAX_CONTENT_BYTES as MAX_MCF_CONTENT_BYTES,
)
from scanner.mcf import (
    McfParseError,
    McfParseIssue,
    parse_mcf_content_with_recovery,
)
from scanner.model_acquisition import (
    AcquisitionCancelled,
    AcquisitionError,
    get_acquisition_service,
)
from scanner.modeling.model_acquisition_authority import request_server
from scanner.models import MCF_CATEGORY_FAMILY_LABELS as MCF_CATEGORY_FAMILY_LABELS
from scanner.models import MCF_CATEGORY_REGISTRY as MCF_CATEGORY_REGISTRY
from scanner.models import (
    CreditsAcceptanceRequest,
    CreditsAcceptanceResult,
    CreditsDetectionStartRequest,
    CreditsDetectionStartResult,
    CreditsModelConsent,
    CreditsModelConsentRequest,
    EdlImportOptions,
    EdlImportResult,
    ExportFormat,
    ExportStatus,
    JellyfinMediaItem,
    McfImportIssue,
    McfImportOptions,
    McfImportResult,
    RequestValidationErrorResponse,
    ReviewError,
    ReviewErrorDetail,
    ReviewMcfDocument,
    Scan,
    ScanMode,
    ScanName,
    ScanQueueItem,
)
from scanner.models import FilterCandidateSearchResult as FilterCandidateSearchResult
from scanner.models import FilterDefaultsApplyRequest as FilterDefaultsApplyRequest
from scanner.models import FilterDefaultsApplyResult as FilterDefaultsApplyResult
from scanner.models import FilterDefaultsSettings as FilterDefaultsSettings
from scanner.models import FilterDefaultsUpdate as FilterDefaultsUpdate
from scanner.models import JellyfinLibrary as JellyfinLibrary
from scanner.models import JellyfinMediaPage as JellyfinMediaPage
from scanner.models import JellyfinSettings as JellyfinSettings
from scanner.models import JellyfinSettingsUpdate as JellyfinSettingsUpdate
from scanner.models import LibraryReviewCreate as LibraryReviewCreate
from scanner.models import McfMetadataSeedCandidate as McfMetadataSeedCandidate
from scanner.models import McfPreflight as McfPreflight
from scanner.models import McfRegistry as McfRegistry
from scanner.models import McfWorkType as McfWorkType
from scanner.models import PathMapping as PathMapping
from scanner.models import PathMappingCreate as PathMappingCreate
from scanner.models import PathMappingReorder as PathMappingReorder
from scanner.models import PathMappingUpdate as PathMappingUpdate
from scanner.models import PathResolution as PathResolution
from scanner.models import ReviewDuplicate as ReviewDuplicate
from scanner.models import ReviewExportRequest as ReviewExportRequest
from scanner.models import ReviewExportResponse as ReviewExportResponse
from scanner.models import ReviewRename as ReviewRename
from scanner.models import ReviewRetimeRequest as ReviewRetimeRequest
from scanner.models import ReviewRetimeResult as ReviewRetimeResult
from scanner.models import ReviewSave as ReviewSave
from scanner.models import SavedReview as SavedReview
from scanner.models import SavedReviewSummary as SavedReviewSummary
from scanner.models import ScanAssociationUpdate as ScanAssociationUpdate
from scanner.models import ScanCapabilities as ScanCapabilities
from scanner.models import ScanFindings as ScanFindings
from scanner.models import ScanMatch as ScanMatch
from scanner.models import ScanMatchSearch as ScanMatchSearch
from scanner.models import ScanModelCapability as ScanModelCapability
from scanner.models import ScanNameUpdate as ScanNameUpdate
from scanner.models import ScanQueueReorder as ScanQueueReorder
from scanner.models import ScanReferences as ScanReferences
from scanner.pipeline.frames import get_video_duration
from scanner.repository import (
    CreditsAcceptanceError,
    CreditsRouteError,
    McfImportTimingError,
    MediaRuntimeUnavailable,
    accept_credits_detection,
    create_scan,
    delete_library_item_export,
    enqueue_scan,
    find_active_credits_detection,
    get_active_scan_queue_item,
    get_credits_detection,
    get_jellyfin_credentials,
    get_next_scan_queue,
    get_saved_review,
    get_scan,
    get_scan_queue_item_by_scan_id,
    import_edl_as_saved_review,
    import_mcf_as_saved_review,
    is_scan_cancellation_requested,
    list_scan_queue,
    mark_orphaned_scan_workers,
    mark_scan_orphaned,
    media_item_export_status,
    record_jellyfin_connection,
    record_scan_worker_process,
    recover_cancelled_scan_queue_items,
    recover_interrupted_credits_model_acquisitions,
    recover_terminal_scan_queue_items,
    remove_scan_queue_item,
    render_credits_detection_preview,
    reserve_scan_worker,
    resolve_local_path,
    scan_worker_process,
    scanning_scan_worker_processes,
    update_credits_detection_configuration,
    update_scan_progress,
    update_scan_status,
    upsert_media_item,
)
from scanner.repository import FilterSettingsRevisionConflict as FilterSettingsRevisionConflict
from scanner.repository import IncompleteMcfReview as IncompleteMcfReview
from scanner.repository import McfMetadataSourceRequired as McfMetadataSourceRequired
from scanner.repository import ReviewMediaUnavailable as ReviewMediaUnavailable
from scanner.repository import ReviewMembershipError as ReviewMembershipError
from scanner.repository import ReviewRetimeError as ReviewRetimeError
from scanner.repository import ReviewRevisionConflict as ReviewRevisionConflict
from scanner.repository import ScanReferencedError as ScanReferencedError
from scanner.repository import associate_scans_with_media_item as associate_scans_with_media_item
from scanner.repository import (
    associated_scan_ids_for_media_item as associated_scan_ids_for_media_item,
)
from scanner.repository import cancel_scan_queue_item as cancel_scan_queue_item
from scanner.repository import create_path_mapping as create_path_mapping
from scanner.repository import create_saved_review as create_saved_review
from scanner.repository import delete_path_mapping as delete_path_mapping
from scanner.repository import delete_saved_review as delete_saved_review
from scanner.repository import delete_scan as delete_scan
from scanner.repository import duplicate_saved_review as duplicate_saved_review
from scanner.repository import export_saved_review_edl as export_saved_review_edl
from scanner.repository import export_saved_review_mcf as export_saved_review_mcf
from scanner.repository import find_filter_candidates as find_filter_candidates
from scanner.repository import get_jellyfin_settings as get_jellyfin_settings
from scanner.repository import get_scan_findings as get_scan_findings
from scanner.repository import get_scan_references as get_scan_references
from scanner.repository import (
    get_structured_filter_defaults_settings as get_structured_filter_defaults_settings,
)
from scanner.repository import library_item_export_statuses as library_item_export_statuses
from scanner.repository import (
    library_item_version_export_statuses_for_items as library_item_version_export_statuses_for_items,  # noqa: E501
)
from scanner.repository import list_path_mappings as list_path_mappings
from scanner.repository import list_saved_reviews as list_saved_reviews
from scanner.repository import list_scan_history as list_scan_history
from scanner.repository import list_scans_for_library_item as list_scans_for_library_item
from scanner.repository import preflight_saved_review_mcf as preflight_saved_review_mcf
from scanner.repository import rename_saved_review as rename_saved_review
from scanner.repository import rename_scan as rename_scan
from scanner.repository import (
    render_saved_review_filter_preview as render_saved_review_filter_preview,
)
from scanner.repository import reorder_path_mappings as reorder_path_mappings
from scanner.repository import reorder_scan_queue as reorder_scan_queue
from scanner.repository import resume_orphaned_scan as resume_orphaned_scan
from scanner.repository import retime_saved_review_draft as retime_saved_review_draft
from scanner.repository import save_saved_review as save_saved_review
from scanner.repository import update_filter_defaults_settings as update_filter_defaults_settings
from scanner.repository import update_jellyfin_settings as update_jellyfin_settings
from scanner.repository import update_path_mapping as update_path_mapping
from scanner.runtime.application_paths import application_url as application_url
from scanner.runtime.process_control import (
    GRACEFUL_STOP_TIMEOUT,
    ProcessControl,
    WorkerIdentity,
    cleanup_worker_control_endpoint,
)
from scanner.runtime.production_frontend import ProductionFrontendMiddleware, configure_frontend
from scanner.runtime.runtime_logging import configure_runtime_logging, set_scanner_log_level
from scanner.runtime.runtime_paths import ensure_user_private_directory
from scanner.security.access.request_access import install_access_errors
from scanner.security.api_key_crypto import load_api_key_wrap_key
from scanner.security.api_keys import seal_plaintext_api_keys
from scanner.security.audit.authentication import (
    sessions_revoked_by_key_change as record_key_change_revocation,
)
from scanner.security.audit.store import run_retention as run_audit_retention
from scanner.security.auth_audit import AuditContext, AuthenticationAuditLogger, new_request_id
from scanner.security.auth_crypto import load_csrf_encryption_key
from scanner.security.auth_policy import AuthPolicyMiddleware
from scanner.security.auth_repository import (
    cleanup_expired_sessions,
    revoke_sessions_with_other_csrf_key_id,
    setup_required,
)
from scanner.settings.capabilities import (
    DEFAULT_AUDIO_FILTER,
    DEFAULT_AUDIO_MODEL,
    DEFAULT_QWEN_MODEL,
    SUPPORTED_AUDIO_FILTER_SELECTIONS,
    SUPPORTED_AUDIO_MODELS,
    SUPPORTED_QWEN_MODELS,
    SUPPORTED_VIDEO_MODELS,
    qwen_enrichment_capability,
    require_available,
)
from scanner.settings.capabilities import QWEN_MODEL_DISPLAY_NAMES as QWEN_MODEL_DISPLAY_NAMES
from scanner.settings.capabilities import SUPPORTED_AUDIO_FILTERS as SUPPORTED_AUDIO_FILTERS
from scanner.settings.capabilities import current_environment as current_environment
from scanner.settings.capabilities import default_video_model as default_video_model
from scanner.settings.capabilities import model_capabilities as model_capabilities
from scanner.settings.config import settings
from scanner.settings.deployment_config import (
    DeploymentSnapshot,
    DeploymentStore,
    resolve_deployment_snapshot,
)
from scanner.settings.diagnostics import (
    DiagnosticsError,
    DiagnosticsPreferences,
    load_diagnostics_preferences,
    read_log_tail,
    save_diagnostics_preferences,
)
from scanner.settings.filter_defaults import apply_filter_defaults as apply_filter_defaults
