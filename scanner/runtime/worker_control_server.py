"""The worker-owned private control endpoint for identity proof and cooperative Quit."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import socket
from threading import Event, Thread
from types import ModuleType

from .process_control_windows import CONTROL_TIMEOUT, ProcessControlError


def _control() -> ModuleType:
    """Return ``process_control`` lazily; it re-exports this module's server class."""
    from . import process_control

    return process_control


class WorkerControlServer:
    """A worker-owned control endpoint for identity proof and cooperative Quit."""

    def __init__(
        self,
        scan_id: str,
        token: str,
        stop_event: Event,
    ):
        """Create a private worker control endpoint with its stop signal."""
        self.scan_id = scan_id
        self.path = _control().worker_control_path(scan_id, token)
        self.token = token
        self.stop_event = stop_event
        self._closed = Event()
        self._socket: socket.socket | None = None
        self._pipe_listener = None
        self._thread: Thread | None = None

    def start(self) -> None:
        """Bind the private endpoint and start its background command listener."""
        if os.name == "nt":
            self._pipe_listener = _control().create_private_listener(
                self.path, self.token.encode("utf-8")
            )
            # Do this before returning from start().  Permanent Windows security or
            # pipe-creation errors must fail the worker process visibly instead of
            # becoming an indistinguishable controller identity timeout.
            self._pipe_listener.prepare()
            self._thread = Thread(
                target=self._serve_pipe, name="editarr-worker-control", daemon=True
            )
            self._thread.start()
            return
        if not hasattr(socket, "AF_UNIX"):
            raise ProcessControlError("worker control sockets are unavailable on this platform")
        try:
            self.path.unlink(missing_ok=True)
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            listener.bind(str(self.path))
            os.chmod(self.path, 0o600)
            listener.listen(4)
            listener.settimeout(0.2)
        except OSError as error:
            raise ProcessControlError("could not create private worker control endpoint") from error
        self._socket = listener
        self._thread = Thread(target=self._serve, name="editarr-worker-control", daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        """Accept POSIX socket clients and answer authenticated worker commands."""
        assert self._socket is not None
        while not self._closed.is_set():
            try:
                client, _ = self._socket.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            with client:
                client.settimeout(CONTROL_TIMEOUT)
                try:
                    payload = client.recv(512)
                    response = self._handle_payload(payload)
                    if response is not None:
                        client.sendall(response)
                except (OSError, ValueError):
                    continue

    def _serve_pipe(self) -> None:
        """Accept Windows pipe clients and answer authenticated worker commands."""
        assert self._pipe_listener is not None
        while not self._closed.is_set():
            try:
                client = self._pipe_listener.accept()
            except ProcessControlError:
                self.stop_event.set()
                return
            except (OSError, PermissionError):
                # A client may disconnect or fail authentication; preserve service
                # availability and wait for the next authenticated client.
                if self._closed.is_set():
                    return
                continue
            try:
                response = self._handle_payload(client.recv_bytes())
                if response is not None:
                    client.send_bytes(response)
            except (EOFError, OSError, ValueError):
                pass
            finally:
                client.close_server()

    def _handle_payload(self, payload: bytes) -> bytes | None:
        """Verify a command proof before reporting identity or requesting stop."""
        command, encoded, supplied = payload.split(b" ", 2)
        challenge = base64.urlsafe_b64decode(encoded + b"===")
        supplied_proof = base64.urlsafe_b64decode(supplied.strip() + b"===")
        expected = hmac.new(
            self.token.encode("utf-8"), command + b":" + challenge, hashlib.sha256
        ).digest()
        if not challenge or not hmac.compare_digest(supplied_proof, expected):
            return None
        if command == b"proof":
            return (
                b"proof "
                + str(os.getpid()).encode("ascii")
                + b" "
                + base64.urlsafe_b64encode(_control()._proof(self.token, challenge, os.getpid()))
            )
        if command == b"stop":
            self.stop_event.set()
            return b"stopping"
        return None

    def close(self) -> None:
        self._closed.set()
        # Unlink before closing the listener. A controller treats connection
        # failure as worker exit, so it must never observe that transition while a
        # kill can still strand this socket pathname.
        _control().cleanup_worker_control_endpoint(self.scan_id, self.token)
        if self._socket is not None:
            self._socket.close()
        if self._pipe_listener is not None:
            self._pipe_listener.close()
        if self._thread is not None:
            self._thread.join(timeout=1)
