"""FastAPI backend and compatibility entry point for Editarr routes.

Route modules look up shared services and state through this module at call time,
so names re-exported here are part of its stable import surface.
"""

# ruff: noqa: F401

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from threading import Event, Lock, Thread

from fastapi import FastAPI

from scanner.http.api_app import create_app
from scanner.http.api_errors import (
    _import_error_responses,
    _review_error_responses,
    scan_name_validation_error,
)
from scanner.http.api_http import _default_deployment_snapshot
from scanner.http.api_surface import *  # noqa: F403 - preserve the shared route namespace
from scanner.modeling.model_acquisition_authority import request_server
from scanner.models import JellyfinMediaItem
from scanner.runtime.process_control import ProcessControl

logger = logging.getLogger(__name__)
PROCESS_CONTROL = ProcessControl()


def _model_tasks() -> dict[str, Thread]:
    """Return the per-process prefetch registry without persisting transient work."""

    tasks = getattr(app.state, "model_prefetch_tasks", None)
    if tasks is None:
        tasks = {}
        app.state.model_prefetch_tasks = tasks
        app.state.model_prefetch_lock = Lock()
    return tasks


def _model_task_lock() -> Lock:
    _model_tasks()
    return app.state.model_prefetch_lock


@asynccontextmanager
async def lifespan(_application: FastAPI) -> AsyncIterator[None]:
    with request_server():
        startup()
        try:
            yield
        finally:
            shutdown()


app = create_app(lifespan)


SCAN_QUEUE_ACTIVATION_LOCK = Lock()
SCAN_QUEUE_PROCESSING_ACTIVE = False


from scanner.http import api_lifecycle  # noqa: E402 - share initialized service state

_secure_data_directory = api_lifecycle._secure_data_directory
_recover_and_start_scan_queue_processing = api_lifecycle._recover_and_start_scan_queue_processing
startup = api_lifecycle.startup
shutdown = api_lifecycle.shutdown
app.state.activate_scan_queue_processing = _recover_and_start_scan_queue_processing


from scanner.http import api_system  # noqa: E402 - register after application construction

app.include_router(api_system.router)

ScanOptions = api_system.ScanOptions
ScanRequest = api_system.ScanRequest
PathResolutionRequest = api_system.PathResolutionRequest
DiagnosticLogSettings = api_system.DiagnosticLogSettings
DiagnosticLogTail = api_system.DiagnosticLogTail
api_get_diagnostic_log_settings = api_system.api_get_diagnostic_log_settings
api_update_diagnostic_log_settings = api_system.api_update_diagnostic_log_settings
api_get_diagnostic_log_tail = api_system.api_get_diagnostic_log_tail


SCAN_QUEUE_WORKER_LOCK = Lock()
SCAN_QUEUE_WORKER_RUNNING = False
SCAN_QUEUE_WORKER_THREAD: Thread | None = None
SCAN_QUEUE_STOP_EVENT = Event()
SCAN_QUEUE_WAKE_EVENT = Event()
LIBRARY_ITEMS_CACHE_LOCK = Lock()
LIBRARY_ITEMS_CACHE: dict[tuple[str, str], list[JellyfinMediaItem]] = {}
JELLYFIN_ITEM_CACHE: dict[tuple[str, str], JellyfinMediaItem] = {}


from scanner.http import api_queue  # noqa: E402 - share initialized application state

_worker_identity = api_queue._worker_identity
_terminate_scan_worker = api_queue._terminate_scan_worker
_recover_failed_scan_launch = api_queue._recover_failed_scan_launch
_stop_discovered_worker = api_queue._stop_discovered_worker
_launch_scan_worker = api_queue._launch_scan_worker
_admit_scan_job = api_queue._admit_scan_job
_scan_queue_worker = api_queue._scan_queue_worker
_start_scan_queue_worker_if_needed = api_queue._start_scan_queue_worker_if_needed


from scanner.http import catalog_api  # noqa: E402 - register after shared API state exists

app.include_router(catalog_api.router)

_test_jellyfin_connection = catalog_api._test_jellyfin_connection
_candidate_jellyfin_credentials = catalog_api._candidate_jellyfin_credentials
api_get_jellyfin_settings = catalog_api.api_get_jellyfin_settings
api_test_jellyfin_settings = catalog_api.api_test_jellyfin_settings
api_update_jellyfin_settings = catalog_api.api_update_jellyfin_settings
api_disconnect_jellyfin = catalog_api.api_disconnect_jellyfin
api_find_filter_candidates = catalog_api.api_find_filter_candidates
api_associate_filter_candidates = catalog_api.api_associate_filter_candidates
api_get_filter_defaults_settings = catalog_api.api_get_filter_defaults_settings
api_update_filter_defaults_settings = catalog_api.api_update_filter_defaults_settings
api_apply_filter_defaults = catalog_api.api_apply_filter_defaults
api_list_jellyfin_libraries = catalog_api.api_list_jellyfin_libraries
_library_sort_value = catalog_api._library_sort_value
_normalized_title = catalog_api._normalized_title
_library_browse_items = catalog_api._library_browse_items
_with_library_item_state = catalog_api._with_library_item_state
_cached_library_items = catalog_api._cached_library_items
_cached_jellyfin_item = catalog_api._cached_jellyfin_item
api_list_jellyfin_library_items = catalog_api.api_list_jellyfin_library_items
api_get_jellyfin_library_item = catalog_api.api_get_jellyfin_library_item
api_list_jellyfin_library_item_children = catalog_api.api_list_jellyfin_library_item_children
api_list_jellyfin_series_seasons = catalog_api.api_list_jellyfin_series_seasons


from scanner.http import scan_create_api, scan_jobs_api  # noqa: E402 - after shared API state

app.include_router(scan_create_api.router)
app.include_router(scan_jobs_api.router)


from scanner.http.audio_tracks_api import router as audio_tracks_router  # noqa: E402

app.include_router(audio_tracks_router)

api_enqueue_scan = scan_create_api.api_enqueue_scan
api_list_scan_queue = scan_jobs_api.api_list_scan_queue


from scanner.http import review_api  # noqa: E402 - register after shared API state exists

app.include_router(review_api.router)

_review_http_error = review_api._review_http_error
_review_mutation_error = review_api._review_mutation_error
_catalog_review_media = review_api._catalog_review_media
_mcf_work_type = review_api._mcf_work_type
_list_catalog_reviews = review_api._list_catalog_reviews
_refresh_saved_review_target = review_api._refresh_saved_review_target
api_list_jellyfin_reviews = review_api.api_list_jellyfin_reviews
api_create_jellyfin_review = review_api.api_create_jellyfin_review
api_get_saved_review = review_api.api_get_saved_review
api_save_saved_review = review_api.api_save_saved_review
api_retime_saved_review = review_api.api_retime_saved_review
api_rename_saved_review = review_api.api_rename_saved_review
api_duplicate_saved_review = review_api.api_duplicate_saved_review
api_delete_saved_review = review_api.api_delete_saved_review
api_saved_review_mute_preview = review_api.api_saved_review_mute_preview
api_saved_review_video_preview = review_api.api_saved_review_video_preview
api_export_saved_review = review_api.api_export_saved_review
api_preflight_saved_review_mcf = review_api.api_preflight_saved_review_mcf
api_export_saved_review_mcf = review_api.api_export_saved_review_mcf


from scanner.http import review_import_api  # noqa: E402 - register after shared API state exists

app.include_router(review_import_api.router)

_safe_import_basename = review_import_api._safe_import_basename
_safe_mcf_import_basename = review_import_api._safe_mcf_import_basename
_ImportMediaUnavailable = review_import_api._ImportMediaUnavailable
_McfImportIssues = review_import_api._McfImportIssues
_import_error_line = review_import_api._import_error_line
_import_target_media = review_import_api._import_target_media
_credits_target_media = review_import_api._credits_target_media
_credits_model_consent = review_import_api._credits_model_consent
_credits_consent_if_required = review_import_api._credits_consent_if_required
api_start_credits_detection = review_import_api.api_start_credits_detection
api_get_credits_detection = review_import_api.api_get_credits_detection
_run_credits_model_acquisition = review_import_api._run_credits_model_acquisition
api_credits_detection_model_consent = review_import_api.api_credits_detection_model_consent
api_accept_credits_detection = review_import_api.api_accept_credits_detection
api_credits_detection_clip = review_import_api.api_credits_detection_clip
_run_edl_import = review_import_api._run_edl_import
_run_mcf_import = review_import_api._run_mcf_import
_mcf_parse_http_error = review_import_api._mcf_parse_http_error
_mcf_import_issues_http_error = review_import_api._mcf_import_issues_http_error
api_import_mcf_upload = review_import_api.api_import_mcf_upload
api_import_edl_upload = review_import_api.api_import_edl_upload


from scanner.http import scan_catalog_api  # noqa: E402 - register after shared API state exists

app.include_router(scan_catalog_api.router)

api_reorder_scan_queue = scan_jobs_api.api_reorder_scan_queue
api_cancel_scan_queue_item = scan_jobs_api.api_cancel_scan_queue_item
api_resume_orphaned_scan = scan_jobs_api.api_resume_orphaned_scan
api_list_scan_history = scan_jobs_api.api_list_scan_history
api_rename_scan = scan_jobs_api.api_rename_scan
api_get_scan_references = scan_jobs_api.api_get_scan_references
api_delete_scan = scan_jobs_api.api_delete_scan
api_get_scan_findings = scan_jobs_api.api_get_scan_findings
api_list_library_item_scans = scan_catalog_api.api_list_library_item_scans
api_library_item_exports = scan_catalog_api.api_library_item_exports
api_delete_library_item_export = scan_catalog_api.api_delete_library_item_export
api_library_item_primary_image = scan_catalog_api.api_library_item_primary_image
api_list_path_mappings = scan_catalog_api.api_list_path_mappings
api_create_path_mapping = scan_catalog_api.api_create_path_mapping
api_update_path_mapping = scan_catalog_api.api_update_path_mapping
api_delete_path_mapping = scan_catalog_api.api_delete_path_mapping
api_reorder_path_mappings = scan_catalog_api.api_reorder_path_mappings
api_resolve_path_mapping = scan_catalog_api.api_resolve_path_mapping
api_capabilities = scan_catalog_api.api_capabilities
api_mcf_registry = scan_catalog_api.api_mcf_registry


from scanner.http import model_storage_api  # noqa: E402 - register after the application exists

app.include_router(model_storage_api.router)

ModelActionResult = model_storage_api.ModelActionResult
ModelPrefetchRequest = model_storage_api.ModelPrefetchRequest
ModelStorageStatus = model_storage_api.ModelStorageStatus
artifact_ids_for_backend = model_storage_api.artifact_ids_for_backend
_model_storage_status = model_storage_api._model_storage_status
_model_error = model_storage_api._model_error
_model_code_error = model_storage_api._model_code_error
_backend_is_available = model_storage_api._backend_is_available
_active_model_backends = model_storage_api._active_model_backends
api_model_storage = model_storage_api.api_model_storage
api_prefetch_model = model_storage_api.api_prefetch_model
api_cancel_model_download = model_storage_api.api_cancel_model_download
api_remove_model = model_storage_api.api_remove_model
