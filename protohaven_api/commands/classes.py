"""Commands related to classes in Eventbrite and Airtable"""

import argparse
import datetime
import logging
import traceback
from collections import defaultdict
from functools import lru_cache
from typing import Any, Iterable

import markdown

from protohaven_api.automation.classes import builder
from protohaven_api.commands.decorator import arg, command, print_yaml
from protohaven_api.config import (  # pylint: disable=import-error
    safe_parse_datetime,
    tznow,
)
from protohaven_api.integrations import (  # pylint: disable=import-error
    airtable,
    booked,
    comms,
    eventbrite,
    neon_base,
)
from protohaven_api.integrations.comms import Msg
from protohaven_api.integrations.models import EventID
from protohaven_api.integrations.schedule_fields import schedule_event_id_field

log = logging.getLogger("cli.classes")


def resolve_schedule(min_future_days, overrides) -> Iterable[airtable.ScheduledClass]:
    """Resolves class schedule, excluding ones not relevant"""
    now = tznow()
    for event in airtable.get_class_automation_schedule():
        if overrides:
            if str(event.schedule_id) in overrides:
                log.warning(
                    f"Adding override class with schedule ID {event.schedule_id}"
                )
            else:
                continue  # Skip if not in override list
        else:
            if event.start_time < now:
                log.debug(
                    f"Skipping event {event.schedule_id} from the past {event.name}"
                )
                continue

            if (event.event_id or "") != "":
                log.info(
                    f"Skipping scheduled event {event.schedule_id} {event.event_id}: "
                    f"{event.name}"
                )
                continue

            if not event.confirmed:
                log.info(
                    f"Skipping unconfirmed: {event.start_time} {event.name} "
                    f"with {event.instructor_name}"
                )
                continue

            if event.start_time < now + datetime.timedelta(days=min_future_days):
                log.info(
                    f"Skipping too-soon: {event.start_time} {event.name} "
                    f"with {event.instructor_name}"
                )
                continue
        yield event


class Commands:
    """Commands for managing classes in Airtable and Eventbrite"""

    @command(
        arg(
            "--start",
            help="start date for calendar reminder window",
            type=str,
        ),
        arg(
            "--end",
            help="end date for calendar reminder window",
            type=str,
        ),
        arg(
            "--filter",
            help="CSV of instructor names/emails to restrict to; all others will be skipped",
            type=str,
            default=None,
        ),
        arg(
            "--require_active",
            help="Only send reminders to active instructors (checkbox in Airtable)",
            action=argparse.BooleanOptionalAction,
            default=True,
        ),
        arg(
            "--require_teachable",
            help="Only send reminders to instructors with teachable classes",
            action=argparse.BooleanOptionalAction,
            default=True,
        ),
    )
    def gen_instructor_schedule_reminder(self, args, _):
        """Reads the list of instructors from Airtable and generates
        reminder comms to all instructors, plus the #instructors discord,
        to propose additional class scheduling times"""

        start = (
            safe_parse_datetime(args.start)
            if args.start
            else tznow() + datetime.timedelta(days=30)
        )
        end = (
            safe_parse_datetime(args.end)
            if args.end
            else start + datetime.timedelta(days=30)
        )
        results = []
        summary: dict[str, Any] = {
            "name": "Scheduling reminder",
            "action": ["SEND"],
            "targets": set(),
        }
        filt = [f.strip() for f in args.filter.split(",")] if args.filter else None
        for nid, email in builder.get_unscheduled_instructors(
            start,
            end,
            require_active=args.require_active,
            require_teachable=args.require_teachable,
        ):
            if filt and nid not in filt and email not in filt:
                continue
            m = neon_base.fetch_account(nid)
            results.append(
                Msg.tmpl(
                    "instructor_schedule_classes",
                    firstname=m.fname,
                    start=start,
                    end=end,
                    target=email,
                )
            )
            summary["targets"].add(email)

        if len(results) > 0:
            results.append(
                Msg.tmpl(
                    "class_automation_summary",
                    events={"": summary},
                    target="#class-automation",
                )
            )
        print_yaml(results)
        log.info(f"Generated {len(results)} notification(s)")

    @command(
        arg(
            "--confirm",
            help="class IDs to auto-confirm when generating emails",
            type=EventID,
            nargs="+",
        ),
        arg(
            "--cancel",
            help="class IDs to auto-cancel when generating emails",
            type=EventID,
            nargs="+",
        ),
        arg(
            "--for-techs",
            help="class IDs to auto-backfill to techs when generating emails",
            type=EventID,
            nargs="+",
        ),
        arg(
            "--post-run-survey",
            help="class IDs to auto-generate post-run surveys when generating emails",
            type=EventID,
            nargs="+",
        ),
        arg(
            "--ignore",
            help="class IDs to ignore when generating emails",
            type=EventID,
            nargs="+",
        ),
        arg(
            "--filter",
            help="class IDs to restrict processing to when generating emails",
            type=EventID,
            nargs="+",
        ),
        arg(
            "--published_only",
            help="Only consider published classes when building emails",
            action=argparse.BooleanOptionalAction,
            default=True,
        ),
        arg(
            "--cache",
            help="Deprecated; no longer used but included to prevent breakage",
            action=argparse.BooleanOptionalAction,
            default=True,
        ),
    )
    def gen_class_emails(self, args, _):
        """Reads schedule of classes from Eventbrite and Airtable and outputs
        a list of emails to send to instructors, techs, and students.
        This does not actually send the emails; for that, see send_comms."""
        b = builder.ClassEmailBuilder(logging.getLogger("cli.email_builder"))
        b.ignore_ovr = args.ignore or []
        b.confirm_ovr = args.confirm or []
        b.cancel_ovr = args.cancel or []
        b.for_techs_ovr = args.for_techs or []
        b.post_run_survey_ovr = args.post_run_survey or []
        b.filter_ovr = args.filter or []
        b.published = args.published_only
        log.info(
            f"Configured email builder: ignore_ovr {b.ignore_ovr}"
            f"confirm_ovr {b.confirm_ovr} cancel_ovr {b.cancel_ovr}"
            f" for_techs_ovr {b.for_techs_ovr}"
            f" post_run_survey_ovr {b.post_run_survey_ovr}"
            f" filter_ovr {b.filter_ovr}"
            f" published_only {b.published}"
        )
        result = b.build()
        print_yaml(result)
        log.info(f"Generated {len(result)} notification(s)")

    @lru_cache(maxsize=1)
    def _fetch_boilerplate(self):
        boilerplate = airtable.get_all_records("class_automation", "boilerplate")
        return [
            [b["fields"]["Notes"] for b in boilerplate if b["fields"]["Name"] == bname][
                0
            ]
            for bname in (
                "Rules & Expectations",
                "Cancellation Policy",
                "Age Requirement",
            )
        ]

    def _format_class_sessions(self, cls):
        """Format the dates and times for an airtable class"""
        lines = []
        for d0, d1 in cls.sessions:
            lines.append(f"{d0.strftime('%A %b %-d, %-I%p')} - {d1.strftime('%-I%p')}")
        result = "**Class Dates**\n\n"
        result += "\n".join([f"* {l}" for l in lines])
        return result

    def _format_class_description(
        self, cls: airtable.ScheduledClass, include_summary=True
    ):
        """Construct description of class from airtable columns; strip 'from Class' suffix"""
        (
            rules_and_expectations,
            cancellation_policy,
            age_section_fmt,
        ) = self._fetch_boilerplate()
        result = ""
        if cls.image_link:
            result += f'<p><img height="200" src="{cls.image_link}"/></p>\n'
        if include_summary:
            result += "<p>" + cls.description["Summary (max 140 chars)"] + "</p>\n"
        result += markdown.markdown(cls.description["Short Description"]) + "\n"
        sections = []
        for col in (
            "What you Will Create",
            "What to Bring/Wear",
            "Clearances Earned",
        ):
            body = cls.description[col]
            if body is not None and body.strip() != "":
                sections.append((col, body))

        if cls.description.get("Age Requirement") is not None:
            sections.append(
                (
                    "Age Requirement",
                    age_section_fmt.format(
                        age=cls.description["Age Requirement"],
                    ),
                )
            )

        result += "\n\n".join(
            [markdown.markdown(f"**{hdr}**\n\n{body}") for hdr, body in sections]
        )
        result += markdown.markdown(self._format_class_sessions(cls))
        result += markdown.markdown(rules_and_expectations)
        result += markdown.markdown(cancellation_policy)
        return result

    @classmethod
    def reserve_equipment_for_event(cls, event, apply):
        """Reserves equipment for a class"""
        # Convert areas to booked IDs using tool table
        areas = set(event.areas)
        log.info(f"Resolving equipment from event areas: {areas}")
        resources = []
        for row in airtable.get_all_records("tools_and_equipment", "tools"):
            for a in row["fields"].get("Name (from Shop Area)", []):
                if a in areas and row["fields"].get("BookedResourceId"):
                    resources.append(
                        (
                            row["fields"]["Tool Name"],
                            row["fields"]["BookedResourceId"],
                        )
                    )
                    break

        log.info(f"Class {event.name} has {len(resources)} resources:")
        for name, resource_id in resources:
            for start, end in event.sessions:
                log.info(
                    f"  Reserving {name} (Booked ID {resource_id}) from "
                    f"{start} to {end} (apply={apply})"
                )
                if apply:
                    log.info(
                        str(
                            booked.reserve_resource(
                                resource_id, start, end, title=event.name
                            )
                        )
                    )

    def schedule_event(  # pylint: disable=too-many-arguments, too-many-branches
        self,
        event: airtable.ScheduledClass,
        publish: bool,
        registration: bool,
        reserve: bool,
        apply: bool,
    ) -> airtable.ScheduledClass:
        """Publish a single proposed class to Eventbrite.

        This is the per-event portion of ``post_classes``. It creates the
        Eventbrite event, structured content, pricing, registration state,
        writes the Eventbrite ID back to Airtable, and optionally reserves
        equipment. On failure the partially-created event is reverted.
        """
        result_id = None
        try:
            if apply:
                image_id = None
                if event.image_link:
                    log.info(f"- Pushing image URL to Eventbrite: {event.image_link}")
                    image_id = eventbrite.upload_logo_image(event.image_link)
                    log.info(f"- Logo image ID: {image_id}")

                result_id = eventbrite.create_event(
                    event.name,
                    event.sessions,
                    summary=event.description["Summary (max 140 chars)"],
                    max_attendees=event.capacity,
                    published=publish,
                    logo_id=image_id,
                )
            else:
                result_id = "DRYRUN"
            log.info(f"- Event #{result_id} created")
            assert result_id
            event.event_id = result_id

            if apply:
                desc = self._format_class_description(event, include_summary=False)
                content_version = eventbrite.set_structured_content(
                    event.event_id, desc
                )
                log.info(
                    f"  Structured content added for {event.event_id}: {content_version}"
                )

                log.info("- Assigning pricing")
                log.info(
                    str(
                        eventbrite.assign_pricing(
                            event.event_id,
                            event.price,
                            event.capacity,
                            clear_existing=True,
                        )
                    )
                )
                log.info("  Pricing assigned; publishing event")
                pub_rep = eventbrite.set_event_scheduled_state(
                    event.event_id, scheduled=registration
                )
                log.info(f"  {pub_rep}")
                log.info(f"  Eventbrite event published: {event.event_id}")
            else:
                log.info("  Skip (--no-apply)")

            if apply:
                airtable.update_record(
                    {schedule_event_id_field(): event.event_id},
                    "class_automation",
                    "schedule",
                    event.schedule_id,
                )
                log.info(
                    "- Event ID written to %s field in Airtable",
                    schedule_event_id_field(),
                )
            else:
                log.info(f"  Skipped Airtable update ({event.schedule_id})")

            if reserve:
                log.info("Reserving equipment for scheduled classes")
                self.reserve_equipment_for_event(event, apply)

            return event
        except Exception as e:  # pylint: disable=broad-exception-caught
            log.error(f"Failed to create event #{result_id}: {str(e)[:256]}...")
            log.error(traceback.format_exc())
            if result_id:
                log.error("Failed; reverting event creation")
                log.info(eventbrite.delete_event_unsafe(result_id))

                airtable.update_record(
                    {schedule_event_id_field(): ""},
                    "class_automation",
                    "schedule",
                    event.schedule_id,
                )
            try:
                comms.send_discord_message(
                    f"Reverted class #{result_id}; creation failed: {str(e)[:256]}...\n"
                    "Check Cronicle logs for details",
                    "#class-automation",
                    blocking=False,
                )
            except Exception:  # pylint: disable=broad-exception-caught
                pass
            raise

    @staticmethod
    def send_class_scheduled_alerts(scheduled_by_instructor):
        """Send the same class-scheduled notifications that ``post_classes``
        emits through its Cronicle YAML pipeline."""
        msgs = builder.gen_class_scheduled_alerts(scheduled_by_instructor)
        for msg in msgs:
            target = msg.target.strip()
            content = f"{msg.subject}\n\n{msg.body}"
            if target.startswith(("#", "@")):
                comms.send_discord_message(content, target, blocking=True)
            else:
                comms.send_email(msg.subject, msg.body, [target], msg.html)
            airtable.log_comms(msg.id, target, msg.subject, "Sent")
        return msgs

    @command(
        arg(
            "--min-future-days",
            help="Don't schedule classes closer than this many days",
            type=int,
            default=20,
        ),
        arg(
            "--apply",
            help="Actually push the classes; will only print otherwise",
            action=argparse.BooleanOptionalAction,
            default=False,
        ),
        arg(
            "--ovr",
            help="Only schedule items with this ID will always be acted upon (repeatable)",
            type=str,
            nargs="+",
            default=[],
        ),
        arg(
            "--publish",
            help="Publish the classes so they are visible in the event list",
            action=argparse.BooleanOptionalAction,
            default=True,
        ),
        arg(
            "--reserve",
            help="Pre-reserve equipment in the areas when the class is sheduled",
            action=argparse.BooleanOptionalAction,
            default=True,
        ),
        arg(
            "--registration",
            help="Publish the classes so people can register to take them",
            action=argparse.BooleanOptionalAction,
            default=True,
        ),
        arg(
            "--discounts",
            help="Include AMP, Member, and Instructor discounts for all events",
            action=argparse.BooleanOptionalAction,
            default=True,
        ),
    )
    def post_classes(
        self, args, _
    ):  # pylint: disable=too-many-locals, too-many-branches, too-many-statements
        """Post a list of classes to Eventbrite"""
        log.info(
            f"Classes will {'NOT ' if not args.publish else ''}be published to the public list"
        )
        log.info(
            f"Classes will {'NOT ' if not args.registration else ''}be open for registration"
        )
        log.info(
            f"Discounts will {'NOT ' if not args.discounts else ''}be applied to new classes"
        )
        log.info(
            f"Equipment will {'NOT ' if not args.reserve else ''}be reserved for new classes"
        )

        if args.ovr:
            log.info(
                "Overriding to specifically schedule ONLY classes in Airtable "
                f"Schedule with ID {args.ovr}"
            )

        num = 0
        to_schedule: list[airtable.ScheduledClass] = list(
            resolve_schedule(args.min_future_days, args.ovr)
        )
        scheduled_by_instructor: defaultdict[str, list[airtable.ScheduledClass]] = (
            defaultdict(list)
        )
        to_schedule.sort(key=lambda e: e.start_time)

        log.info(f"Scheduling {len(to_schedule)} events:")
        for event in to_schedule:
            log.info(
                f"{event.start_time} {event.schedule_id} {event.instructor_name}: {event.name}"
            )
            log.info(
                f"${event.price}, {event.capacity} students, sessions "
                f"{[s[0].strftime('%Y-%m-%d %-I:%M %p') for s in event.sessions]}"
            )

            num += 1
            try:
                self.schedule_event(
                    event,
                    publish=args.publish,
                    registration=args.registration,
                    reserve=args.reserve,
                    apply=args.apply,
                )
                scheduled_by_instructor[event.instructor_email].append(event)
                log.info("Added to notification list")
            except Exception:  # pylint: disable=broad-exception-caught
                log.info("Continuing to next proposed class")

        print_yaml(builder.gen_class_scheduled_alerts(scheduled_by_instructor))
