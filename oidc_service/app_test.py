"""Tests for the standalone OIDC provider."""

import logging
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlparse

import jwt
import pytest

from oidc_service import app as oidc_app
from oidc_service import auth_codes, clients

ISSUER = "http://127.0.0.1:5002"
REDIRECT_URI = "http://localhost:6875/oidc/callback"


def _config():
    return {
        "oidc/issuer": ISSUER,
        "oidc/session_secret": "test-session-secret",  # pragma: allowlist secret
        "oidc/rsa_private_key": None,
        "oidc/access_token_ttl_sec": 3600,
        "oidc/id_token_ttl_sec": 3600,
        "oidc/auth_code_ttl_sec": 600,
        "oidc/clients": [
            {
                "client_id": "bookstack",
                "client_secret": "bookstack-secret",  # pragma: allowlist secret
                "redirect_uris": [REDIRECT_URI],
            }
        ],
    }


@pytest.fixture(name="app")
def fixture_app(mocker):
    """Create a Flask OIDC app with a deterministic test config."""
    cfg = _config()
    mocker.patch.object(
        oidc_app,
        "get_config",
        side_effect=lambda path, default=None: cfg.get(path, default),
    )
    mocker.patch.object(
        oidc_app.clients,
        "load_clients",
        return_value=clients.parse_clients(cfg["oidc/clients"]),
    )
    app = oidc_app.create_app()
    app.config["TESTING"] = True
    return app


@pytest.fixture(name="client")
def fixture_client(app):
    """Provide a Flask test client."""
    return app.test_client()


def _member():
    member = MagicMock()
    member.neon_id = "1234"
    member.name = "Ada Lovelace"
    member.email = "ada@example.com"
    member.clearances = ["FRG: Forge"]
    member.roles = [{"name": "Admin"}, {"name": "Instructor"}]
    member.account_current_membership_status = "Active"
    return member


def test_member_claims_marks_active_members_as_active_members_group():
    """Active Neon members receive a group that Headscale can allow-list."""
    claims = oidc_app.claims.member_claims(_member(), ["openid"])

    assert claims["member"] is True
    assert claims["groups"] == ["active_members"]


def test_member_claims_omits_active_members_group_for_inactive():
    """Non-active Neon members do not receive the active_members group."""
    member = _member()
    member.account_current_membership_status = "Inactive"

    claims = oidc_app.claims.member_claims(member, ["openid"])

    assert claims["member"] is False
    assert not claims["groups"]


def _oidc_request():
    return {
        "client_id": "bookstack",
        "redirect_uri": REDIRECT_URI,
        "scope": "openid profile email roles clearances",
        "state": "xyz",
        "nonce": "abc",
    }


def _auth_code(app, user_claims=None):
    return auth_codes.create_auth_code(
        app,
        _oidc_request(),
        user_claims
        or {
            "sub": "1234",
            "neon_id": "1234",
            "groups": ["active_members"],
        },
    )


def test_prod_requires_configured_signing_key(mocker):
    """Production mode fails fast instead of generating an ephemeral key."""
    cfg = _config()
    cfg["general/server_mode"] = "prod"
    mocker.patch.object(
        oidc_app,
        "get_config",
        side_effect=lambda path, default=None: cfg.get(path, default),
    )
    mocker.patch.object(
        oidc_app.clients,
        "load_clients",
        return_value=clients.parse_clients(cfg["oidc/clients"]),
    )

    with pytest.raises(RuntimeError):
        oidc_app.create_app()


def test_prod_requires_configured_session_secret(mocker):
    """Production mode also fails fast without a session signing secret."""
    cfg = _config()
    cfg["general/server_mode"] = "prod"
    cfg["oidc/session_secret"] = None
    cfg["oidc/rsa_private_key"] = (
        "unused-because-session-secret-fails-first"  # pragma: allowlist secret
    )
    mocker.patch.object(
        oidc_app,
        "get_config",
        side_effect=lambda path, default=None: cfg.get(path, default),
    )
    mocker.patch.object(
        oidc_app.clients,
        "load_clients",
        return_value=clients.parse_clients(cfg["oidc/clients"]),
    )

    with pytest.raises(RuntimeError):
        oidc_app.create_app()


def test_auth_code_is_opaque(app):
    """Authorization codes do not expose their claims to URL/proxy logs."""
    code = _auth_code(
        app, {"sub": "1234", "email": "never-put-this-in-a-url@example.com"}
    )
    assert "never-put-this-in-a-url@example.com" not in code
    assert "1234" not in code


def test_authorize_lockout_after_failed_attempts(mocker):
    """Repeated invalid authorize requests lock the caller out."""
    cfg = _config()
    cfg["oidc/auth_failure_lockout_threshold"] = 1
    mocker.patch.object(
        oidc_app,
        "get_config",
        side_effect=lambda path, default=None: cfg.get(path, default),
    )
    mocker.patch.object(
        oidc_app.clients,
        "load_clients",
        return_value=clients.parse_clients(cfg["oidc/clients"]),
    )
    app = oidc_app.create_app()
    client = app.test_client()
    query_string = {
        "client_id": "unknown",
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": "openid",
    }

    assert client.get("/authorize", query_string=query_string).status_code == 400
    assert client.get("/authorize", query_string=query_string).status_code == 429


def test_token_lockout_after_failed_attempts(mocker):
    """Repeated invalid token requests lock the caller out."""
    cfg = _config()
    cfg["oidc/auth_failure_lockout_threshold"] = 1
    mocker.patch.object(
        oidc_app,
        "get_config",
        side_effect=lambda path, default=None: cfg.get(path, default),
    )
    mocker.patch.object(
        oidc_app.clients,
        "load_clients",
        return_value=clients.parse_clients(cfg["oidc/clients"]),
    )
    app = oidc_app.create_app()
    client = app.test_client()
    data = {
        "grant_type": "authorization_code",
        "code": "bad-code",
        "redirect_uri": REDIRECT_URI,
        "client_id": "unknown",
        "client_secret": "bad-secret",  # pragma: allowlist secret
    }

    assert client.post("/token", data=data).status_code == 401
    assert client.post("/token", data=data).status_code == 429


def test_openid_configuration(client):
    """Discovery metadata points at this service."""
    rep = client.get("/.well-known/openid-configuration")
    assert rep.status_code == 200
    data = rep.get_json()
    assert data["issuer"] == ISSUER
    assert data["authorization_endpoint"] == f"{ISSUER}/authorize"
    assert data["jwks_uri"] == f"{ISSUER}/jwks.json"
    assert "RS256" in data["id_token_signing_alg_values_supported"]


def test_load_clients_reads_separate_yaml(tmp_path):
    """OIDC clients are loaded from oidc_config.yaml instead of config.yaml."""
    config_path = tmp_path / "oidc_config.yaml"
    config_path.write_text(
        """
clients:
  - client_id: bookstack
    client_secret: bookstack-secret
    redirect_uris:
      - http://localhost:6875/oidc/callback
""",
        encoding="utf8",
    )

    parsed = clients.load_clients(str(config_path))

    assert [c["client_id"] for c in parsed] == ["bookstack"]
    assert parsed[0]["redirect_uris"] == ["http://localhost:6875/oidc/callback"]


def test_load_clients_accepts_bare_client_list(tmp_path):
    """A bare top-level client list remains supported for compatibility."""
    config_path = tmp_path / "oidc_config.yaml"
    config_path.write_text(
        """
- client_id: nocodb
  client_secret: nocodb-secret
  redirect_uris:
    - http://localhost:9090/api/v1/oauth2/callback
""",
        encoding="utf8",
    )

    parsed = clients.load_clients(str(config_path))

    assert [c["client_id"] for c in parsed] == ["nocodb"]


def test_parse_clients_ignores_unsubstituted_env_placeholders():
    """Clients with missing env values are ignored instead of being used."""
    parsed = clients.parse_clients(
        [
            {
                "client_id": "ok",
                "client_secret": "secret",  # pragma: allowlist secret
                "redirect_uris": ["http://localhost/callback"],
            },
            {
                "client_id": "${OIDC_BOOKSTACK_CLIENT_ID}",
                "client_secret": "${OIDC_BOOKSTACK_CLIENT_SECRET}",
                "redirect_uris": ["${OIDC_BOOKSTACK_REDIRECT_URI}"],
            },
        ]
    )
    assert [c["client_id"] for c in parsed] == ["ok"]


def test_parse_clients_warns_about_incomplete_client(caplog):
    """Skipped clients are reported so misconfigured env vars are visible."""
    with caplog.at_level(logging.WARNING, logger="oidc_service.clients"):
        clients.parse_clients(
            [
                {
                    "client_id": "half-configured",
                    "client_secret": "${OIDC_NOCODB_CLIENT_SECRET}",
                    "redirect_uris": ["http://localhost/callback"],
                }
            ]
        )

    assert "Ignoring OIDC client 'half-configured'" in caplog.text


def test_startup_logs_configured_clients(mocker, caplog):
    """Startup logs each configured client without leaking its secret."""
    cfg = _config()
    mocker.patch.object(
        oidc_app,
        "get_config",
        side_effect=lambda path, default=None: cfg.get(path, default),
    )
    mocker.patch.object(
        oidc_app.clients,
        "load_clients",
        return_value=clients.parse_clients(cfg["oidc/clients"]),
    )

    with caplog.at_level(logging.INFO, logger="oidc_service"):
        oidc_app.create_app()

    assert "Configured 1 OIDC client(s)" in caplog.text
    assert f"bookstack -> {REDIRECT_URI}" in caplog.text
    assert "bookstack-secret" not in caplog.text


def test_describe_client_omits_secret():
    """The client summary is safe to print on startup."""
    summary = clients.describe_client(
        {
            "client_id": "bookstack",
            "client_secret": "super-secret",  # pragma: allowlist secret
            "redirect_uris": [REDIRECT_URI],
        }
    )

    assert summary == f"bookstack -> {REDIRECT_URI}"
    assert "super-secret" not in summary


def test_jwks_contains_rsa_key(client):
    """JWKS returns a usable RSA public key."""
    rep = client.get("/jwks.json")
    assert rep.status_code == 200
    keys = rep.get_json()["keys"]
    assert len(keys) == 1
    assert keys[0]["kty"] == "RSA"
    assert keys[0]["alg"] == "RS256"


def test_authorize_redirects_to_neon_and_stores_request(mocker, client):
    """A valid OIDC request is stored and forwarded to Neon CRM."""
    mocker.patch.object(oidc_app.oauth, "prep_request", return_value="http://neon/auth")

    rep = client.get(
        "/authorize",
        query_string={
            "client_id": "bookstack",
            "redirect_uri": REDIRECT_URI,
            "response_type": "code",
            "scope": "openid profile email",
            "state": "xyz",
            "nonce": "abc",
        },
    )

    assert rep.status_code == 302
    assert rep.location == "http://neon/auth"
    with client.session_transaction() as session:
        stored = session["oidc_request"]
        assert stored["client_id"] == "bookstack"
        assert stored["redirect_uri"] == REDIRECT_URI
        assert stored["scope"] == "openid profile email"


def test_authorize_dev_skips_neon_oauth(mocker, client):
    """In dev, /authorize bounces straight back to our own /callback instead of Neon"""
    mocker.patch.object(oidc_app.oauth, "is_dev", return_value=True)
    mocker.patch.object(oidc_app.oauth, "dev_account_id", return_value="8888")

    rep = client.get(
        "/authorize",
        query_string={
            "client_id": "bookstack",
            "redirect_uri": REDIRECT_URI,
            "response_type": "code",
            "scope": "openid profile email",
            "state": "xyz",
        },
    )

    assert rep.status_code == 302
    location = urlparse(rep.location)
    assert location.path == "/callback"
    assert parse_qs(location.query)["code"] == ["8888"]
    with client.session_transaction() as session:
        assert session["oidc_request"]["client_id"] == "bookstack"


def test_dev_login_round_trip(mocker, client):
    """Following the dev redirect logs in as the fake Neon account"""
    mocker.patch.object(oidc_app.oauth, "is_dev", return_value=True)
    mocker.patch.object(oidc_app.oauth, "dev_account_id", return_value="8888")
    mocker.patch.object(oidc_app.claims, "fetch_neon_member", return_value=_member())

    rep = client.get(
        "/authorize",
        query_string={
            "client_id": "bookstack",
            "redirect_uri": REDIRECT_URI,
            "response_type": "code",
            "scope": "openid profile email",
            "state": "xyz",
        },
    )
    callback = urlparse(rep.location)
    rep = client.get(f"{callback.path}?{callback.query}")

    assert rep.status_code == 302
    params = parse_qs(urlparse(rep.location).query)
    assert params["state"] == ["xyz"]
    # An OIDC auth code is issued; the dev Neon account ID is not leaked to the client
    assert params["code"][0] != "8888"


def test_authorize_rejects_unknown_client(client):
    """Authorization rejects clients that are not configured."""
    rep = client.get(
        "/authorize",
        query_string={
            "client_id": "unknown",
            "redirect_uri": REDIRECT_URI,
            "response_type": "code",
            "scope": "openid",
        },
    )
    assert rep.status_code == 400
    assert rep.get_json()["error"] == "unauthorized_client"


def test_callback_redirects_with_signed_code(mocker, app, client):
    """Neon callback fetches the member and returns an OIDC code."""
    mocker.patch.object(
        oidc_app.oauth, "retrieve_token", return_value={"access_token": "1234"}
    )
    mocker.patch.object(oidc_app.claims, "fetch_neon_member", return_value=_member())
    with client.session_transaction() as session:
        session["oidc_request"] = _oidc_request()

    rep = client.get("/callback?code=NEON_CODE")

    assert rep.status_code == 302
    location = urlparse(rep.location)
    assert location.scheme == "http"
    assert location.netloc == "localhost:6875"
    assert location.path == "/oidc/callback"
    params = parse_qs(location.query)
    assert params["state"] == ["xyz"]
    code = params["code"][0]
    decoded = auth_codes.load_auth_code(app, code)
    assert decoded["claims"]["sub"] == "1234"
    assert decoded["claims"]["roles"] == ["Admin", "Instructor"]
    assert decoded["claims"]["groups"] == ["active_members"]
    assert decoded["claims"]["email"] == "ada@example.com"


def test_token_endpoint_returns_signed_jwts(app, client):
    """The token endpoint exchanges a valid code for OIDC tokens."""
    code = _auth_code(app)

    rep = client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "client_id": "bookstack",
            "client_secret": "bookstack-secret",  # pragma: allowlist secret
        },
    )

    assert rep.status_code == 200
    data = rep.get_json()
    assert data["token_type"] == "Bearer"
    id_token = jwt.decode(
        data["id_token"],
        app.config["OIDC_PUBLIC_KEY"],
        algorithms=["RS256"],
        audience="bookstack",
    )
    assert id_token["iss"] == ISSUER
    assert id_token["sub"] == "1234"
    assert id_token["nonce"] == "abc"


def test_token_endpoint_rejects_code_reuse(app, client):
    """Authorization codes are single-use."""
    code = _auth_code(app)
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT_URI,
        "client_id": "bookstack",
        "client_secret": "bookstack-secret",  # pragma: allowlist secret
    }
    assert client.post("/token", data=data).status_code == 200
    assert client.post("/token", data=data).status_code == 400


def test_userinfo_returns_claims_for_access_token(app, client):
    """Userinfo accepts the access token issued by the token endpoint."""
    code = _auth_code(app)
    token_rep = client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "client_id": "bookstack",
            "client_secret": "bookstack-secret",  # pragma: allowlist secret
        },
    )
    access_token = token_rep.get_json()["access_token"]

    rep = client.get("/userinfo", headers={"Authorization": f"Bearer {access_token}"})

    assert rep.status_code == 200
    assert rep.get_json()["sub"] == "1234"
    assert rep.get_json()["groups"] == ["active_members"]


def test_userinfo_rejects_id_token(app, client):
    """ID tokens must not be accepted as access tokens."""
    code = _auth_code(app)
    token_rep = client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "client_id": "bookstack",
            "client_secret": "bookstack-secret",  # pragma: allowlist secret
        },
    )
    id_token = token_rep.get_json()["id_token"]

    rep = client.get("/userinfo", headers={"Authorization": f"Bearer {id_token}"})

    assert rep.status_code == 401
