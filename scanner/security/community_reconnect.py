"""Stage, preserve and atomically activate a fresh Community installation identity."""

import base64
import hashlib
import json
import re
import secrets
import uuid
from dataclasses import replace
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .community_client_state import validate_profile
from .community_identity import (
    KEY_FILE,
    MANIFEST_FILE,
    PENDING_FILE,
    InstallationIdentity,
    _atomic_write,
    _decode_key,
    _directory,
    _load,
    _locked,
    _manifest_for,
    _pairs,
    _read_file,
    _validate_registration,
)
from .private_identity_files import IdentityHome, IdentityUnavailable

HISTORY_FILE = "reconnect-history.json"
MAX_HISTORY_BYTES = 64 * 1024**2
RECONNECT_GRANT_SECONDS = 1200
RECONNECT_BOUND_SECONDS = 600
_STATE_ID = re.compile(r"[0-9a-f]{64}")


def _encode_private(key: Ed25519PrivateKey) -> str:
    raw = key.private_bytes(
        serialization.Encoding.Raw,
        serialization.PrivateFormat.Raw,
        serialization.NoEncryption(),
    )
    return base64.b64encode(raw).decode("ascii")


def candidate_identity(record: dict) -> InstallationIdentity:
    """Produce the candidate signer without changing the active credential."""
    key = Ed25519PrivateKey.from_private_bytes(_decode_key(record["privateKey"]))
    public = key.public_key().public_bytes_raw()
    return InstallationIdentity(
        record["installationId"], "sha256:" + hashlib.sha256(public).hexdigest(),
        public, None, None, "unenrolled", key,
    )


def _canonical_uuid(value) -> bool:
    return isinstance(value, str) and str(uuid.UUID(value)) == value


def validate_reconnect_journal(manifest: dict) -> None:
    """Validate provisional authority and the exact previous database binding."""
    try:
        record = manifest.get("reconnect")
        if "reconnect" in manifest:
            from scanner.integrations.community.transport import ServiceEndpoint

            if not isinstance(record, dict) or record.keys() != {
                "version", "installationId", "privateKey", "audience", "secret", "stateId",
                "expiresAt",
            }:
                raise ValueError
            ServiceEndpoint(manifest["service_url"], record["audience"])
            candidate = candidate_identity(record)
            state_id = record["stateId"]
            if (
                type(record["version"]) is not int or record["version"] != 1
                or not _canonical_uuid(record["installationId"])
                or record["installationId"] == manifest["installation_id"]
                or candidate.key_id == manifest["key_id"] or not manifest["contributor_id"]
                or _STATE_ID.fullmatch(record["secret"]) is None
                or (state_id is not None and _STATE_ID.fullmatch(state_id) is None)
                or type(record["expiresAt"]) is not int or record["expiresAt"] < 0
            ):
                raise ValueError
        previous = manifest.get("reconnected_from")
        if "reconnected_from" in manifest:
            if not isinstance(previous, dict) or previous.keys() != {
                "contributor_id", "installation_id", "key_id", "state_id",
            }:
                raise ValueError
            _validate_registration(previous["contributor_id"], manifest["service_url"], "active")
            if (
                not _canonical_uuid(previous["installation_id"])
                or previous["installation_id"] == manifest["installation_id"]
                or re.fullmatch(r"sha256:[0-9a-f]{64}", previous["key_id"]) is None
                or previous["key_id"] == manifest["key_id"]
                or _STATE_ID.fullmatch(previous["state_id"]) is None
            ):
                raise ValueError
    except (ValueError, TypeError, KeyError, RuntimeError) as error:
        raise IdentityUnavailable("corrupt", "Invalid Community reconnect journal") from error


def read_reconnect_history(root: Path, previous: dict | None) -> bytes | None:
    """Read the private archive, checking that it contains any referenced prior identity."""
    path = root / HISTORY_FILE
    try:
        path.lstat()
    except FileNotFoundError:
        if previous is None:
            return None
        raise IdentityUnavailable(
            "incomplete", "Community reconnect history is unavailable",
        ) from None
    try:
        raw = _read_file(path, MAX_HISTORY_BYTES)
        history = json.loads(raw, object_pairs_hook=_pairs)
        if not isinstance(history, dict) or not history:
            raise ValueError
        for installation_id, record in history.items():
            if not _canonical_uuid(installation_id) or set(record) != {"manifest", "privateKey"}:
                raise ValueError
            manifest = record["manifest"]
            public = _decode_key(manifest["public_key"])
            if (
                manifest["installation_id"] != installation_id
                or manifest["key_id"] != "sha256:" + hashlib.sha256(public).hexdigest()
                or "reconnect" in manifest
            ):
                raise ValueError
            private = record["privateKey"]
            if private is not None:
                key = Ed25519PrivateKey.from_private_bytes(_decode_key(private))
                if key.public_key().public_bytes_raw() != public:
                    raise ValueError
        if previous is not None:
            source = history[previous["installation_id"]]["manifest"]
            if (source["key_id"], source["contributor_id"]) != (
                previous["key_id"], previous["contributor_id"],
            ):
                raise ValueError
        return raw
    except (ValueError, TypeError, KeyError, RuntimeError) as error:
        raise IdentityUnavailable("corrupt", "Invalid Community reconnect history") from error


def _write_manifest(root: Path, identity: InstallationIdentity) -> InstallationIdentity:
    manifest = _manifest_for(identity)
    validate_reconnect_journal(manifest)
    raw = json.dumps(manifest, separators=(",", ":")).encode("utf-8")
    if len(raw) > 16_384:
        raise IdentityUnavailable("unavailable", "Community state exceeds manifest limit")
    _atomic_write(root / MANIFEST_FILE, raw)
    return _load(root, allow_missing_private=True)


def save_reconnect(home: IdentityHome, current: InstallationIdentity, record: dict | None):
    """Compare-and-publish a reconnect intent; leave the original binding untouched."""
    with _locked(home.data_dir):
        root = _directory(home)
        identity = _load(root, allow_missing_private=True)
        if _manifest_for(identity) != _manifest_for(current):
            raise IdentityUnavailable(
                "pending", "Community identity changed; refresh before retrying",
            )
        return _write_manifest(root, replace(identity, reconnect=record))


def new_reconnect(audience: str, now: int) -> dict:
    return {
        "version": 1,
        "installationId": str(uuid.uuid4()),
        "privateKey": _encode_private(Ed25519PrivateKey.generate()),
        "audience": audience,
        "secret": secrets.token_hex(32),
        "stateId": None,
        "expiresAt": now + RECONNECT_GRANT_SECONDS,
    }


def _archive_previous(root: Path, identity: InstallationIdentity) -> None:
    history = read_reconnect_history(root, identity.reconnected_from)
    records = json.loads(history) if history is not None else {}
    manifest = _manifest_for(replace(identity, reconnect=None))
    record = {
        "manifest": manifest,
        "privateKey": _encode_private(identity.private_key) if identity.private_key else None,
    }
    existing = records.get(identity.installation_id)
    if existing is not None and existing != record:
        raise IdentityUnavailable("corrupt", "Conflicting archived Community identity")
    if existing is None:
        records[identity.installation_id] = record
        raw = json.dumps(records, separators=(",", ":")).encode("utf-8")
        if len(raw) > MAX_HISTORY_BYTES:
            raise IdentityUnavailable(
                "unavailable", "Community reconnect history exceeds backup limit",
            )
        _atomic_write(root / HISTORY_FILE, raw)


def activate_reconnect(home: IdentityHome, current: InstallationIdentity, profile: dict):
    """Switch the active slot only after verifying its hosted enrollment."""
    record = current.reconnect
    candidate = candidate_identity(record)
    profile = validate_profile(profile, candidate.installation_id, candidate.key_id, None)
    with _locked(home.data_dir):
        root = _directory(home)
        identity = _load(root, allow_missing_private=True)
        if _manifest_for(identity) != _manifest_for(current) or record["stateId"] is None:
            raise IdentityUnavailable("pending", "Community reconnect changed before activation")
        _archive_previous(root, identity)
        # The old manifest still points at the old key if anything fails before it is replaced.
        target = PENDING_FILE if identity.key_file == KEY_FILE else KEY_FILE
        _atomic_write(root / target, record["privateKey"].encode("ascii") + b"\n")
        active = replace(
            candidate,
            key_file=target,
            contributor_id=profile["contributorId"],
            service_url=identity.service_url,
            last_known_key_state="active",
            client_state={"version": 1, "pending": None, "profile": profile, "rename": None},
            reconnected_from={
                "contributor_id": identity.contributor_id,
                "installation_id": identity.installation_id,
                "key_id": identity.key_id,
                "state_id": record["stateId"],
            },
        )
        return _write_manifest(root, active)
