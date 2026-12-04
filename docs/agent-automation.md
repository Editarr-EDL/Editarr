# Automate Editarr

Use the local HTTP API for Editarr application actions and the `editarr` CLI for
host maintenance. For Codex, load the [Editarr skill](../.github/skills/editarr/SKILL.md)
from the checkout. Any HTTP-capable agent can use this guide independently.

## Discover the target and authenticate

1. Use the installation's effective Base URL, including any prefix, such as
   `https://editarr.example.com/editarr`. The default local address is
   `http://localhost:3348`. Use HTTPS for remote requests carrying credentials.
   The prefix belongs on every application request exactly once. A Jellyfin,
   Community, or public website URL identifies a different service.
2. On a fresh installation, complete Jellyfin setup in the app as a Jellyfin
   administrator, or use the first-run setup contract. The first account becomes
   the Editarr owner. For an existing installation, sign in as the account whose
   access the automation should have. [Authentication and first-run setup](api-contract.md#authentication-and-access)
3. Create or reveal the account's key in **My Profile → API Key** and supply it
   from a private secret store on `X-Api-Key`. Each account can have one key.
   Creating a replacement invalidates the previous key for subsequent requests. Keep
   credentials out of URLs, transcripts, shell traces, and saved command lines.
   [Integration API key](api-contract.md#integration-api-key)
4. Fetch the authenticated `/openapi.json` to verify access and get the exact
   methods, paths, and payload schemas for this installation. Use
   `GET /api/system/version` for release and build metadata if permitted.
   `GET /api/auth/status` is a public setup probe that reads browser sessions,
   so it can return `unauthenticated` to a valid key-only client. Browse `/docs`
   in a signed-in browser. For offline discovery, use
   the [public schema snapshot](../website/public/docs/openapi.json) in the
   checkout and verify operation availability against the target before writing.

The API key has the account's current role, overrides, and target-level media
access. An empty list or missing resource can reflect filtered visibility. The
permission matrix describes default authority. The operation can still reject a
particular account, media version, or review. [Default permission matrix](multi-user-permissions.md)

For a browser-only operation, inspect `x-editarr-browser-session` on the OpenAPI
operation. Use a same-origin forms session with one `X-CSRF-Token` from setup,
login, or authenticated status for unsafe requests. Use the key alone for
headless requests. Supplying browser source headers still triggers origin
checks. Some actions also require fresh proof
with a Jellyfin password, including API-key issuance and reveal, permission
changes, account linking or deletion, and ownership transfer. Let the authorized
person enter passwords or approve Jellyfin Quick Connect in the appropriate UI
when user presence is needed. First-run restore uses its own setup flow cookie
and `X-Setup-Restore-Token`. [Browser session rules](api-contract.md#browser-session-csrf-and-origin-rules)

## Inspect the live API and catalog

The following Bash examples require `curl` with `--fail-with-body` and `jq`.
Set `EDITARR_URL` to the chosen Base URL and inject `EDITARR_API_KEY` privately.
Run the blocks in the same shell. The helper passes the key on standard input
and keeps the server's error body available when a request fails.

```bash
set -euo pipefail
EDITARR_URL="${EDITARR_URL:?Set the Editarr Base URL}"
EDITARR_URL="${EDITARR_URL%/}"

editarr_api() {
  printf 'X-Api-Key: %s\n' "${EDITARR_API_KEY:?Supply a personal API key}" |
    curl --disable --silent --show-error --fail-with-body \
      --connect-timeout 5 --max-time 30 --header @- "$@"
}

editarr_api "$EDITARR_URL/openapi.json" | jq -r '
  .paths | to_entries[] | .key as $path | .value | to_entries[]
  | select(.key | IN("get", "post", "put", "patch", "delete", "head"))
  | select(.value.tags[0] == "Scans")
  | "\(.key | ascii_upcase) \($path)"'
editarr_api "$EDITARR_URL/api/libraries" | jq 'map({id, name})'
```

Select a `library_id` from that result, then page through
`GET /api/libraries/{library_id}/items?start_index=0&limit=25`. Walk series or
seasons through their child routes to reach a playable item. Read
`GET /api/library-items/{item_id}` and choose the intended cut from `versions`.
Use its `id` as `media_source_id` when choosing an explicit version. Keep Jellyfin
item and source IDs separate from Editarr's stable title/version IDs, scan UUIDs,
per-item scan numbers, queue IDs, review IDs, and publication IDs. Use OpenAPI
query parameters and encode IDs and query values when constructing URLs.
[Catalog operations](api-contract.md#primary-flows)

## Queue a scan and follow it to completion

After the user requests a scan, read `GET /api/capabilities` for model choices on
that host. For an audio scan, first read
`GET /api/media/audio-tracks?item_id=…&media_source_id=…` and send the exact
`audio_selection` (`file_version` and `track`) from the intended file. If no
track is preselected, use the track the user chose. A scan can acquire model
weights and use compute while queued work runs. Credits detection has a separate
configuration and optional model-consent step. [Model and audio-track choices](api-contract.md#scan-model-choices)

For a video-only example, set `EDITARR_ITEM_ID` to the selected Jellyfin item ID
and optionally `EDITARR_MEDIA_SOURCE_ID` to the selected version. The host's
default video model is selected by omitting `video_model`.

```bash
item_id="${EDITARR_ITEM_ID:?Select a Jellyfin item}"
item_path=$(jq -nr --arg id "$item_id" '$id | @uri')
scan_request=$(jq -n --arg item "$item_id" --arg source "${EDITARR_MEDIA_SOURCE_ID:-}" '
  {jellyfin_item_id: $item, scan_audio: false, scan_video: true}
  + (if $source == "" then {} else {media_source_id: $source} end)')
job=$(editarr_api --header 'Content-Type: application/json' \
  --data "$scan_request" "$EDITARR_URL/api/scans")
scan_id=$(jq -er '.id' <<<"$job")
jq '{id, queue_id, status}' <<<"$job"

follow_scan() {
  local attempt scans state
  for ((attempt = 0; attempt < 180; attempt++)); do
    scans=$(editarr_api "$EDITARR_URL/api/library-items/$item_path/scans") || return 1
    state=$(jq -r --arg id "$scan_id" '
      map(select(.id == $id)) | first | .status // "missing"' <<<"$scans") || return 1
    case "$state" in
      complete)
        editarr_api "$EDITARR_URL/api/scans/$scan_id/findings"
        return
        ;;
      failed|error|cancelled|paused|orphaned|awaiting_model_consent|missing)
        printf 'Scan %s needs attention (%s).\n' "$scan_id" "$state" >&2
        return 1
        ;;
    esac
    sleep 5
  done
  printf 'Scan %s is still %s after the polling limit.\n' "$scan_id" "$state" >&2
  return 1
}

follow_scan | jq '{revision, finding_count: (.findings | length)}'
```

Use `GET /api/scans/queue` to read visible `progress_stage`, `progress_percent`,
and state by `queue_id`. The item listing and scan history give persisted state
after the job leaves the queue. If polling stops, report the last state and
identifiers so it can resume. If the `POST` response was lost, reconcile against
the queue and item scans before considering another submission. Repeating that
`POST` creates a new scan. Pause and cancel can return while a worker is still
settling. Use the queue API for authorized reorder, pause, resume, and
cancellation, and check the resulting state. [Scan operations and queue state](api-contract.md#primary-flows)

## Choose the workflow

| Task | Interface and semantics |
| --- | --- |
| Catalog, media identity, and reuse | Use the **Library** tag for item detail, media source versions, audio tracks, stable titles, fingerprint work, and version reuse preview/approval. Recover Scans uses `/api/filter-candidates` and its associations. Former Radarr, Sonarr and Other Files data is available as a read-only archive to admins and the owner. [Typed identity](api-contract.md#typed-media-identity) · [Catalog and archive](api-contract.md#primary-flows) |
| Models and credits | Use **Models** for scan settings, inventory, prefetch, cancel, and delete, and **Credits** for detection, status, preview, model consent, and accepting a candidate into a draft. Save the draft review or import to persist accepted credits. [Model and credits flows](api-contract.md#primary-flows) |
| Create, edit, and preview reviews | Use **Reviews** to list or create a named review for the selected item version, attach scan or community evidence, stage manual filters, retime, preview, duplicate, or recover a review. Apply filter defaults through `/api/settings/filters/apply`. Scan findings are immutable. For review edits and playback, follow the steps below. [Named reviews and revisions](api-contract.md#named-review-api) |
| Import and verify a cut | Upload multipart `file` and JSON-encoded `options` to the format's `/api/{edl,mcf,videoskip}-imports/upload` route with the Jellyfin target. EDL and valid MCF imports create a completed imported scan and saved review atomically. Inspect MCF recovery issues before electing to skip them. VideoSkip stages a pending scan. Use `POST /api/media-versions/current/reuse/preview` to align and check the cues, then approve the returned version and token via the corresponding `/reuse/approve` route. The app labels this **Verify for this version**. [Import flows](api-contract.md#primary-flows) · [VideoSkip](videoskip-integration.md) |
| Download, publish, and manage sidecars | Use **Exports & imports**. Preflight where provided and send current `revision`, `policy_owner_id`, and `policy_revision` from the saved review. `/exports/{format}/download` returns an attachment. `POST /api/reviews/{review_id}/exports/{format}` publishes an EDL/MCF file to `self`, `review_owner`, or `item_default`. Treat replacement confirmation as approval of the exact current publication and content. Verify resulting state via `GET /api/exports/{export_id}`. Deleting a canonical publication requires its current publication revision and UUID. VideoSkip `.skp` is an attachment with a separate preflight. [Canonical exports](api-contract.md#canonical-review-exports) |
| Filtered subtitles | Use **Subtitles** to list sources, preview redaction and the proposed track title, and publish with the returned preview token when eligible. Subtitle publication writes a sidecar visible to others who can play the selected version. [Subtitle publication](api-contract.md#canonical-review-exports) |
| Accounts, permissions, and settings | Use **Users & permissions**, **API keys**, **Jellyfin accounts**, **Audit history**, and **Settings** for account/profile administration, Jellyfin connection and user sync, media access, filters and policy, path mappings, and deployment. A deployment write saves desired settings. Consult restart capability and the installed scan gate before applying them. [Accounts and workflows](multi-user-guide.md) · [Deployment and restart](api-contract.md#deployment-settings) |
| Instance diagnostics and backups | Use **System** for version, log settings, redacted API diagnostics, and restart, and **Backups & restore** for local export jobs and scheduling. Poll export jobs to `ready`, stream the private archive, and check the documented restore eligibility. Restore through the first-run setup flow or offline CLI into an empty installation. [Backup jobs and schedules](api-contract.md#portable-backup-jobs) |

For conflicts, inspect the HTTP status and the structured `code` at the top level
or under `detail`. Re-read the affected resource for stale revisions, policy,
and confirmation tokens. Follow `Retry-After` when supplied and retry reads
within a limit. For uncertain writes, inspect job or resource state and use an
operation's documented retry endpoint or idempotency mechanism when available.
[API errors and conflicts](api-contract.md#errors-and-conflicts)

### Review edits and playback

Read `GET /api/reviews/{review_id}` before editing. `PATCH` renames using the
current `revision`. For `PUT`, construct a `ReviewSave` with the current
revision and policy tokens plus the complete draft, including memberships,
filters, MCF document, synchronization, and the accepted-credits reference
when one should be kept. For the request's `filters` field, use the response's
`base_filters` with `filter_basis: "base"` or `filters` with `filter_basis:
"effective"`. Let the server enforce policy. The
response is the authoritative aggregate. A no-op can retain the same revision.
[Named review API](api-contract.md#named-review-api)

Use the app for visual timing checks. For custom playback, `POST
/api/reviews/{review_id}/playback` starts a Jellyfin transcode for the linked
review owner. Resolve returned `stream_path` against the installation's API
base, for example `https://editarr.example.com/editarr/api/`. Authenticate HLS
playlist and segment requests, progress updates, and stop as the same caller
with the same cookie session when one was used to start. The stream route is
generated by playback start and omitted from the OpenAPI operation list. End
the playback session with `DELETE /api/review-playback/{session_id}`.
[Playback handler](../scanner/http/review_playback_api.py)

## Operate the installed app and data

Before restarting or replacing the installed app, stopping workers, migrating its
database, or doing anything else that could interrupt scans or the queue, run the
read-only `GET /api/scans/queue` against that exact live installation with an
account that can see the entire queue, such as the owner. A successful empty
array confirms no queued or running scans at the time of the check. A limited
account's empty list, an unreachable service, an authentication error, and the
native launcher's process status alone leave the scan state unverified. If any
job exists, or the check is inconclusive, report what you found and obtain the
user's explicit permission for the specific action. Recheck close to execution.
[Repository operating guidance](../AGENTS.md)

Fingerprint verification has a separate `GET /api/media-fingerprints/queue`
view for work under the current caller's authority. Check it when the task
could interrupt verification underway for that caller.

- Run `editarr --help` and `editarr paths` to identify the executable's options
  and data, config, log, cache, temp, and resource locations. Pass `--data-dir`
  before the subcommand when targeting a known non-default installation. For a
  native launcher use `editarr lifecycle status`, `open-ui`, `open-logs`, and
  `quit` with the package runtime for the same OS user. For a default macOS
  installation, substitute `/Applications/Editarr.app/Contents/MacOS/Editarr`
  for `editarr`. Windows installs its CLI as `Runtime\Editarr.exe` beside the
  tray launcher. On Linux, pass the arguments to the AppImage. An exit status
  of 1 from `lifecycle status` means no authenticated response was obtained.
  Native shell preferences such as Launch at Login are controlled by the
  platform launcher.
  [macOS package](../native_build/macos/README.md) · [Windows package](../native_build/windows/README.md) · [Linux package](../native_build/linux/README.md)
- For a supported HTTP restart, record `GET /api/system/restart`, then send
  `POST /api/system/restart` after the scan check. Match the returned reconnect
  URL to the intended Base URL before sending credentials to it. Strip the UI
  fragment and poll `/api/system/restart` at that address. Use the prior
  address to check for recovery if the new listener is unavailable. Success
  requires an `applied` outcome and a generation at or beyond the target at
  the intended address. `recovered` means the prior listener came back with
  changes pending.
  [Restart contract](api-contract.md#service-restart)
- Use `GET /api/auth/status` for a live setup probe. The host CLI also has
  `editarr admin status` for owner configuration, which runs database preflight
  and can initialize or upgrade the database. `editarr admin write-export
  <export-id>` uses the same preflight and can restore a missing publication's
  committed bytes at its recorded destination after authenticating the
  owner's Jellyfin password. [Admin command behavior](../scanner/commands/admin.py)
- Use `editarr migration inspect`, `upgrade`, and `recover-export` for schema
  inspection, known upgrades, and verified recovery copies. Check the running
  and queued work first for live changes, then verify a recoverable backup before
  upgrade. The offline `editarr backup` subcommands are `export`, `inspect`,
  `restore`, and `recover`. Keep archives private, follow required confirmation,
  and use a separate empty target for restore. [CLI backup examples](../README.md#portable-backups-from-the-cli) · [Migration requirements](../AGENTS.md)

## Community, Jellyfin, and other project surfaces

- **Local Community workflows.** Use the local `/api/community` routes for
  account connection and identity, find, master download/alignment, review
  snapshots, votes, reports, publication, sync, and notifications. The local
  app signs upstream requests for the contributor and holds its keys. Find can
  contact the service and compute fingerprints. Sharing preview discloses what
  will be sent. Approve the specific preview only when authorized to share it.
  Use status, reconciliation, confirmed retry, or local cancellation on an
  existing operation ID. The cancellation route changes the local outbox and
  leaves any already-published hosted submission intact. Route availability
  and states differ from retired revision-era workflows.
  [Local Community contract](community-local-api.md) · [Connection and sharing guide](community-user-guide.md)
- **Hosted Community service.** Direct contributor calls use the service's
  signing and admission protocol. Moderation and operations use a separately
  authorized Cloudflare Access operator session with the operator UI or `pnpm
  operator -- --help` in `community-service/`. The CLI supports status,
  inspection, pagination, confirmed checkpointed moderation/recompute, and
  retries of uncertain actions. Use Docker maintenance for service upgrades,
  backups, and isolated restores. [Service protocol](community-scan-service-contracts.md#7-service-endpoints) · [Operator CLI](../community-service/README.md#operator-cli) · [Service deployment and recovery](community-service-docker.md)
- **Outside Editarr.** Jellyfin owns upstream account management, library
  permissions and plugin installation. VideoSkip Exchange publication is a
  planned workflow. For present-day use, hand off the downloaded `.skp` for
  submission on the Exchange when requested. [Jellyfin plugin](multi-user-guide.md#install-the-jellyfin-plugin) · [VideoSkip Exchange](videoskip-integration.md#export-to-the-videoskip-exchange)
- **Source and release automation.** Use disposable data, a disposable database,
  media fixtures, and unoccupied ports for development and verification. Check
  data-directory and database URL overrides before starting any local process.
  The existing verification skill runs isolated real API/browser journeys. Use
  packaging and verification scripts for release artifacts, the model guide for
  evaluation commands, and the separate website guide for API snapshot export
  and hosting. [Development](../README.md#development) · [Verification skill](../.github/skills/verify-editarr/SKILL.md) · [Release builds](release-build.md) · [Model development](model-development.md) · [Public website](../website/README.md)
