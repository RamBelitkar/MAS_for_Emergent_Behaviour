"""mDNS / DNS-SD peer discovery, stage 2 of README_PEER_TO_PEER_NETWORK §2.

Each town announces ``<town_id>._mas-town._tcp.local.`` with its listen port and browses for the
others. Discovery only supplies *addresses*: the peer must still be on the configured allow-list
(``network.peers``, with its pinned public key) and must pass the signed Hello on connect, so a
spoofed announcement can at worst cause a failed connection attempt, never a trusted link.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging
import socket
from collections.abc import Callable

import ifaddr
from zeroconf import ServiceStateChange, Zeroconf
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo, AsyncZeroconf

SERVICE_TYPE = "_mas-town._tcp.local."
PROTOCOL = "1"
log = logging.getLogger(__name__)


def local_addresses(listen_host: str) -> list[str]:
    """Addresses to announce for a listener bound to ``listen_host``."""
    if listen_host not in ("0.0.0.0", "", "::"):
        return [listen_host]
    found: list[str] = []
    for adapter in ifaddr.get_adapters():
        for ip in adapter.ips:
            if isinstance(ip.ip, str) and not ipaddress.ip_address(ip.ip).is_loopback:
                found.append(ip.ip)
    return sorted(set(found)) or ["127.0.0.1"]


class Discovery:
    """Announce this town and report allow-listed towns as they appear (``on_found(town, url)``)."""

    def __init__(
        self,
        town_id: str,
        simulation_id: str,
        listen_host: str,
        port: int,
        allowed: set[str],
        on_found: Callable[[str, str], None],
        *,
        scheme: str = "ws",
    ) -> None:
        self.town_id = town_id
        self.simulation_id = simulation_id
        self.addresses = local_addresses(listen_host)
        self.port = port
        self.allowed = allowed
        self.on_found = on_found
        self.scheme = scheme
        self._zc: AsyncZeroconf | None = None
        self._browser: AsyncServiceBrowser | None = None
        self._info: AsyncServiceInfo | None = None
        self._lookups: set[asyncio.Task[None]] = set()

    async def start(self) -> None:
        self._zc = AsyncZeroconf()
        self._info = AsyncServiceInfo(
            SERVICE_TYPE,
            f"{self.town_id}.{SERVICE_TYPE}",
            addresses=[socket.inet_aton(a) for a in self.addresses if ":" not in a],
            port=self.port,
            properties={"town_id": self.town_id, "simulation_id": self.simulation_id, "proto": PROTOCOL},
        )
        await self._zc.async_register_service(self._info, allow_name_change=False)
        self._browser = AsyncServiceBrowser(self._zc.zeroconf, SERVICE_TYPE, handlers=[self._changed])

    async def stop(self) -> None:
        for task in list(self._lookups):
            task.cancel()
        if self._zc is None:
            return
        with contextlib.suppress(Exception):
            if self._browser is not None:
                await self._browser.async_cancel()
            if self._info is not None:
                await self._zc.async_unregister_service(self._info)
            await self._zc.async_close()
        self._zc = None

    def _changed(
        self, zeroconf: Zeroconf, service_type: str, name: str, state_change: ServiceStateChange
    ) -> None:
        if state_change in (ServiceStateChange.Added, ServiceStateChange.Updated):
            task = asyncio.ensure_future(self._resolve(service_type, name))
            self._lookups.add(task)
            task.add_done_callback(self._lookups.discard)

    async def _resolve(self, service_type: str, name: str) -> None:
        if self._zc is None:
            return
        info = AsyncServiceInfo(service_type, name)
        if not await info.async_request(self._zc.zeroconf, 3000):
            return
        props = {
            (k.decode() if isinstance(k, bytes) else k): (v.decode() if isinstance(v, bytes) else v)
            for k, v in info.properties.items()
        }
        town = props.get("town_id")
        if town is None or town == self.town_id or town not in self.allowed:
            return  # not on the allow-list: ignored
        if props.get("simulation_id") != self.simulation_id or props.get("proto") != PROTOCOL:
            return  # another run on the same LAN
        addresses = info.parsed_addresses()
        if not addresses or info.port is None:
            return
        log.info("mDNS: found %s at %s:%s", town, addresses[0], info.port)
        self.on_found(town, f"{self.scheme}://{addresses[0]}:{info.port}")
