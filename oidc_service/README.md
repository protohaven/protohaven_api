# Protohaven OIDC service

This directory contains a small, standalone Flask application that acts as an
OpenID Connect (OIDC) provider for hosted Protohaven services such as Bookstack
and NocoDB.

It does not implement its own password authentication. Instead it reuses the
existing Neon CRM OAuth integration in `protohaven_api/oauth.py` and the Neon
account integration in `protohaven_api/integrations/neon_base.py`.

## How it works

1. A hosted service (OIDC client) redirects a browser to `/authorize`.
2. `/authorize` validates the OIDC client and redirects the browser to Neon
   CRM's OAuth endpoint.
3. Neon CRM returns the browser to `/callback`.
4. `/callback` exchanges the Neon code for a Neon account ID, fetches account
   data with `neon_base.fetch_account`, and redirects back to the OIDC client
   with a short-lived authorization code.
5. The OIDC client calls `/token` to exchange that code for an access token and
   signed ID token.
6. `/userinfo` returns the same identity/authorization claims for the access
   token.

## Endpoints

- `GET /.well-known/openid-configuration` - OIDC discovery document
- `GET /jwks.json` - public signing key
- `GET /authorize` - OIDC authorization endpoint
- `GET /callback` - Neon CRM OAuth callback (do not call directly)
- `POST /token` - OIDC token endpoint
- `GET /userinfo` / `POST /userinfo` - userinfo endpoint
- `GET /health` - health check

## Configuration

The service reads the repository `config.yaml` (or `$PH_CONFIG`) through the
shared `protohaven_api.config.get_config` helper. The following `oidc` section
values are used:

| Key | Purpose |
| --- | --- |
| `oidc/issuer` | Public base URL for this service, e.g. `https://oidc.protohaven.org` |
| `oidc/session_secret` | Flask session signing secret. Required in production; in dev it is generated on first start (see "Development mode"). |
| `oidc/rsa_private_key` | PEM RSA private key used to sign JWTs. Required in production; in dev it is generated on first start (see "Development mode"). |
| `oidc/access_token_ttl_sec` | Access token lifetime (default 3600) |
| `oidc/id_token_ttl_sec` | ID token lifetime (default 3600) |
| `oidc/auth_code_ttl_sec` | Authorization code lifetime (default 600) |
| `oidc/authorize_rate_limit_per_min` | Allowed `/authorize` requests per IP per minute (default 60) |
| `oidc/token_rate_limit_per_min` | Allowed `/token` requests per IP per minute (default 30) |
| `oidc/auth_failure_lockout_threshold` | Failed auth attempts before a temporary lockout (default 10) |
| `oidc/auth_failure_lockout_sec` | Lockout duration in seconds (default 900) |

OIDC clients are not part of `config.yaml`. They are listed in a separate
`oidc_config.yaml` (override the path with `$OIDC_CONFIG`) under a top-level
`clients` key:

```yaml
clients:
  - client_id: ${OIDC_BOOKSTACK_CLIENT_ID}
    client_secret: ${OIDC_BOOKSTACK_CLIENT_SECRET}
    redirect_uris:
      - ${OIDC_BOOKSTACK_REDIRECT_URI}
```

Each client requires `client_id`, `client_secret`, and at least one
`redirect_uris` entry. The file uses the same `${ENV_VAR}` substitution as
`config.yaml`.

On startup the service logs the path of the client config file, each usable
client's `client_id` and registered `redirect_uris` (never its secret), and a
warning for any entry skipped because a value was missing or an env var was
left unsubstituted.

For production, set `OIDC_ISSUER` to the externally reachable URL and configure
a persistent `OIDC_RSA_PRIVATE_KEY` (use `\n` for line breaks in env files) and
`OIDC_SESSION_SECRET`.

Neon OAuth credentials and Neon API keys come from the existing `neon` section.
The Neon OAuth client must have `{issuer}/callback` registered as a redirect
URI.

## Development mode

When `general/server_mode` is not `prod`, the service runs against fake Neon
data instead of the real CRM:

- `/authorize` skips the Neon OAuth consent screen and immediately redirects
  back to the client with the Neon account ID from `neon/dev_account_id`
  (`$NEON_DEV_ACCOUNT_ID`, `8888` = "Tech Lead" in `.env.default`) used as the
  authorization code; `/token` exchanges that code for the same ID. No Neon API
  credentials are needed locally. The service refuses to log in if
  `NEON_DEV_ACCOUNT_ID` is unset.
- Account details (email, roles, clearances, membership) are fetched through
  `DevConnector`/`dev_neon.py` from the fake data loaded into NocoDB by
  `nocodb/init_or_update_nocodb.sh`.
- Any secret that isn't already configured is randomly generated on first start
  and kept in `$OIDC_DEV_SECRETS_DIR` (default: `<repo>/.dev_secrets`, which is
  gitignored). `oidc_service/dev_secrets.py` writes:

  | File | Used as |
  | --- | --- |
  | `session_secret` | `OIDC_SESSION_SECRET` (if unset) |
  | `rsa_private_key.pem` | `OIDC_RSA_PRIVATE_KEY` (if unset) |
  | `oidc_public_key.pem` | `OIDC_PUBLIC_KEY` for the dev BookStack (`file:///dev_secrets/oidc_public_key.pem`) |
  | `tls_cert.pem`, `tls_key.pem` | HTTPS serving when `oidc/issuer` is `https://` |

  Delete the directory to rotate all of them. Secret values you *do* specify
  (e.g. in `.env.secret` or the environment) always win.

The dev TLS certificate is self-signed (SANs: `localhost`, `oidc.localhost`,
`protohaven_api_oidc`, `127.0.0.1`). BookStack refuses to talk to OIDC endpoints
that aren't HTTPS, so the local BookStack trusts it via
`bookstack/trust_dev_oidc_cert.sh`. Trust it in your own browser/tools the same
way if you call the service directly:

```bash
# e.g. with curl
curl --cacert .dev_secrets/tls_cert.pem https://localhost:5002/health
```

## Running locally

```bash
python3 -m venv venv
venv/bin/pip install -r requirements.txt

# Serves HTTPS with a generated certificate; PH_SERVER_MODE=dev is the default
venv/bin/python -m oidc_service.main
```

Then configure a test OIDC client in `oidc_config.yaml` (or point `OIDC_CONFIG`
at another file) and point it at
`https://localhost:5002/.well-known/openid-configuration`.

The same service also runs as the `oidc` container in the repository root
`compose.yaml` (`docker compose watch oidc`), which is already configured as an
OIDC client of the local BookStack (see `bookstack/README.md`). Set
`OIDC_ISSUER=https://localhost:5002` (the dev default in `.env.default`).

## Operational notes

Authorization codes are encrypted and short-lived, and they are single-use.
Replay protection uses in-process storage with TTL cleanup. Rate limiting and
failed-auth lockouts are also process-local, so this service is designed for a
single OIDC worker. Replace the in-process stores with a shared store before
running multiple workers.

In production the service refuses to start without both `oidc/session_secret`
and `oidc/rsa_private_key`. It also enables `Secure` session cookies when
`oidc/issuer` is HTTPS.

## Tokens and claims

Tokens are signed RS256 JWTs. The service always includes the following claims
for authorization purposes:

- `sub` / `neon_id` - Neon account ID
- `roles` - Neon "API server role" custom field values
- `clearances` - Neon "Clearances" custom field values
- `member` - whether the Neon account currently has Active membership
- `groups` - `["active_members"]` for active members, otherwise `[]`

This lets OIDC clients such as Headscale use `allowed_groups: ["active_members"]`
to grant access only to active members.

`name` and `preferred_username` are included when the client requests the
`profile` scope. `email` is included when the client requests the `email` scope.
