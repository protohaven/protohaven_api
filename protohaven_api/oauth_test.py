"""Tests for Neon OAuth helpers"""

import pytest

from protohaven_api import oauth


def test_prep_request(mocker):
    """prep_request URL-encodes localhost redirects and includes the client ID"""
    mocker.patch.object(oauth, "is_dev", return_value=False)
    mocker.patch.object(oauth, "get_config", return_value="CLIENT_ID")
    got = oauth.prep_request("http://localhost/callback")
    assert "client_id=CLIENT_ID" in got
    assert "127.0.0.1" in got
    assert "redirect_uri=http%3A%2F%2F127.0.0.1%2Fcallback" in got


def test_logout_uri(mocker):
    """logout_uri builds the Neon SSO logout URL from the configured app URL"""
    mocker.patch.object(oauth, "is_dev", return_value=False)
    mocker.patch.object(
        oauth, "get_config", return_value="https://protohaven.app.neoncrm.com/"
    )
    assert oauth.logout_uri() == "https://protohaven.app.neoncrm.com/nx/logout"


def test_logout_uri_dev(mocker):
    """There's no upstream SSO session to end in dev"""
    mocker.patch.object(oauth, "is_dev", return_value=True)
    assert oauth.logout_uri() == "/"


def test_retrieve_token(mocker):
    """retrieve_token posts the authorization code and returns JSON"""
    mocker.patch.object(oauth, "is_dev", return_value=False)
    mocker.patch.object(
        oauth,
        "get_config",
        side_effect=lambda k: {
            "neon/oauth_client_id": "CLIENT_ID",
            "neon/oauth_client_secret": "CLIENT_SECRET",  # pragma: allowlist secret
        }[k],
    )
    rep = mocker.MagicMock()
    rep.json.return_value = {"access_token": "TOKEN"}
    post = mocker.patch.object(oauth.requests, "post", return_value=rep)

    got = oauth.retrieve_token("http://localhost/callback", "CODE")

    assert got == {"access_token": "TOKEN"}
    rep.raise_for_status.assert_called_once()
    assert post.call_args.kwargs["timeout"] == 5.0
    assert post.call_args.kwargs["data"]["code"] == "CODE"
    secret_key = "client_" + "secret"  # pragma: allowlist secret
    sent = post.call_args.kwargs["data"]
    assert sent[secret_key] == "CLIENT_SECRET"  # pragma: allowlist secret


def test_prep_request_dev(mocker):
    """In dev, prep_request skips Neon and returns the dev account as the code"""
    mocker.patch.object(oauth, "is_dev", return_value=True)
    mocker.patch.object(oauth, "dev_account_id", return_value="1234")
    post = mocker.patch.object(oauth.requests, "post")
    got = oauth.prep_request("http://localhost/callback")
    assert got == "http://localhost/callback?code=1234"
    post.assert_not_called()


def test_prep_request_dev_keeps_existing_query(mocker):
    """The dev code is appended to a redirect URI that already has a query"""
    mocker.patch.object(oauth, "is_dev", return_value=True)
    mocker.patch.object(oauth, "dev_account_id", return_value="1234")
    got = oauth.prep_request("http://localhost/callback?state=abc")
    assert got == "http://localhost/callback?state=abc&code=1234"


def test_retrieve_token_dev(mocker):
    """In dev, the authorization code is already the Neon account ID"""
    mocker.patch.object(oauth, "is_dev", return_value=True)
    post = mocker.patch.object(oauth.requests, "post")
    got = oauth.retrieve_token("http://localhost/callback", "1234")
    assert got == {"access_token": "1234"}
    post.assert_not_called()


def test_dev_account_id(mocker):
    """The dev login account comes from config (.env.default by default)"""
    mocker.patch.object(oauth, "get_config", return_value="8888")
    assert oauth.dev_account_id() == "8888"


def test_dev_account_id_required(mocker):
    """An unset dev account is an error rather than a silent fallback"""
    for value in (None, "", "  ", "${NEON_DEV_ACCOUNT_ID}"):
        mocker.patch.object(oauth, "get_config", return_value=value)
        with pytest.raises(RuntimeError, match="NEON_DEV_ACCOUNT_ID"):
            oauth.dev_account_id()


def test_is_dev(mocker):
    """Only prod mode talks to the real Neon CRM"""
    mocker.patch.object(oauth, "get_config", return_value="prod")
    assert not oauth.is_dev()
    mocker.patch.object(oauth, "get_config", return_value="dev")
    assert oauth.is_dev()
