import socket

import psutil

from .config import is_lan_address


def local_addresses() -> list[tuple[str, str]]:
    interfaces = psutil.net_if_stats()
    addresses = {}
    for name, entries in psutil.net_if_addrs().items():
        if name in interfaces and not interfaces[name].isup:
            continue
        for entry in entries:
            if entry.family == socket.AF_INET and is_lan_address(entry.address):
                addresses.setdefault(entry.address, name)

    preferred = None
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
            # Ask the OS which route it prefers. No datagram is sent.
            route.connect(("192.0.2.1", 9))
            preferred = route.getsockname()[0]
    except OSError:
        pass

    def order(entry):
        address, name = entry
        virtual = any(term in name.casefold() for term in ("virtual", "vpn", "tailscale", "wsl", "docker", "vmware"))
        return virtual, address != preferred, address.startswith("169.254."), name.casefold()

    return sorted(addresses.items(), key=order)
