"""Addresses other devices on the local network can use to open Editarr."""

from __future__ import annotations

import ipaddress
import socket

from .deployment_model import ALL_INTERFACES_HOST, DeploymentSnapshot

# A documentation-only address (RFC 5737). Connecting a UDP socket sends no
# packets; it only asks the operating system which local address would route.
_ROUTE_PROBE = ("192.0.2.1", 9)
_ALL_INTERFACES = frozenset({ALL_INTERFACES_HOST, "::"})


def local_network_addresses() -> tuple[str, ...]:
    """Return this computer's primary private IPv4 address, if it has one."""

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(_ROUTE_PROBE)
            address = probe.getsockname()[0]
    except OSError:
        return ()
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return ()
    if not parsed.is_private or parsed.is_loopback or parsed.is_link_local:
        return ()
    return (str(parsed),)


def network_urls(snapshot: DeploymentSnapshot) -> list[str]:
    """URLs another device can open for a snapshot that listens beyond loopback.

    Only the implicit localhost default follows the browser's Host, so a saved or
    environment Base URL remains the single address other devices must use.
    """

    if snapshot.bind_host not in _ALL_INTERFACES or snapshot.base_url_source != "local_default":
        return []
    return [
        f"http://{address}:{snapshot.listening_port}/" for address in local_network_addresses()
    ]
