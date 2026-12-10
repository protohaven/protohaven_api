"""Commands related to reserving equipment and the Booked reservation system"""

import argparse
import datetime
import logging
from collections import defaultdict
from functools import lru_cache

import rapidfuzz

from protohaven_api.automation.classes import events as eauto
from protohaven_api.commands.decorator import arg, command, print_yaml
from protohaven_api.config import tznow
from protohaven_api.integrations import airtable, booked, neon
from protohaven_api.integrations.comms import Msg
from protohaven_api.integrations.models import BookedUser

log = logging.getLogger("cli.reservation")


class Commands:
    """Commands for reserving equipment and configuring the Booked reservation system"""

    @lru_cache(maxsize=1)
    def _area_colors(self):
        ac = {}
        for a in airtable.get_areas():
            if not a["fields"].get("Name"):
                continue
            ac[a["fields"]["Name"]] = a["fields"].get("Color")
        return ac

    @staticmethod
    def _airtable_class_map(schedule):
        """Builds a map of Airtable classes keyed by area and session start.

        This includes classes that may no longer be published in Eventbrite,
        which is useful context when reporting orphaned reservations.
        """
        result = defaultdict(list)
        for cls in schedule:
            areas = [cls.areas] if isinstance(cls.areas, str) else (cls.areas or [])
            for session_start, _ in cls.sessions:
                for area in areas:
                    if area:
                        result[area].append((session_start, cls))
        return result

    @staticmethod
    def _airtable_class_info(area, reservation_start, airtable_class_map, tolerance):
        """Returns a human-readable description of the Airtable class(es) that
        match an orphaned reservation by area and start time."""
        matches = []
        for session_start, cls in airtable_class_map.get(area, []):
            if (
                abs((reservation_start - session_start).total_seconds())
                <= tolerance.total_seconds()
            ):
                matches.append(cls)
        if not matches:
            return ""

        seen = set()
        parts = []
        for cls in matches:
            name = cls.name or "Unknown class"
            instructor = cls.instructor_name
            key = (name, instructor)
            if key in seen:
                continue
            seen.add(key)
            parts.append(f"{name} (Instructor: {instructor})" if instructor else name)
        return "; ".join(parts)

    def _sync_reservable_tool(self, r, t):
        name = t["fields"].get("Tool Name")
        area = t["fields"].get("Name (from Shop Area)", [None])[0]
        if not area:
            raise RuntimeError(
                f"Airtable tool record {t['id']} missing name and/or area: {name} {area}"
            )

        resource_id = t["fields"].get("BookedResourceId")
        tool_code = t["fields"].get("Tool Code")
        full_clearance_code = (
            neon.resolve_clearance_code_full(tool_code) if tool_code else None
        )
        clearance_code = (
            full_clearance_code.split(":")[0].strip().upper()
            if full_clearance_code
            else ""
        )

        log.info(f'{tool_code} #{resource_id} "{name}"')
        r = booked.get_resource(resource_id)
        reservable = t["fields"].get("Current Status", "Unknown").split()[
            0
        ].lower() in ("green", "yellow")
        return booked.stage_tool_update(
            r,
            {
                "area": area,
                "tool_code": tool_code or "",
                "clearance_code": clearance_code,
            },
            reservable=reservable,
            name=f"{area} - {name}",
            color=self._area_colors().get(area) or "",
            # 3D printers allow reservations across days
            allowMultiday=(area == "3D Printing"),
        )

    def _sync_booked_permissions(
        self, airtable_booked_ids, all_resources, summary, apply
    ):
        perms = set(booked.get_members_group_tool_permissions())
        perms_delta = airtable_booked_ids - perms
        if len(perms_delta) > 0:
            log.info(
                "The following tool IDs aren't part of the Members group in Booked:"
            )
            for missing in [
                f"#{v['resourceId']} {v['name']}"
                for r, v in all_resources.items()
                if r in perms_delta
            ]:
                log.info(missing)
                summary.append(f"Add to Members group: {missing}")
            if apply:
                log.info("Updating Members group tool permissions...")
                # Note that `airtable_booked_ids` is populated such that all entries
                # are known to exist in Booked.
                log.info(
                    str(booked.set_members_group_tool_permissions(airtable_booked_ids))
                )

    @command(
        arg(
            "--apply",
            help="If false, don't perform changes",
            action=argparse.BooleanOptionalAction,
            default=False,
        ),
        arg(
            "--filter",
            help="CSV of Airtable tool codes to constrain sync to",
            default=None,
        ),
        arg(
            "--exclude_areas",
            help="CSV of areas to exclude from syncing",
            default=None,
        ),
    )
    def sync_reservable_tools(  # pylint: disable=too-many-branches, too-many-statements, too-many-locals
        self, args, pct
    ):
        """Sync metadata of tools in Airtable with their entries in Booked. Create new
        resources in Booked if none exist, and back-propagate Booked IDs.
        After the sync, resources that exist in Booked and not in Airtable will
        raise an exception, but not acted upon.

        Booked "Resource Groups" are also assessed during the sync; if they do not
        exactly match the list of areas of all tools, an exception is thrown and
        no changes are made.
        2024-04-12: There is currently no programmatic way to create a resource
        group - it can only be done via the web interface.

        """
        pct.set_stages(4)
        if not args.apply:
            log.warning("==== --apply NOT SET, NO CHANGES WILL BE MADE ====")
        if args.filter is not None:
            args.filter = {a.strip().upper() for a in args.filter.split(",")}
            log.warning(f"Filtering to tools by tool code: {args.filter}")
        scoped = args.filter is not None
        if args.exclude_areas is not None:
            args.exclude_areas = {a.strip() for a in args.exclude_areas.split(",")}
            log.warning(f"Excluding areas: {args.exclude_areas}")
        else:
            args.exclude_areas = set()
        groups = {
            k.replace("&amp;", "&"): v
            for k, v in booked.get_resource_group_map().items()
        }
        pct[0] = 1
        in_airtable = set(self._area_colors().keys()) - args.exclude_areas
        in_booked = set(groups.keys()) - args.exclude_areas

        log.info(
            f"Resolved {len(in_airtable)} airtable areas and {len(in_booked)} booked "
            "resource groups, minus excluded areas"
        )
        if in_airtable != in_booked:
            missing_from_booked = in_airtable - in_booked
            extra_in_booked = in_booked - in_airtable
            raise RuntimeError(
                f"Mismatch in Airtable Areas vs Booked Resource Groups:"
                f"\n- Present in Airtable but not Booked: {missing_from_booked}"
                f"\n- Additional in Booked not in Airtable or default filter: {extra_in_booked}"
                "\n\nTo remedy, add missing groups at "
                "https://reserve.protohaven.org/Web/admin/resources/#/groups"
            )
        pct[1] = 1

        airtable_booked_ids = set()
        summary = []
        all_resources = {r["resourceId"]: r for r in booked.get_resources()}
        tools = list(airtable.get_tools())
        for i, t in enumerate(tools):
            pct[2] = i / len(tools)
            if not t["fields"].get("Reservable", False):
                continue
            r = all_resources.get(t["fields"].get("BookedResourceId"))
            if not r:
                if scoped:
                    log.info(
                        "Skipping placeholder creation for %s during scoped run",
                        t["fields"].get("Tool Name"),
                    )
                    continue
                summary.append(
                    f"Create placeholder resource for {t['fields'].get('Tool Name')}"
                )
                log.info(summary[-1])
                if args.apply:
                    r = booked.create_resource("placeholder")
                    airtable.set_booked_resource_id(t["id"], r["resourceId"])

            if not r:  # Note: args.apply == False or insert failure results in r = None
                continue

            airtable_booked_ids.add(int(r["resourceId"]))
            if (
                args.filter is not None
                and t["fields"].get("Tool Code").strip().upper() not in args.filter
            ):
                continue

            r, changes = self._sync_reservable_tool(r, t)
            if changes:
                summary.append(f"Change {r['name']}: {', '.join(changes)}")
                if args.apply:
                    log.info(booked.update_resource(r))

        if scoped:
            log.info(
                "Scoped run (--filter set); skipping Members group permission "
                "rewrite and extra-resource validation"
            )
        else:
            self._sync_booked_permissions(
                airtable_booked_ids, all_resources, summary, args.apply
            )
            pct[3] = 0.5

            extra_booked_resources = {
                k: v
                for k, v in booked.get_resource_id_to_name_map().items()
                if k not in airtable_booked_ids
            }
            if len(extra_booked_resources) > 0:
                raise RuntimeError(
                    "These resources exist in Booked, but not in Airtable: "
                    f"{extra_booked_resources}"
                )
        log.info("Done - all resources in Booked exist in Airtable")

        if len(summary) > 0:
            print_yaml(
                [
                    Msg.tmpl(
                        "tool_sync_summary",
                        target="#tool-automation",
                        changes=summary,
                        n=len(summary),
                    )
                ]
            )
        else:
            print_yaml([])

    def _fetch_neon_sources(self):
        neon_members = []
        for member in neon.search_all_members(
            [
                "Company ID",
                "First Name",
                "Last Name",
                "Email 1",
                "Account Current Membership Status",
                neon.CustomField.BOOKED_USER_ID,
            ]
        ):
            if not member.email or not member.can_reserve_tools():
                continue
            neon_members.append(member)
        log.info(
            f"Fetched {len(neon_members)} neon members with email addresses that "
            "can reserve tools"
        )
        return neon_members

    def _fetch_booked_sources(self):
        booked_users = booked.get_all_users()
        booked_user_data = {user.id: user for user in booked_users}
        log.info(f"Fetched {len(booked_user_data)} booked users")
        return booked_user_data

    @staticmethod
    def _booked_user_match_score(member, booked_user):
        """Score how closely a Neon member matches an existing Booked user.

        The score combines first name, last name, and email address so that
        duplicate Booked User ID mappings can be resolved in favor of the
        Neon account that already matches the Booked record.
        """
        member_value = rapidfuzz.utils.default_process(
            f"{member.fname or ''} {member.lname or ''} {member.email or ''}"
        )
        booked_value = rapidfuzz.utils.default_process(
            f"{booked_user.first_name or ''} {booked_user.last_name or ''} "
            f"{booked_user.email or ''}"
        )
        return rapidfuzz.fuzz.WRatio(member_value, booked_value)

    def _resolve_duplicate_booked_ids(  # pylint: disable=too-many-locals
        self, members, booked_user_data, apply, summary: list[str]
    ):
        """Resolve Neon accounts that reference the same Booked User ID.

        Returns ``(member, booked_id)`` pairs for the main sync loop. The
        Neon account that best matches the existing Booked user keeps the
        shared ID. When applying changes, every other account in the
        duplicate set gets a newly created Booked user and its Neon custom
        field is updated to that new ID.
        """
        by_booked_id = defaultdict(list)
        result = []
        for member in members:
            booked_id = member.booked_id
            if booked_id is None:
                result.append((member, None))
            else:
                by_booked_id[booked_id].append(member)

        for booked_id, group in by_booked_id.items():
            if len(group) == 1:
                result.append((group[0], booked_id))
                continue

            existing_booked_user = booked_user_data.get(booked_id)
            if not existing_booked_user:
                # Let the main sync raise the usual invalid-ID error for
                # whichever member it encounters first.
                result.extend((member, booked_id) for member in group)
                continue

            def score(member, existing=existing_booked_user):
                return self._booked_user_match_score(member, existing)

            ranked = sorted(group, key=score, reverse=True)
            preferred = ranked[0]
            result.append((preferred, booked_id))
            log.warning(
                "Duplicate Booked User ID %s shared by %d Neon accounts; "
                "preserving mapping for %s (%s)",
                booked_id,
                len(group),
                preferred.name,
                preferred.email,
            )
            summary.append(
                f"Duplicate Booked #{booked_id} preserved for "
                f"{preferred.name} ({preferred.email})"
            )

            for member in ranked[1:]:
                log.warning(
                    "Duplicate Booked User ID %s: %s (%s) needs a separate "
                    "Booked user",
                    booked_id,
                    member.name,
                    member.email,
                )
                summary.append(
                    f"Create separate Booked user for {member.name} "
                    f"({member.email}); currently shares Booked #{booked_id} "
                    f"with {preferred.name} ({preferred.email})"
                )
                if not apply:
                    result.append((member, booked_id))
                    continue

                created = booked.create_user_as_member(
                    member.fname, member.lname, member.email
                )
                if created.get("errors"):
                    for error in created["errors"]:
                        log.error(error)
                    summary.append(
                        f"Error(s) setting up Booked user for {member.name}: "
                        f"{created.get('errors')}"
                    )
                    continue

                new_booked_id = created.get("userId")
                if not new_booked_id:
                    log.error("Booked user creation returned no userId: %s", created)
                    summary.append(
                        f"Error(s) setting up Booked user for {member.name}: "
                        "no userId returned"
                    )
                    continue

                new_booked_id = int(new_booked_id)
                neon.set_booked_user_id(member.neon_id, new_booked_id)
                booked_user_data[new_booked_id] = BookedUser(
                    id=new_booked_id,
                    first_name=member.fname or "",
                    last_name=member.lname or "",
                    email=(member.email or "").lower(),
                    raw_data={},
                )
                result.append((member, new_booked_id))
                summary.append(
                    f"Booked #{new_booked_id} associated with neon "
                    f"#{member.neon_id} {member.name}"
                )

        return result

    @command(
        arg(
            "--apply",
            help="If false, don't perform changes",
            action=argparse.BooleanOptionalAction,
            default=False,
        ),
        arg(
            "--exclude",
            help="CSV of email addresses of users to exclude from syncing",
            default=None,
        ),
        arg(
            "--include",
            help="CSV of email addresses of users to strictly include",
        ),
    )
    def sync_booked_members(
        self, args, pct
    ):  # pylint: disable=too-many-statements, too-many-locals, too-many-branches
        """Ensures that members are able to reserve tools, and non-members are not.

        Members are authed to Booked using their first name, last name, and email address.
        See https://www.bookedscheduler.com/help/oauth/oauth-configuration/
        We must make sure these fields match between Neon and Booked.
        """

        if args.exclude is not None:
            args.exclude = {a.strip().lower() for a in args.exclude.split(",")}
            log.warning(f"excluding users by email: {args.exclude}")
        else:
            args.exclude = set()
        if args.include is not None:
            args.include = {a.strip().lower() for a in args.include.split(",")}
            log.warning(f"including users by email: {args.include}")
        include_only = args.include is not None

        pct.set_stages(4)
        neon_members = self._fetch_neon_sources()
        pct[0] = 1
        booked_user_data = self._fetch_booked_sources()
        email_to_booked_user = {
            user.email.lower(): user for user in booked_user_data.values()
        }
        pct[1] = 1

        summary: list[str] = []
        members_to_sync = []
        for member in neon_members:
            member_email_lower = member.email.lower()
            if member_email_lower in args.exclude:
                log.info(f"Skipping excluded {member.email}")
                continue
            if args.include and member_email_lower not in args.include:
                log.info(f"Skipping not explicitly included {member.email}")
                continue
            members_to_sync.append(member)

        # Resolve shared Booked User IDs before the main sync so the loop
        # below never overwrites one shared Booked record for two accounts.
        members_to_sync = self._resolve_duplicate_booked_ids(
            members_to_sync, booked_user_data, args.apply, summary
        )

        booked_member_ids = set()
        for i, (member, booked_id) in enumerate(members_to_sync):
            pct[2] = i / len(members_to_sync) if members_to_sync else 1
            if not booked_id:
                log.info(
                    f"Active member {member.name} ({member.email}) with no Booked User ID"
                )
                existing_booked_user = email_to_booked_user.get(member.email.lower())
                if existing_booked_user:
                    log.info(
                        f"Existing booked user with email {member.email}; associating that"
                    )
                    booked_id = existing_booked_user.id
                elif args.apply:
                    u = booked.create_user_as_member(
                        member.fname, member.lname, member.email
                    )
                    if u.get("errors"):
                        for e in u["errors"]:
                            log.error(e)
                        summary.append(
                            f"Error(s) setting up Booked user for {member.name}: "
                            f"{u.get('errors')}"
                        )
                        continue
                    booked_id = u["userId"]

                if booked_id and args.apply:
                    booked_member_ids.add(int(booked_id))
                    neon.set_booked_user_id(member.neon_id, booked_id)
                    summary.append(
                        f"Booked #{booked_id} associated with neon #{member.neon_id} "
                        f"{member.name}"
                    )
                    log.info(summary[-1])
            else:
                existing_booked_user = booked_user_data.get(booked_id)
                if not existing_booked_user:
                    raise RuntimeError(
                        f"Neon user {member.name} has invalid booked user ID {booked_id}"
                    )
                booked_member_ids.add(booked_id)
                # Check if the booked user data matches the neon member data
                booked_user_tuple = (
                    existing_booked_user.first_name,
                    existing_booked_user.last_name,
                    existing_booked_user.email,
                )
                member_tuple = (member.fname, member.lname, member.email.lower())
                if booked_user_tuple != member_tuple:
                    summary.append(
                        f"Update booked #{booked_id}: {booked_user_tuple} -> {member_tuple}"
                    )
                    log.info(summary[-1])
                    if args.apply:
                        data = booked.get_user(booked_id)
                        if not data or not data.get("id"):
                            raise RuntimeError(
                                f"Failed to get user data for {booked_id}: {data}"
                            )
                        data["firstName"] = member.fname
                        data["lastName"] = member.lname
                        data["emailAddress"] = member.email
                        rep = booked.update_user(booked_id, data)
                        log.info(f"Response {rep}")

        pct[3] = 0.5
        current_member_user_ids = {
            int(u.split("/")[-1]) for u in booked.get_members_group()["users"]
        }
        group_user_ids = booked_member_ids
        if include_only:
            # A scoped QA run must not remove existing Members group users.
            group_user_ids = current_member_user_ids | booked_member_ids
        added_member_strings = [
            f"#{user.id} {user.full_name} ({user.email})"
            for user_id in booked_member_ids - current_member_user_ids
            if (user := booked_user_data.get(user_id))
        ]
        removed_member_strings = (
            []
            if include_only
            else [
                f"#{user.id} {user.full_name} ({user.email})"
                for user_id in current_member_user_ids - booked_member_ids
                if (user := booked_user_data.get(user_id))
            ]
        )
        if args.apply and group_user_ids:
            log.info(str(booked.assign_members_group_users(list(group_user_ids))))

        if len(added_member_strings) + len(removed_member_strings) > 0:
            summary.append(
                f"Assigning Members group to {len(booked_member_ids)} "
                + f"booked users (added {added_member_strings}, removed {removed_member_strings})"
            )
            log.info(summary[-1])

        if len(summary) > 0:
            print_yaml(
                [
                    Msg.tmpl(
                        "booked_member_sync_summary",
                        target="#tool-automation",
                        changes=summary,
                        n=len(summary),
                    )
                ]
            )
        else:
            print_yaml([])

    @command(
        arg(
            "--apply",
            help="If false, don't perform changes",
            action=argparse.BooleanOptionalAction,
            default=False,
        ),
        arg(
            "--days",
            help="Number of days in the future to check for orphaned reservations",
            type=int,
            default=90,
        ),
        arg(
            "--max",
            help="Max number of reservations to clean up",
            default=10,
        ),
    )
    def cleanup_orphaned_class_reservations(
        self, args, pct
    ):  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
        """Compare automation-created reservations with published classes and remove
        reservations that no longer have a matching, published class.

        When reporting reservations to be removed, Airtable schedule data is
        consulted so the message can identify the class each reservation was
        associated with, if that class still exists in Airtable.

        This command:
        1. Fetches automation-created reservations (made by system@protohaven.org)
        2. Fetches published classes from Neon
        3. Matches reservations to classes by time and area
        4. Removes reservations without matching published classes
        """

        if not args.apply:
            log.warning("==== --apply NOT SET, NO CHANGES WILL BE MADE ====")

        pct.set_stages(4)

        # Step 1: Fetch published classes from Neon with Airtable data
        now = tznow()
        end_date = now + datetime.timedelta(days=args.days)

        log.info(f"Fetching published classes from {now} to {end_date}")
        published_events = []

        # Use fetch_upcoming_events which merges Neon and Airtable data
        try:
            for event in eauto.fetch_upcoming_events(
                back_days=3,
                published=True,  # Only published events
                merge_airtable=True,  # Merge with Airtable schedule data (for areas)
                attendees=False,
                tickets=False,
            ):
                if not event.airtable_data:
                    log.warning(
                        f"Airtable data not matched for event {event.event_id}: "
                        f"{event.name} on {event.start_date}"
                    )
                    continue

                # Check if event ends within our time window
                if event.end_date and event.end_date <= end_date:
                    published_events.append(event)
        except (ConnectionError, TimeoutError, ValueError) as e:
            log.warning(
                f"Error fetching events: {e}. Continuing with empty event list."
            )

        log.info(f"Found {len(published_events)} published events with Airtable data")
        published_events.sort(key=lambda e: e.start_date)
        pct[0] = 1

        # Step 2: Fetch automation-created reservations
        # Use the new helper function that gets all automation reservations
        interval = (now, end_date)
        automation_reservations = list(booked.get_automation_reservations(interval))

        log.info(
            f"Found {len(automation_reservations)} automation-created reservations"
        )
        pct[1] = 1

        # Step 3: Build map of class sessions by area and time
        class_time_map = defaultdict(set)
        for event in published_events:
            log.info(f"{event.name} - {event.areas}")
            sessions = event.sessions or [(event.start_date, event.end_date)]
            for session_start, _ in sessions:
                log.info(f"\t{session_start.isoformat()}")
                for area in event.areas or []:
                    class_time_map[area].add(session_start)

        log.info(f"Built time map with {len(class_time_map)} areas")
        if len(class_time_map) == 0:
            raise RuntimeError("No classes found; no reservations will be cancelled")
        pct[2] = 1

        # Build a secondary map from all Airtable schedule rows (not just
        # currently-published events) so cleanup messages can identify the class
        # an orphaned reservation was originally associated with.
        airtable_class_map = defaultdict(list)
        if automation_reservations:
            try:
                airtable_class_map = self._airtable_class_map(
                    airtable.get_class_automation_schedule()
                )
            except (ConnectionError, TimeoutError, ValueError, RuntimeError) as e:
                log.warning(f"Error fetching Airtable class schedule: {e}")

        # Step 4: Identify orphaned reservations
        orphaned_reservations = []
        summary = []
        time_tolerance = datetime.timedelta(minutes=5)

        # Get resource to area mapping (reverse of usual)
        res_to_area = {
            r: a for a, rr in booked.get_resource_area_map().items() for r in rr
        }
        log.info(f"Resource to area: {res_to_area}")

        # Check each automation reservation
        for reservation in automation_reservations:
            reservation_area = res_to_area.get(reservation["resourceId"])
            if not reservation_area:
                log.warning(
                    f"Could not find area for reservation "
                    f"{reservation['referenceNumber']} with resource "
                    f"{reservation['resourceId']}"
                )
                continue

            # Look for matching class session by area and start time
            reservation_start = reservation["startDate"]
            found_match = False
            for class_start in class_time_map[reservation_area]:
                if (
                    abs((reservation_start - class_start).total_seconds())
                    <= time_tolerance.total_seconds()
                ):
                    found_match = True
                    log.info("Match found")
                    break

            if not found_match:
                # This reservation doesn't have a matching published class
                log.info("Match not found")
                orphaned_reservations.append(
                    {
                        "reference_number": reservation["referenceNumber"],
                        "resource_id": reservation["resourceId"],
                        "resource_name": reservation["resourceName"],
                        "area": reservation_area,
                        "start": reservation_start,
                        "title": reservation.get("title", ""),
                    }
                )

                airtable_class = self._airtable_class_info(
                    reservation_area,
                    reservation_start,
                    airtable_class_map,
                    time_tolerance,
                )
                summary.append(
                    f"Remove reservation #{reservation['referenceNumber']} for "
                    f"{reservation['resourceName']} in {reservation_area} "
                    f"({reservation_start}: "
                    f"{reservation.get('title', 'No title')})"
                    + (f" [Class: {airtable_class}]" if airtable_class else "")
                )
                log.info(summary[-1])
                if len(orphaned_reservations) == args.max:
                    log.info("Max number of reservations reached")
                    break

        pct[3] = 1

        # Step 5: Remove orphaned reservations if apply is set
        if args.apply and orphaned_reservations:
            log.info(f"Removing {len(orphaned_reservations)} orphaned reservations")
            for orphan in orphaned_reservations:
                try:
                    result = booked.delete_reservation(orphan["reference_number"])
                    log.info(
                        f"Deleted reservation #{orphan['reference_number']}: {result}"
                    )
                except (ConnectionError, TimeoutError, RuntimeError) as e:
                    log.error(
                        f"Failed to delete reservation #{orphan['reference_number']}: {e}"
                    )
                    summary.append(
                        f"Failed to delete reservation #{orphan['reference_number']}: {e}"
                    )

        # Output summary
        if len(summary) > 0:
            print_yaml(
                [
                    Msg.tmpl(
                        "orphaned_reservations_cleanup",
                        target="#tool-automation",
                        changes=summary,
                        n=len(orphaned_reservations),
                        apply=args.apply,
                    )
                ]
            )
        else:
            log.info("No orphaned reservations found")
            print_yaml([])
