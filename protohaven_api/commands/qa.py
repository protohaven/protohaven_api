"""CLI commands for post-deploy QA."""

# pylint: disable=invalid-name

import argparse
import base64
import logging
import os
import sys
from typing import Any

from protohaven_api.commands.decorator import arg, command
from protohaven_api.config import get_config
from protohaven_api.integrations.cronicle import CronicleClient
from protohaven_api.integrations.data.connector import Connector
from protohaven_api.integrations.data.connector import init as init_connector
from protohaven_api.qa import registry, verify, webhooks
from protohaven_api.qa.base import CleanupError, QAContext
from protohaven_api.qa.comms import (
    request_acknowledgment,
    send_advance_notice,
    send_stale_image_notice,
    send_summary_notice,
)

log = logging.getLogger("cli.qa")

QA_CRONICLE_EVENT_ID = "emv5kcx2o4z"


def _default_api_key() -> str:
    codes = get_config("general/external_access_codes") or {}
    for code, roles in codes.items():
        if "Automation" in roles:
            return base64.b64encode(code.encode()).decode("utf8")
    raise RuntimeError("No Automation external access code found in config")


def _fail(msg: str) -> None:
    log.error(msg)
    sys.exit(1)


def _default_image() -> str | None:
    """Return the Docker image this Cronicle job is running as.

    Cronicle exposes the image selected for the current job as the ``IMAGE``
    environment variable.
    """
    return (os.getenv("IMAGE") or "").strip() or None


def _event_docker_image(row: dict[str, Any]) -> str | None:
    """Return the configured Docker image for a Cronicle event, if any."""
    params = row.get("params") or {}
    if not isinstance(params, dict):
        return None
    for key, value in params.items():
        if str(key).upper() == "IMAGE":
            return str(value or "").strip() or None
    return None


def _is_docker_event(row: dict[str, Any]) -> bool:
    """Return True if a Cronicle event runs via the Docker plugin."""
    if "docker" in str(row.get("plugin") or "").lower():
        return True
    if "docker" in str(row.get("plugin_title") or "").lower():
        return True
    return _event_docker_image(row) is not None


def _stale_docker_image_events(ctx: QAContext, image: str) -> list[dict[str, Any]]:
    """Return Docker events that are configured with a different image."""
    stale: list[dict[str, Any]] = []
    for row in ctx.schedule().values():
        if row.get("id") == QA_CRONICLE_EVENT_ID:
            continue
        if not _is_docker_event(row):
            continue
        if _event_docker_image(row) != image:
            stale.append(row)
    return stale


def _cronicle_log_links(client: CronicleClient, last_result: Any) -> str:
    """Return a console-friendly Cronicle log link suffix for a failed job."""
    if last_result is None or not getattr(last_result, "job_ids", None):
        return ""
    links = " | ".join(
        f"{client.base_url}/#JobDetails?id={job_id}" for job_id in last_result.job_ids
    )
    return f" See {links}"


class Commands:
    """Commands for running post-deploy QA suites."""

    # pylint: disable=too-many-branches,too-many-statements
    @command(
        arg(
            "--base_url",
            help="Base URL for Cronicle commands",
            type=str,
            default=None,
        ),
        arg(
            "--api_key",
            help="API key for Cronicle commands",
            type=str,
            required=True,
        ),
        arg(
            "--image",
            help="Docker image to run on Cronicle prod server (default: $IMAGE)",
            type=str,
            default=None,
        ),
        arg(
            "--job",
            dest="jobs",
            action="append",
            default=[],
            help="Job name to run; may be repeated (default: all non-destructive)",
        ),
        arg(
            "--command",
            dest="commands",
            action="append",
            default=[],
            help="Compatibility alias for --job; run only the named QA job(s)",
        ),
        arg(
            "--after",
            help="Compatibility flag; skip all jobs up to and including this named job",
            type=str,
            default=None,
        ),
        arg(
            "--include-destructive",
            help="Include destructive jobs",
            action=argparse.BooleanOptionalAction,
            default=False,
        ),
        arg(
            "--drive_folder_id",
            help="Dedicated Google Drive folder ID for backup job QA",
            type=str,
            default=None,
        ),
        arg(
            "--no-advance-notice",
            dest="no_advance_notice",
            action="store_true",
            help="Skip sending the QA advance notice to internal channels",
        ),
        arg(
            "--skip-verify",
            action="store_true",
            help="Skip final Neon account leak verification",
        ),
    )
    def cronicle_qa(self, args, _):
        """Run selected Cronicle QA jobs and report failures."""
        init_connector(Connector)

        specs = registry.ALL_JOBS
        if args.jobs or args.commands:
            selected = []
            for name in args.jobs + args.commands:
                spec = registry.get_job(name)
                if spec is None:
                    _fail(f"Unknown job: {name}")
                selected.append(spec)
            specs = selected
        else:
            specs = [s for s in specs if not s.destructive or args.include_destructive]

        if args.after:
            after_spec = registry.get_job(args.after)
            if after_spec is None:
                _fail(f"Unknown job: {args.after}")
            after_idx = specs.index(after_spec)
            specs = specs[after_idx + 1 :]
            if not specs:
                log.info("No jobs remain after %s", args.after)
                return

        if not specs:
            log.info("No jobs selected")
            return

        image = args.image or _default_image()
        if not image:
            _fail("--image is required when IMAGE is not set in the environment")

        client = CronicleClient(
            args.base_url
            or get_config("cronicle/base_url")
            or "https://cron.protohaven.org/",
            args.api_key,
        )
        ctx = QAContext(
            client=client,
            image=image,
            drive_folder_id=args.drive_folder_id,
        )

        stale_image_events = _stale_docker_image_events(ctx, image)
        send_stale_image_notice(image, stale_image_events)

        if not args.no_advance_notice:
            send_advance_notice(
                ctx,
                [s.name for s in specs],
                duration_minutes=max(10, 2 * len(specs)),
                failure_channels=(
                    "#tech-automation",
                    "#class-automation",
                    "#tool-automation",
                    "#membership-automation",
                ),
            )
            request_acknowledgment(
                [s.name for s in specs],
                interactive=sys.stdin.isatty() and not args.commands,
            )

        failures = []
        successes = []
        try:
            for spec in specs:
                log.info("Running QA job: %s", spec.name)
                ctx.last_result = None
                try:
                    spec.fn(ctx)
                    log.info("PASS: %s", spec.name)
                    successes.append(spec.name)
                except Exception as e:  # pylint: disable=broad-exception-caught
                    links = _cronicle_log_links(client, ctx.last_result)
                    log.error("FAIL: %s: %s%s", spec.name, e, links)
                    failures.append(f"{spec.name}: {e}{links}")
                finally:
                    try:
                        ctx.cleanup.cleanup()
                    except CleanupError as e:
                        failures.append(f"{spec.name} cleanup: {e}")

            if not args.skip_verify:
                try:
                    verify.verify_no_qa_neon_accounts()
                except Exception as e:  # pylint: disable=broad-exception-caught
                    log.error("Final Neon verification failed: %s", e)
                    failures.append(f"verify_neon: {e}")
        finally:
            try:
                ctx.cleanup.cleanup()
            except CleanupError as e:
                failures.append(f"final cleanup: {e}")

        if not args.no_advance_notice:
            try:
                send_summary_notice(ctx, successes, failures)
            except Exception:  # pylint: disable=broad-exception-caught
                log.exception("Failed to send QA summary after run")

        if failures:
            log.error("QA failures:\n%s", "\n".join(failures))
            sys.exit(1)
        log.info("All QA jobs passed")

    # pylint: disable=too-many-branches
    @command(
        arg(
            "--base_url",
            help=(
                "Base URL of a running API server. Omit to run in-process "
                "so QA comms overrides apply."
            ),
            type=str,
            default=None,
        ),
        arg(
            "--api_key",
            help="base64-encoded Automation API key (defaults to config.yaml)",
            type=str,
            default=None,
        ),
        arg(
            "--verify_ssl",
            help="if True, prevent remote web request if SSL cert is invalid",
            action=argparse.BooleanOptionalAction,
            default=True,
        ),
        arg(
            "test",
            help=(
                "specific tests to run - one of (new_member, new_amp_member, "
                "clearance, all)"
            ),
            nargs="?",
            default="all",
        ),
    )
    def webhook_qa(self, args, _):
        """Run webhook QA tests using the QA environment."""
        init_connector(Connector)
        ctx = webhooks.WebhookQAContext(
            api_key=args.api_key or _default_api_key(),
            base_url=args.base_url,
            verify_ssl=args.verify_ssl,
        )

        failures = []
        try:
            if args.base_url:
                log.warning(
                    "Remote webhook QA against %s cannot redirect comms on the server; "
                    "prefer running in-process (omit --base_url).",
                    args.base_url,
                )

            if args.test in ("new_member", "all"):
                log.info("Running webhook QA: new_member")
                try:
                    webhooks.test_new_member_webhook(ctx)
                    log.info("PASS: new_member")
                except Exception as e:  # pylint: disable=broad-exception-caught
                    log.exception("FAIL: new_member")
                    failures.append(f"new_member: {e}")

            if args.test in ("new_amp_member", "all"):
                log.info("Running webhook QA: new_amp_member")
                try:
                    webhooks.test_new_member_webhook(ctx, is_amp=True)
                    log.info("PASS: new_amp_member")
                except Exception as e:  # pylint: disable=broad-exception-caught
                    log.exception("FAIL: new_amp_member")
                    failures.append(f"new_amp_member: {e}")

            if args.test in ("clearance", "all"):
                log.info("Running webhook QA: clearance")
                try:
                    webhooks.test_clearance_webhook(ctx)
                    log.info("PASS: clearance")
                except Exception as e:  # pylint: disable=broad-exception-caught
                    log.exception("FAIL: clearance")
                    failures.append(f"clearance: {e}")
        finally:
            ctx.restore_comms_overrides()
            try:
                ctx.cleanup.cleanup()
            except CleanupError as e:
                failures.append(f"webhook cleanup: {e}")

        if failures:
            log.error("QA failures:\n%s", "\n".join(failures))
            sys.exit(1)
        log.info("All webhook QA tests passed")
