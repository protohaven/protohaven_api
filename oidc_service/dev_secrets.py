"""Dev-only secret generation for the OIDC service.

In production every secret comes from the environment (see README.md). For local
development there's no reason to make developers hunt down an RSA key, so on
startup we randomly generate whatever is missing and persist it in
``$OIDC_DEV_SECRETS_DIR`` (defaults to ``<repo>/.dev_secrets``, which is
gitignored).

A couple of those files are shared with the local BookStack container
(see bookstack/docker-compose.yaml):

- ``oidc_public_key.pem`` is what BookStack uses as ``OIDC_PUBLIC_KEY`` to verify
  our ID tokens.
- ``tls_cert.pem`` is trusted by the BookStack container so that it can talk
  HTTPS to this service, which BookStack requires of OIDC endpoints.
"""

import datetime
import ipaddress
import logging
import os
import secrets
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from oidc_service import tokens
from oidc_service.clients import unset
from protohaven_api.config import get_config, load_yaml_with_env_substitution

log = logging.getLogger("oidc_service.dev_secrets")

DEV_SECRETS_DIR_ENV = "OIDC_DEV_SECRETS_DIR"  # pragma: allowlist secret
DEFAULT_DEV_SECRETS_DIR = (
    Path(__file__).resolve().parent.parent / ".dev_secrets"
)  # pragma: allowlist secret

SESSION_SECRET_FILE = "session_secret"  # pragma: allowlist secret
RSA_PRIVATE_KEY_FILE = "rsa_private_key.pem"  # pragma: allowlist secret
RSA_PUBLIC_KEY_FILE = "oidc_public_key.pem"  # pragma: allowlist secret
TLS_CERT_FILE = "tls_cert.pem"
TLS_KEY_FILE = "tls_key.pem"  # pragma: allowlist secret

# Names this service is reached by in dev: the browser uses localhost, while the
# BookStack container uses the container name on the shared docker network.
TLS_HOSTNAMES = ("localhost", "oidc.localhost", "protohaven_api_oidc")
TLS_VALID_DAYS = 365


def dev_secrets_dir() -> Path:
    """Return the directory where dev secrets are stored"""
    return Path(os.getenv(DEV_SECRETS_DIR_ENV) or DEFAULT_DEV_SECRETS_DIR)


PRIVATE_MODE = 0o600
# The public key and TLS certificate are mounted into the BookStack container,
# where the web server runs as an unprivileged user; they're not secret anyway.
PUBLIC_MODE = 0o644


def _write_secret(path: Path, data: bytes, mode: int = PRIVATE_MODE) -> None:
    """Write a secret file with the given permissions"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=mode, exist_ok=True)
    path.write_bytes(data)
    path.chmod(mode)


def _load_or_create(path: Path, factory, mode: int = PRIVATE_MODE) -> bytes:
    """Read a secret file, generating (and logging) it if it doesn't exist yet"""
    if path.exists() and path.read_bytes().strip():
        return path.read_bytes()
    data = factory()
    _write_secret(path, data, mode)
    log.warning(
        "Generated new dev secret %s (delete %s to regenerate)", path, path.parent
    )
    return data


def _random_session_secret() -> bytes:
    return secrets.token_hex(32).encode()


def _rsa_keys() -> bytes:
    private_pem, _ = tokens.generate_rsa_key()
    return private_pem


def _public_key_pem(private_pem: bytes) -> bytes:
    """Derive the public key PEM matching a private key PEM"""
    key = serialization.load_pem_private_key(private_pem, password=None)
    return key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def _self_signed_cert() -> tuple[bytes, bytes]:
    """Generate a self-signed TLS certificate valid for dev hostnames"""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, TLS_HOSTNAMES[0])])
    now = datetime.datetime.now(datetime.timezone.utc)
    alt_names = [x509.DNSName(h) for h in TLS_HOSTNAMES] + [
        x509.IPAddress(ipaddress.ip_address("127.0.0.1"))
    ]
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=TLS_VALID_DAYS))
        .add_extension(x509.SubjectAlternativeName(alt_names), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return cert_pem, key_pem


def ensure_dev_secrets() -> dict[str, Path]:
    """Create any missing dev secrets, returning the paths of all of them"""
    directory = dev_secrets_dir()
    paths = {
        "session_secret": directory / SESSION_SECRET_FILE,
        "rsa_private_key": directory / RSA_PRIVATE_KEY_FILE,
        "rsa_public_key": directory / RSA_PUBLIC_KEY_FILE,
        "tls_cert": directory / TLS_CERT_FILE,
        "tls_key": directory / TLS_KEY_FILE,
    }
    _load_or_create(paths["session_secret"], _random_session_secret)
    private_pem = _load_or_create(paths["rsa_private_key"], _rsa_keys)
    _load_or_create(
        paths["rsa_public_key"], lambda: _public_key_pem(private_pem), PUBLIC_MODE
    )
    if not (paths["tls_cert"].exists() and paths["tls_key"].exists()):
        cert_pem, key_pem = _self_signed_cert()
        _write_secret(paths["tls_cert"], cert_pem, PUBLIC_MODE)
        _write_secret(paths["tls_key"], key_pem)
        log.warning(
            "Generated new dev TLS certificate %s (delete %s to regenerate)",
            paths["tls_cert"],
            directory,
        )
    return paths


def _configured(path: str):
    """Read a config value, bypassing the config cache"""
    load_yaml_with_env_substitution.cache_clear()
    return get_config(path)


def _export_unset(
    var_name: str, config_path: str, secret_path: Path, escape_newlines: bool = False
) -> bool:
    """Export a secret into the environment when config doesn't specify one"""
    if not unset(_configured(config_path)):
        return False
    value = secret_path.read_text().strip()
    if escape_newlines:
        # Config substitution happens through YAML, where raw newlines in a value
        # break parsing; oidc_service.tokens unescapes these again.
        value = value.replace("\n", "\\n")
    os.environ[var_name] = value
    return True


def apply_dev_secrets() -> tuple[str, str] | None:
    """Fill in missing dev secrets in the environment.

    Must be called before the app reads its config. Returns the paths to the TLS
    certificate and key to serve HTTPS with in dev, or None when TLS is not in
    use (production terminates TLS elsewhere).
    """
    if str(get_config("general/server_mode", "dev")).lower() == "prod":
        return None

    paths = ensure_dev_secrets()

    exported = [
        _export_unset(
            "OIDC_SESSION_SECRET", "oidc/session_secret", paths["session_secret"]
        ),
        _export_unset(
            "OIDC_RSA_PRIVATE_KEY",
            "oidc/rsa_private_key",
            paths["rsa_private_key"],
            escape_newlines=True,
        ),
    ]
    if any(exported):
        load_yaml_with_env_substitution.cache_clear()

    # BookStack refuses OIDC endpoints that aren't HTTPS, so we serve TLS here
    # whenever an https issuer is configured.
    if str(_configured("oidc/issuer") or "").startswith("https://"):
        return str(paths["tls_cert"]), str(paths["tls_key"])
    return None
