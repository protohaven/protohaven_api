"""Tests for dev-only secret generation"""

import os

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from oidc_service import dev_secrets


def _use_tmp_dir(tmp_path, monkeypatch):
    monkeypatch.setenv(dev_secrets.DEV_SECRETS_DIR_ENV, str(tmp_path))


def test_ensure_dev_secrets_generates_everything(tmp_path, monkeypatch):
    """All dev secrets are created when none exist"""
    _use_tmp_dir(tmp_path, monkeypatch)
    paths = dev_secrets.ensure_dev_secrets()

    for name in (
        "session_secret",
        "rsa_private_key",
        "rsa_public_key",
        "tls_cert",
        "tls_key",
    ):
        assert paths[name].exists(), name

    # Private material is owner-only, shared files are readable by containers
    for name in ("session_secret", "rsa_private_key", "tls_key"):
        assert paths[name].stat().st_mode & 0o077 == 0, name
    for name in ("rsa_public_key", "tls_cert"):
        assert paths[name].stat().st_mode & 0o777 == 0o644, name

    # The public key handed to OIDC clients matches the signing key
    private_key = serialization.load_pem_private_key(
        paths["rsa_private_key"].read_bytes(), password=None
    )
    public_key = serialization.load_pem_public_key(paths["rsa_public_key"].read_bytes())
    assert private_key.public_key().public_numbers() == public_key.public_numbers()


def test_tls_cert_covers_dev_hostnames(tmp_path, monkeypatch):
    """The self-signed cert is valid for the names dev clients use"""
    _use_tmp_dir(tmp_path, monkeypatch)
    paths = dev_secrets.ensure_dev_secrets()

    cert = x509.load_pem_x509_certificate(paths["tls_cert"].read_bytes())
    alt_names = cert.extensions.get_extension_for_class(
        x509.SubjectAlternativeName
    ).value
    names = alt_names.get_values_for_type(x509.DNSName)
    assert "localhost" in names
    assert "protohaven_api_oidc" in names
    # The private key in tls_key.pem is the one that signed the cert
    key = serialization.load_pem_private_key(
        paths["tls_key"].read_bytes(), password=None
    )
    assert key.public_key().public_numbers() == cert.public_key().public_numbers()


def test_ensure_dev_secrets_is_idempotent(tmp_path, monkeypatch):
    """Existing dev secrets are reused rather than regenerated"""
    _use_tmp_dir(tmp_path, monkeypatch)
    first = dev_secrets.ensure_dev_secrets()
    before = {k: p.read_bytes() for k, p in first.items()}

    second = dev_secrets.ensure_dev_secrets()
    assert first == second
    assert {k: p.read_bytes() for k, p in second.items()} == before


def test_apply_dev_secrets_exports_missing_values(tmp_path, mocker, monkeypatch):
    """Unset session secret and RSA key are generated and exported"""
    _use_tmp_dir(tmp_path, monkeypatch)
    monkeypatch.delenv("OIDC_SESSION_SECRET", raising=False)
    monkeypatch.delenv("OIDC_RSA_PRIVATE_KEY", raising=False)
    mocker.patch.object(
        dev_secrets,
        "get_config",
        side_effect=lambda k, d=None: {
            "general/server_mode": "dev",
            "oidc/session_secret": "${OIDC_SESSION_SECRET}",
            "oidc/rsa_private_key": "",
            "oidc/issuer": "https://localhost:5002",
        }.get(k, d),
    )

    ssl_context = dev_secrets.apply_dev_secrets()

    assert (
        os.environ["OIDC_SESSION_SECRET"]
        == (tmp_path / dev_secrets.SESSION_SECRET_FILE).read_text().strip()
    )
    assert "BEGIN" in os.environ["OIDC_RSA_PRIVATE_KEY"]
    # Escaped so that it survives YAML substitution in config.yaml
    assert "\n" not in os.environ["OIDC_RSA_PRIVATE_KEY"]
    assert "\\n" in os.environ["OIDC_RSA_PRIVATE_KEY"]
    # https issuer means we serve TLS with the generated certificate
    assert ssl_context == (
        str(tmp_path / dev_secrets.TLS_CERT_FILE),
        str(tmp_path / dev_secrets.TLS_KEY_FILE),
    )


def test_apply_dev_secrets_respects_configured_values(tmp_path, mocker, monkeypatch):
    """Configured secrets are left alone, and http issuers don't use TLS"""
    _use_tmp_dir(tmp_path, monkeypatch)
    monkeypatch.delenv("OIDC_SESSION_SECRET", raising=False)
    monkeypatch.delenv("OIDC_RSA_PRIVATE_KEY", raising=False)
    mocker.patch.object(
        dev_secrets,
        "get_config",
        side_effect=lambda k, d=None: {
            "general/server_mode": "dev",
            "oidc/session_secret": "configured_secret",  # pragma: allowlist secret
            "oidc/rsa_private_key": "configured_key",  # pragma: allowlist secret
            "oidc/issuer": "http://localhost:5002",
        }.get(k, d),
    )

    assert dev_secrets.apply_dev_secrets() is None
    assert "OIDC_SESSION_SECRET" not in os.environ
    assert "OIDC_RSA_PRIVATE_KEY" not in os.environ


def test_apply_dev_secrets_noop_in_prod(tmp_path, mocker, monkeypatch):
    """Production never generates secrets"""
    _use_tmp_dir(tmp_path, monkeypatch)
    mocker.patch.object(
        dev_secrets,
        "get_config",
        side_effect=lambda k, d=None: "prod" if k == "general/server_mode" else d,
    )

    assert dev_secrets.apply_dev_secrets() is None
    assert not list(tmp_path.iterdir())


def test_dev_secrets_dir_defaults_to_repo_dot_dir(monkeypatch):
    """Without an override, dev secrets live in the gitignored .dev_secrets"""
    monkeypatch.delenv(dev_secrets.DEV_SECRETS_DIR_ENV, raising=False)
    assert dev_secrets.dev_secrets_dir().name == ".dev_secrets"
