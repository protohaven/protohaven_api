"""OAuth integration with Neon CRM"""

import logging
import urllib.parse

import requests

from protohaven_api.config import get_config

log = logging.getLogger("oauth")


def is_dev():
    """Return True when running against the fake/dev Neon service"""
    return str(get_config("general/server_mode", "prod")).lower() != "prod"


def dev_account_id():
    """Return the Neon account ID used for logins in dev mode

    Set by neon/dev_account_id ($NEON_DEV_ACCOUNT_ID); see .env.default for the
    default fake account.
    """
    neon_id = str(get_config("neon/dev_account_id", "") or "").strip()
    if not neon_id or neon_id.startswith("${"):
        raise RuntimeError(
            "neon/dev_account_id ($NEON_DEV_ACCOUNT_ID) must be set to log in "
            "in dev mode; see .env.default"
        )
    return neon_id


def prep_request(redirect_uri):
    """Prepare an oauth URI"""
    if is_dev():
        # There's no Neon CRM in dev, so skip the consent screen and bounce
        # straight back to the redirect URI with our dev account ID as the
        # authorization code. retrieve_token() turns it back into a token.
        neon_id = dev_account_id()
        log.info("Dev mode: logging in as fake Neon account %s", neon_id)
        sep = "&" if urllib.parse.urlparse(redirect_uri).query else "?"
        return f"{redirect_uri}{sep}code={neon_id}"
    redirect_uri = urllib.parse.quote_plus(
        redirect_uri.replace("localhost", "127.0.0.1")
    )
    client_id = get_config("neon/oauth_client_id")
    result = (
        "https://protohaven.app.neoncrm.com/np/oauth/auth?"
        + f"response_type=code&client_id={client_id}&redirect_uri={redirect_uri}"
    )
    return result


def logout_uri():
    """Return the Neon CRM SSO logout URL"""
    if is_dev():
        # Nothing to log out of upstream in dev; go back to the app root.
        return "/"
    app_url = get_config("neon/app_url", "https://protohaven.app.neoncrm.com/")
    return f"{app_url.rstrip('/')}/nx/logout"


def retrieve_token(redirect_uri, authorization_code):
    """Get the user token (i.e. the user's account_id) after a successful OAuth"""
    if is_dev():
        # See prep_request: in dev the authorization code *is* the account ID.
        log.info(
            "Dev mode: treating code as fake Neon account ID %s", authorization_code
        )
        return {"access_token": authorization_code}
    rep = requests.post(
        "https://app.neoncrm.com/np/oauth/token",
        data={
            "client_id": get_config("neon/oauth_client_id"),
            "client_secret": get_config("neon/oauth_client_secret"),
            "redirect_uri": redirect_uri,
            "code": authorization_code,
            "grant_type": "authorization_code",
        },
        timeout=5.0,
    )
    rep.raise_for_status()
    return rep.json()
