from configparser import ConfigParser, Error as ConfigError
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
import re

LAN_NETWORKS = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16")))


def is_lan_address(address: str) -> bool:
    return any(IPv4Address(address) in network for network in LAN_NETWORKS)


@dataclass(frozen=True)
class Settings:
    host: str = "auto"
    port: int = 8765
    certificate: Path | None = None
    private_key: Path | None = None
    cooldown: float = 0.1
    state_dir: Path = Path("certs")
    hostname: str | None = None

    @classmethod
    def load(cls, path: Path) -> "Settings":
        defaults = cls()
        config = ConfigParser(interpolation=None)
        try:
            with path.open(encoding="utf-8-sig") as stream:
                config.read_file(stream)
        except FileNotFoundError:
            pass
        except ConfigError as exc:
            raise ValueError(f"Invalid configuration in {path}: {exc}") from exc

        host = config.get("listener", "host", fallback=defaults.host).lower()
        if host not in {"auto", "127.0.0.1"} and not is_lan_address(host):
            raise ValueError("Set host to auto, a private LAN IPv4 address, or 127.0.0.1.")
        port = config.getint("listener", "port", fallback=defaults.port)
        if not 1024 <= port <= 65535:
            raise ValueError("The listener port must be between 1024 and 65535.")
        cooldown = config.getfloat("detection", "cooldown_seconds", fallback=defaults.cooldown)
        if not 0.1 <= cooldown <= 30:
            raise ValueError("The cooldown must be between 0.1 and 30 seconds.")
        certificate = config.get("listener", "certificate", fallback="")
        private_key = config.get("listener", "private_key", fallback="")
        if bool(certificate) != bool(private_key):
            raise ValueError("Set both certificate and private_key to use your own HTTPS certificate.")
        cert = path.parent / certificate if certificate else None
        key = path.parent / private_key if private_key else None
        if (certificate == "certs/ghostmode.pem" and private_key == "certs/ghostmode-key.pem"
                and not cert.exists() and not key.exists()):
            cert = key = None  # Earlier sample configuration with no generated certificate.
        hostname = config.get("listener", "hostname", fallback="").lower().strip() or None
        if hostname and (not cert or not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", hostname)):
            raise ValueError("For hostname, provide a DNS name and its HTTPS certificate and private key.")
        return cls(host, port, cert, key, cooldown, path.parent / defaults.state_dir, hostname)
