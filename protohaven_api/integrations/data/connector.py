"""Connects to various dependencies, or serves mock data depending on the
configured state of the server"""

import base64
import datetime
import json
import logging
import random
import time
from email.mime.text import MIMEText
from functools import lru_cache
from typing import Any, Literal
from urllib.parse import urlencode, urljoin

import asana
import requests
from google.oauth2 import service_account  # pylint: disable=no-name-in-module
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from square_legacy.client import Client as SquareClient
from wyze_sdk import Client

from protohaven_api.config import get_config
from protohaven_api.integrations import discord_bot

log = logging.getLogger("integrations.data.connector")


def _fmt_content(content) -> str:
    """Return response content as a string, decoding bytes when needed."""
    if isinstance(content, bytes):
        return content.decode(errors="replace")
    return str(content)


class Connector:  # pylint: disable=too-many-public-methods
    """Provides production access to dependencies."""

    def __init__(self):
        self.timeout = get_config("connector/timeout")
        self.backup_timeout = get_config("connector/backup_timeout")
        self.max_attempts = get_config("connector/num_attempts")
        self.max_retry_delay_sec = get_config("connector/max_retry_delay_sec")
        self.nocodb_tables = self._parse_nocodb_tables(
            get_config("connector/nocodb_tables", "")
        )

    @staticmethod
    def _parse_nocodb_tables(raw: Any) -> set[str]:
        """Parse the connector/nocodb_tables CSV value into a set of table names."""
        if raw is None:
            return set()
        return {s.strip() for s in str(raw).split(",") if s.strip()}

    def neon_request(self, api_key, *args, **kwargs):
        """Make a neon request"""
        auth = (get_config("neon/domain"), api_key)
        # log.info(f"{auth} {args} {kwargs}")

        for i in range(self.max_attempts):
            try:
                r = requests.request(*args, **kwargs, auth=auth, timeout=self.timeout)
            except requests.exceptions.ReadTimeout:
                if i == self.max_attempts - 1:
                    raise
                log.warning(
                    f"ReadTimeout on neon request {args} {kwargs}; retry #{i+1}"
                )
                time.sleep(int(random.random() * self.max_retry_delay_sec))
                continue

            # It's real weird that Neon returns 222 which is not an official RFC 9110 code
            # See https://httpwg.org/specs/rfc9110.html#rfc.index.2
            if r.status_code in (200, 222):
                try:
                    return r.json()
                except requests.exceptions.JSONDecodeError:
                    return r.content

            log.warning(
                f"status code {r.status_code} on neon request {args} {kwargs};"
                f"\ncontent: {_fmt_content(r.content)}"
                f"\nretry #{i+1}"
            )
            time.sleep(int(random.random() * self.max_retry_delay_sec))

        raise RuntimeError(
            f"neon_request(args={args}, kwargs={kwargs}) "
            + f"returned {r.status_code}: {_fmt_content(r.content)}"
        )

    def neon_session(self):
        """Create a new session using the requests lib"""
        return requests.Session()

    def _construct_db_request_url_and_headers(  # pylint: disable=too-many-arguments
        self,
        base: str,
        tbl: str,
        rec: str | None,
        params: dict[str, Any] | None,
        fmt: str | None = None,
    ):
        fmt = fmt or self.db_format(base, tbl)
        if fmt == "airtable":
            cfg = get_config("airtable")
            path = f"{cfg['data'][base]['base_id']}/{cfg['data'][base][tbl]}"
            path += f"/{rec}" if rec else ""
            path += ("?" + urlencode(params, doseq=True)) if params else ""
            headers = {
                "Authorization": f"Bearer {cfg['data'][base]['token']}",
                "Content-Type": "application/json",
            }
            return urljoin(cfg["requests"]["url"], path), headers
        if fmt == "nocodb":
            cfg = get_config("nocodb")
            path = f"/api/v3/data/{cfg['data'][base]['base_id']}/{cfg['data'][base][tbl]}/records"
            path += f"/{rec}" if rec else ""
            path += ("?" + urlencode(params, doseq=True)) if params else ""
            headers = {
                "xc-token": cfg["requests"]["token"],
                "Content-Type": "application/json",
            }
            return urljoin(cfg["requests"]["url"], path), headers
        raise RuntimeError(f"unhandled DB format: {fmt}")

    def db_format(
        self, base: str | None = None, tbl: str | None = None
    ) -> Literal["nocodb"] | Literal["airtable"]:
        """Return the format to use for DB calls.

        Connector routes table names listed in ``connector/nocodb_tables`` to
        NocoDB. Other tables follow ``general/db_mode``, defaulting to Airtable
        when that value is unset.
        """
        if tbl is not None and (
            tbl in self.nocodb_tables
            or (base is not None and f"{base}/{tbl}" in self.nocodb_tables)
        ):
            return "nocodb"
        return get_config("general/db_mode") or "airtable"

    def db_request(  # pylint: disable=too-many-arguments
        self,
        mode,
        base,
        tbl,
        rec=None,
        params=None,
        data=None,
        retry_timeouts=False,
        fmt=None,
    ):
        """Make a DB request using the requests module.

        Read timeouts are retried for GET requests because reads are
        idempotent. Writes are only retried on timeout when explicitly
        requested by a caller that has decided duplicate records are
        preferable to dropping the write (e.g. sign-in logging).
        """
        url, headers = self._construct_db_request_url_and_headers(
            base, tbl, rec, params, fmt
        )
        if data is not None:
            data = json.dumps(data)
        for i in range(self.max_attempts):
            try:
                rep = requests.request(
                    mode, url, headers=headers, timeout=self.timeout, data=data
                )
                try:
                    content = json.loads(rep.content) if rep.content else None
                except json.JSONDecodeError:
                    # NocoDB/Airtable occasionally returns HTML or an empty body
                    # through an intermediary. Surface that as a retryable DB
                    # fetch failure instead of leaking a JSONDecodeError.
                    if mode != "GET" or i == self.max_attempts - 1:
                        log.error(
                            f"Invalid JSON on DB request {mode} {base} {tbl} "
                            f"{rec} {params}; status {rep.status_code}; "
                            f"content: {_fmt_content(rep.content)}"
                        )
                        return rep.status_code, rep.content
                    log.warning(
                        f"Invalid JSON on DB request {mode} {base} {tbl} "
                        f"{rec} {params}; status {rep.status_code}; retry #{i+1}"
                    )
                    time.sleep(int(random.random() * self.max_retry_delay_sec))
                    continue
                if mode == "GET" and rep.status_code in (429, 500, 502, 503, 504):
                    if i == self.max_attempts - 1:
                        return rep.status_code, content
                    log.warning(
                        f"status code {rep.status_code} on DB request {mode} "
                        f"{base} {tbl} {rec} {params}; retry #{i+1}"
                    )
                    time.sleep(int(random.random() * self.max_retry_delay_sec))
                    continue
                return rep.status_code, content
            except requests.exceptions.ReadTimeout as rt:
                if (mode != "GET" and not retry_timeouts) or i == self.max_attempts - 1:
                    raise rt
                log.warning(
                    f"ReadTimeout on DB request {mode} {base} {tbl} "
                    f"{rec} {params}, retry #{i+1}"
                )
                time.sleep(int(random.random() * self.max_retry_delay_sec))
        return None, None

    def airtable_meta_request(self, base):
        """Fetch schema metadata (tables and fields) for an Airtable base."""
        cfg = get_config("airtable")
        path = f"meta/bases/{cfg['data'][base]['base_id']}/tables"
        url = urljoin(cfg["requests"]["url"], path)
        headers = {
            "Authorization": f"Bearer {cfg['data'][base]['token']}",
            "Content-Type": "application/json",
        }
        for i in range(self.max_attempts):
            try:
                rep = requests.request(
                    "GET", url, headers=headers, timeout=self.timeout
                )
                return rep.status_code, json.loads(rep.content) if rep.content else None
            except requests.exceptions.ReadTimeout as rt:
                if i == self.max_attempts - 1:
                    raise rt
                log.warning(
                    f"ReadTimeout on Airtable metadata request for base {base}, "
                    f"retry #{i+1}"
                )
                time.sleep(int(random.random() * self.max_retry_delay_sec))
        return None, None

    def _nocodb_get(self, path: str, params: dict | None = None):
        """Make an authenticated GET request against the NocoDB API.

        Args:
            path: API path, e.g. '/api/v3/meta/workspaces'
            params: optional query parameters
        Returns:
            Tuple of (status code, parsed JSON content)
        """
        cfg = get_config("nocodb")
        url = urljoin(cfg["requests"]["url"], path)
        headers = {
            "xc-token": cfg["requests"]["token"],
            "Content-Type": "application/json",
        }
        for i in range(self.max_attempts):
            try:
                rep = requests.request(
                    "GET", url, headers=headers, params=params, timeout=self.timeout
                )
                return rep.status_code, json.loads(rep.content) if rep.content else None
            except requests.exceptions.ReadTimeout as rt:
                if i == self.max_attempts - 1:
                    raise rt
                log.warning(f"ReadTimeout on NocoDB request {path}, retry #{i+1}")
                time.sleep(int(random.random() * self.max_retry_delay_sec))
        return None, None

    def nocodb_workspaces_request(self):
        """List every NocoDB workspace the configured API token can see"""
        return self._nocodb_get("/api/v3/meta/workspaces")

    def nocodb_bases_request(self, workspace_id: str):
        """List every NocoDB base in a workspace"""
        return self._nocodb_get(f"/api/v3/meta/workspaces/{workspace_id}/bases")

    def nocodb_meta_request(self, base_id: str):
        """Fetch schema metadata (tables and fields) for a NocoDB base ID"""
        return self._nocodb_get(f"/api/v3/meta/bases/{base_id}/tables")

    def nocodb_records_request(self, base_id: str, table_id: str, params=None):
        """Fetch a page of records from a NocoDB table, by base and table ID"""
        return self._nocodb_get(f"/api/v3/data/{base_id}/{table_id}/records", params)

    def google_form_submit(self, url, params):
        """Submit a google form with data"""
        return requests.get(url, params, timeout=self.timeout)

    def sheets_request(self, sheet_id: str, range_name: str) -> list[list[str]]:
        """Read a range of values from a Google Sheet.

        The service account in `google/token_path` must have read access to the
        spreadsheet (`protohaven-cli@protohaven-api.iam.gserviceaccount.com`,
        managed by the `workshop` account).
        """
        creds = service_account.Credentials.from_service_account_file(
            get_config("google/token_path")
        ).with_scopes(get_config("google/scopes"))
        service = build("sheets", "v4", credentials=creds)
        result = (
            service.spreadsheets()  # pylint: disable=no-member
            .values()
            .get(spreadsheetId=sheet_id, range=range_name)
            .execute()
        )
        return result.get("values", [])

    def discord_webhook(self, webhook, content):
        """Send content to a Discord webhook"""
        return requests.post(webhook, json={"content": content}, timeout=self.timeout)

    def email(self, subject: str, body: str, recipients: list, html: bool):
        """Send an email via GMail SMTP.
        Service account is granted domain-wide delegation with this scope, so it's
        able to send emails as anyone with an @protohaven.org suffix.

        Delegation setting:
        https://admin.google.com/ac/owl/domainwidedelegation

        Service account:
        https://console.cloud.google.com/iam-admin/serviceaccounts/details/116847738113181289731
        (workshop@ user is service account admin)

        Docs:
        https://developers.google.com/identity/protocols/oauth2/service-account#delegatingauthority
        """
        try:
            from_addr = get_config("comms/email/username")
            creds = (
                service_account.Credentials.from_service_account_file(
                    get_config("google/token_path")
                )
                # IMPORTANT: impersonating workspace users requires configuring domain-wide
                # delegation for the service account user, which restricts the scopes allowed.
                # We have configured *only* sending gmail messages, and not the other scopes
                # specified in config.yaml.
                #
                # Therefore, we must specifically use domain_wide_delegated_scopes
                # See https://admin.google.com/ac/owl/domainwidedelegation
                # https://developers.google.com/identity/protocols/oauth2/service-account#python
                .with_scopes(
                    get_config("google/domain_wide_delegated_scopes")
                ).with_subject(from_addr)
            )
            service = build("gmail", "v1", credentials=creds)
            msg = MIMEText(body, "html" if html else "plain")
            msg["Subject"] = subject
            msg["From"] = from_addr
            msg["To"] = ", ".join(recipients)
            result = (
                service.users()  # pylint: disable=no-member
                .messages()
                .send(
                    userId=from_addr,
                    body={"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode()},
                )
                .execute()
            )
            return result
        except HttpError as e:
            log.error(f"Failed to send email to {recipients}: {e}")
            return None

    def discord_bot_fn(self, fn, *args, **kwargs):
        """Executes a function synchronously on the discord bot"""
        return discord_bot.invoke_sync(fn, *args, **kwargs)

    def discord_bot_genfn(self, fn, *args, **kwargs):
        """Properly interact with a generator function in the discord bot"""
        return discord_bot.invoke_sync_generator(fn, *args, **kwargs)

    def discord_bot_fn_nonblocking(self, fn, *args, **kwargs):
        """Executes a function synchronously on the discord bot"""
        return getattr(discord_bot.get_client(), fn)(*args, **kwargs)

    def booked_request(self, mode, api_suffix, *args, **kwargs):
        """Make a request to the Booked reservation system"""
        url = urljoin(get_config("booked/base_url"), api_suffix.lstrip("/"))
        headers = {
            "X-Booked-ApiId": get_config("booked/id"),
            "X-Booked-ApiKey": get_config("booked/key"),
        }
        r = requests.request(
            mode, url, *args, headers=headers, timeout=self.timeout, **kwargs
        )
        if r.status_code != 200:
            raise RuntimeError(
                f"booked_request(mode={mode}, url={url}, args={args}, "
                + f"kwargs={kwargs}) returned {r.status_code}: {_fmt_content(r.content)}"
            )
        try:
            return r.json()
        except requests.exceptions.JSONDecodeError:
            return r.content

    def eventbrite_request(self, mode, api_suffix, *args, **kwargs):
        """Make a request to Eventbrite"""
        url = urljoin(get_config("eventbrite/base_url"), api_suffix.lstrip("/"))
        headers = {
            "Authorization": f"Bearer {get_config('eventbrite/token')}",
        }
        r = requests.request(
            mode, url, *args, headers=headers, timeout=self.timeout, **kwargs
        )
        if r.status_code != 200:
            raise RuntimeError(
                f"eventbrite_request(mode={mode}, url={url}, args={args}, "
                + f"kwargs={kwargs}) returned {r.status_code}: {_fmt_content(r.content)}"
            )
        try:
            return r.json()
        except requests.exceptions.JSONDecodeError:
            return r.content

    def headscale_request(self, mode, api_suffix, *args, **kwargs):
        """Make a request to the adjacent Headscale control plane."""
        url = urljoin(get_config("headscale/base_url"), api_suffix.lstrip("/"))
        headers = {"Authorization": f"Bearer {get_config('headscale/api_key')}"}
        headers.update(kwargs.pop("headers", {}))
        r = requests.request(
            mode,
            url,
            *args,
            headers=headers,
            timeout=self.timeout,
            **kwargs,
        )
        if r.status_code not in (200, 204):
            raise RuntimeError(
                f"headscale_request(mode={mode}, url={url}, args={args}, "
                f"kwargs={kwargs}) returned {r.status_code}: "
                f"{_fmt_content(r.content)}"
            )
        try:
            return r.json()
        except requests.exceptions.JSONDecodeError:
            return r.content

    def _bookstack_auth_headers(self):
        """Return auth headers for BookStack theme and REST API endpoints."""
        api_key = get_config("bookstack/api_key")
        if not api_key or ":" not in str(api_key):
            raise RuntimeError(
                "PH_BOOKSTACK_API_KEY must be a BookStack REST API token pair "
                "(token_id:token_secret)"
            )
        return {"Authorization": f"Token {api_key}"}

    def bookstack_download(self, api_suffix: str, dest: str) -> int:
        """Download a file from the Bookstack wiki"""
        url = urljoin(get_config("bookstack/base_url"), api_suffix.lstrip("/"))
        response = requests.get(
            url,
            headers=self._bookstack_auth_headers(),
            timeout=self.backup_timeout,
            stream=True,
        )
        response.raise_for_status()

        with open(dest, "wb") as file:
            for chunk in response.raw.stream(1024, decode_content=False):
                if chunk:
                    file.write(chunk)

            if file.tell() == 0:
                raise ValueError("Downloaded file is empty")
            return file.tell()

    def bookstack_request(self, mode, api_suffix, *args, **kwargs):
        """Make a request to BookStack theme or REST API endpoints.

        Both endpoint styles use the same ``PH_BOOKSTACK_API_KEY`` token pair
        via the ``Authorization`` header.
        """
        url = urljoin(get_config("bookstack/base_url"), api_suffix.lstrip("/"))
        r = requests.request(
            mode,
            url,
            *args,
            headers=self._bookstack_auth_headers(),
            timeout=self.timeout,
            **kwargs,
        )
        if r.status_code not in (200, 204):
            raise RuntimeError(
                f"bookstack_request(mode={mode}, url={url}, args={args}, "
                + f"kwargs={kwargs}) returned {r.status_code}: {_fmt_content(r.content)}"
            )
        try:
            return r.json()
        except requests.exceptions.JSONDecodeError:
            return r.content

    def square_client(self):
        """Create and return Square API client"""
        client = SquareClient(
            access_token=get_config("square/token"),
            environment="production",
        )
        return client

    def asana_client(self):
        """Create and return an Asana API client"""
        acfg = asana.Configuration()
        acfg.access_token = get_config("asana/token")
        client = asana.ApiClient(acfg)
        client.default_headers["asana-enable"] = "new_goal_memberships"
        return client

    def asana_tasks(self):
        """Create and return asana TasksApi"""
        return asana.TasksApi(self.asana_client())

    def asana_projects(self):
        """Create and return asana ProjectsApi"""
        return asana.ProjectsApi(self.asana_client())

    def asana_sections(self):
        """Create and return asana SectionsApi"""
        return asana.SectionsApi(self.asana_client())

    def asana_webhooks(self):
        """Create and return asana WebhooksApi"""
        return asana.WebhooksApi(self.asana_client())

    @lru_cache(maxsize=1)
    def wyze_client(self):
        """Create and return the Wyze client"""
        # Need to do get_config('wyze/expiration') warning. Automate renewal?
        cli = Client()
        cli.login(
            email=get_config("wyze/email"),
            password=get_config("wyze/password"),
            key_id=get_config("wyze/key_id"),
            api_key=get_config("wyze/api_key"),
        )
        return cli

    def gcal_request(
        self, calendar_id: str, time_min: datetime.datetime, time_max: datetime.datetime
    ):
        """Sends a calendar read request to Google Calendar"""
        creds = service_account.Credentials.from_service_account_file(
            get_config("google/token_path")
        ).with_scopes(get_config("google/scopes"))
        service = build("calendar", "v3", credentials=creds)
        return (
            service.events()  # pylint: disable=no-member
            .list(
                calendarId=calendar_id,
                timeMin=time_min.isoformat() + "Z",  # 'Z' indicates UTC time
                timeMax=time_max.isoformat() + "Z",
                maxResults=10000,
                singleEvents=True,
                orderBy="startTime",
            )
            .execute()
        )

    def cache_server_request(self, endpoint: str, params: dict) -> dict:
        """Make a request to the cache server.

        Args:
            endpoint: The cache server endpoint path (e.g. "/find_best_match")
            params: Query parameters to send with the request

        Returns:
            Parsed JSON response from the cache server
        """
        base_url: str = get_config("cache_server/base_url", "http://localhost:5001")
        url: str = urljoin(base_url, endpoint.lstrip("/"))
        r = requests.request("GET", url, params=params, timeout=self.timeout)
        if r.status_code != 200:
            raise RuntimeError(
                f"cache_server_request(endpoint={endpoint}, params={params}) "
                f"returned {r.status_code}: {r.content.decode('utf8')}"
            )
        return r.json()


C = None


def init(cls):
    """Initialize the connector"""
    global C  # pylint: disable=global-statement
    C = cls()


def get():
    """Get the initialized connector, or None if not initialized"""
    return C
