from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from .config import Settings

PEM = serialization.Encoding.PEM


@dataclass(frozen=True)
class LocalTLS:
    settings: Settings
    phone_root: Path | None = None
    new_root: bool = False


def _write(path: Path, data: bytes):
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temporary.write(data)
    try:
        os.replace(temporary.name, path)
    finally:
        Path(temporary.name).unlink(missing_ok=True)


def _key_pem(key) -> bytes:
    return key.private_bytes(PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def _certificate(name, issuer, public_key, now, expires):
    return (x509.CertificateBuilder().subject_name(name).issuer_name(issuer)
            .public_key(public_key).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(expires)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False))


def prepare_tls(settings: Settings) -> LocalTLS:
    if settings.certificate is not None:
        if not (settings.certificate.is_file() and settings.private_key and settings.private_key.is_file()):
            raise ValueError("The custom certificate or key is missing. Fix the paths or remove both settings to use automatic HTTPS.")
        return LocalTLS(settings)

    address = ip_address(settings.host)
    state = settings.state_dir.resolve()
    state.mkdir(parents=True, exist_ok=True)
    signer_path = state / "managed-ca.pem"
    public_path = state / "GhostMode-Phone-CA.cer"
    leaf_path = state / f"managed-{address}.pem"
    now = datetime.now(timezone.utc)
    new_root = not signer_path.exists()
    if not new_root:
        signer = signer_path.read_bytes()
        root = x509.load_pem_x509_certificate(signer)
        signer_key = serialization.load_pem_private_key(signer, password=None)
        new_root = root.not_valid_after_utc < now + timedelta(days=7)
    if new_root:
        signer_key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "GhostMode Local CA")])
        root = (_certificate(subject, subject, signer_key.public_key(), now, now + timedelta(days=3650))
                .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
                .sign(signer_key, hashes.SHA256()))
        _write(signer_path, _key_pem(signer_key) + root.public_bytes(PEM))

    public_root = root.public_bytes(serialization.Encoding.DER)
    if not public_path.exists() or public_path.read_bytes() != public_root:
        _write(public_path, public_root)

    renew = new_root or not leaf_path.exists()
    if not renew:
        try:
            leaf = x509.load_pem_x509_certificate(leaf_path.read_bytes())
            leaf.verify_directly_issued_by(root)
            renew = leaf.not_valid_after_utc < now + timedelta(days=7)
        except (ValueError, TypeError, InvalidSignature):
            renew = True
    if renew:
        leaf_key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, str(address))])
        leaf = (_certificate(subject, root.subject, leaf_key.public_key(), now,
                             min(now + timedelta(days=90), root.not_valid_after_utc))
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.SubjectAlternativeName([x509.IPAddress(address)]), critical=False)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                .add_extension(x509.KeyUsage(True, False, False, False, False, False, False, False, False), critical=True)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer_key.public_key()), critical=False)
                .sign(signer_key, hashes.SHA256()))
        _write(leaf_path, leaf.public_bytes(PEM) + _key_pem(leaf_key))
    return LocalTLS(replace(settings, certificate=leaf_path, private_key=leaf_path), public_path, new_root)
