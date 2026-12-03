---
name: editarr
description: Operate or automate a Jellyfin-backed Editarr installation. Use for catalog lookups, scan and queue management, review and filter workflows, import and publication, community operations, account and instance settings, or local maintenance and recovery.
---

# Editarr

Work from the repository that contains this skill. The automation guide covers
connection setup and workflow sequences. [Editarr automation guide](../../../docs/agent-automation.md)

## Connect to the intended installation

1. Use the installation's active Base URL with its path prefix. The default
   local URL is `http://localhost:3348`. For a local native installation,
   `editarr lifecycle status` reports `instance.url` and `instance.ready` when
   the instance is running.
2. Send the acting account's personal key from **My Profile > API Key** in
   `X-Api-Key`. Read it from the configured secret source and keep it out of URLs,
   logs, and returned output. Use authenticated `GET /openapi.json` to confirm
   connectivity and discover schemas for the installed version. The public
   `GET /api/auth/status` describes setup and browser session state.
3. Follow the current account's role, permissions, and media visibility.
   Operations marked `x-editarr-browser-session` in OpenAPI need the indicated
   browser flow. Preserve same-origin checks, CSRF headers, fresh Jellyfin
   authentication, and confirmations where required. [API contract](../../../docs/api-contract.md) · [Permission matrix](../../../docs/multi-user-permissions.md)

## Choose the interface

- Use the HTTP API for catalog, scan, review, import, export, model, account,
  settings, and Community workflows. Resolve IDs from the installation, send
  required revisions with updates, and verify asynchronous results with their
  status endpoints. After a timeout on a write, re-read the resource or queue
  to establish the outcome before retrying.
- Use `editarr --help` and subcommand help for local paths, native lifecycle,
  backups, migration, and recovery. Resolve the intended runtime and data
  directory with `editarr paths` or an explicit `--data-dir`. Match the CLI to
  the installation version.
- Before an action that could interrupt an installed app or scanner, read
  `GET /api/scans/queue` with an account that can verify the full queue. A caller
  can see an empty queue while other users' jobs are hidden. If a scan is running,
  any job is queued, or status cannot be verified, report the finding and wait
  for explicit permission for that action. [Installed app and migration rules](../../../AGENTS.md)
