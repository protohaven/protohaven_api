"""OIDC client configuration helpers."""

import logging
import os

from protohaven_api.config import load_yaml_with_env_substitution

log = logging.getLogger(__name__)

OIDC_CONFIG_YAML_PATH = "oidc_config.yaml"
OIDC_CONFIG_YAML_ENV = "OIDC_CONFIG"


def unset(value):
    """Return True for empty config values and unsubstituted env placeholders."""
    if value is None:
        return True
    if isinstance(value, str):
        stripped = value.strip()
        return not stripped or stripped.startswith("${")
    return False


def parse_clients(raw_clients):
    """Convert config clients into a list of valid client dicts."""
    result = []
    for client in raw_clients or []:
        if not isinstance(client, dict):
            continue
        client_id = str(client.get("client_id", "")).strip()
        client_secret = str(client.get("client_secret", "")).strip()
        redirect_uris = [
            str(uri).strip()
            for uri in (client.get("redirect_uris") or [])
            if not unset(uri)
        ]
        if not unset(client_id) and not unset(client_secret) and redirect_uris:
            result.append(
                {
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "redirect_uris": redirect_uris,
                }
            )
        else:
            log.warning(
                "Ignoring OIDC client %r: client_id, client_secret and at least one "
                "redirect_uri are required (unsubstituted env placeholders are "
                "treated as unset)",
                client_id or "(missing client_id)",
            )
    return result


def load_clients(config_path=None):
    """Load OIDC clients from the standalone oidc_config.yaml file.

    The file is expected to contain a top-level ``clients`` list with the
    same shape as the former ``oidc/clients`` config section. For backward
    compatibility, a bare top-level list of clients is also accepted.
    """
    if config_path is None:
        config_path = os.getenv(OIDC_CONFIG_YAML_ENV) or os.path.join(
            os.path.dirname(__file__), "..", OIDC_CONFIG_YAML_PATH
        )

    log.info("Loading OIDC clients from %s", config_path)
    raw_config = load_yaml_with_env_substitution(config_path)
    if isinstance(raw_config, dict):
        raw_clients = raw_config.get("clients")
    else:
        raw_clients = raw_config
    return parse_clients(raw_clients)


def describe_client(client):
    """Return a log-safe summary of a configured client.

    The client secret is deliberately omitted so startup logs can be shared
    without leaking credentials.
    """
    return f"{client['client_id']} -> {', '.join(client['redirect_uris'])}"


def find_client(app, client_id):
    """Return the configured client with the given client_id, if any."""
    for client in app.config["OIDC_CLIENTS"]:
        if client["client_id"] == client_id:
            return client
    return None


def valid_redirect_uri(client, redirect_uri):
    """Return True when redirect_uri is registered for the client."""
    return redirect_uri in client["redirect_uris"]
