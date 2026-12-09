# Schedule table: migrating from linked to unlinked Class fields

## Background

The Schedule table historically stores class-template data through Airtable
lookup fields. A linked lookup field is named by appending `(from Class)` to
the Class Template field name, for example `Short Description (from Class)`.
When the Schedule table is unlinked from Class Templates, the same values must
live in ordinary Schedule fields without the suffix, for example
`Short Description`.

The code path that controls this is in
`protohaven_api/integrations/schedule_fields.py`:

- `linked_schedule_fields_enabled()` reads the
  `airtable/class_automation/linked_schedule_fields` config path.
  That path is populated from the
  `AIRTABLE_CLASS_AUTOMATION_LINKED_SCHEDULE_FIELDS` environment variable in
  `config.yaml`, and defaults to `true` in `.env.default`.
- `schedule_field(base_name)` returns either
  `f"{base_name} (from Class)"` (linked mode) or `base_name` (unlinked
  mode).
- `SCHEDULE_TEMPLATE_FIELDS` lists the Class Template fields that must be
  copied onto each new unlinked Schedule row.

The current list is:

```text
Hours
Days
Name
Period
Capacity
Name (from Area)
Image Link
Form Name (from Clearance)
Price
Summary (max 140 chars)
Short Description
What you Will Create
What to Bring/Wear
Clearances Earned
Age Requirement
Supply Cost
Category
Level
```

## Linked mode behavior

When `linked_schedule_fields_enabled()` is true:

- Schedule reads use `schedule_field()`, so they look for field names with
  the `(from Class)` suffix.
- `Class` is expected to be a link to the Class Templates table. `_class_refs`
  normalizes Airtable/NocoDB link objects to record IDs.
- `append_classes_to_schedule()` inserts only the writable Schedule fields and
  converts each class reference into the correct link format. The remote
  database populates the `(from Class)` lookup fields automatically.

## Unlinked mode behavior

When `linked_schedule_fields_enabled()` is false:

- Schedule reads look for plain field names (`schedule_field()` returns the
  base name unchanged).
- `Class` is expected to contain the Class Template name as a string, rather
  than a linked record reference.
- `ScheduledClass.from_schedule()` falls back to the Schedule `Name` field for
  `class_id` when there is no linked `Class` reference.
- `get_class_template_raw()` accepts either a Class Template record ID or a
  class name, so existing/new rows can still resolve their template.
- `append_classes_to_schedule()` calls `_unlinked_schedule_payload()` for each
  row. That helper looks up the Class Template, writes its `Name` into the
  Schedule `Class` field, and copies every present field from
  `SCHEDULE_TEMPLATE_FIELDS` onto the Schedule row before insertion.

## Migration steps

### 1. Prepare the Schedule table schema

While still running in linked mode, add the plain, writable Schedule fields
that correspond to each entry in `SCHEDULE_TEMPLATE_FIELDS`. The Airtable
lookup fields named `(from Class)` can remain in place during the migration;
they are read-only and can be removed later.

Note that two base names already contain their own suffix:

- `Name (from Area)`
- `Form Name (from Clearance)`

In linked mode these appear as `Name (from Area) (from Class)` and
`Form Name (from Clearance) (from Class)`. In unlinked mode they must exist
as exactly `Name (from Area)` and `Form Name (from Clearance)`.

### 2. Backfill existing Schedule rows

Existing rows only have template data in the `(from Class)` lookup fields, so
they must be backfilled before switching the code to unlinked mode.

For each Schedule row:

1. Use the existing `Class` link to identify the Class Template row.
2. For every field in `SCHEDULE_TEMPLATE_FIELDS` that exists on the template,
   copy the value into the matching plain Schedule field.
3. Replace the linked `Class` value with the Class Template `Name` string, or
   convert/recreate the `Class` field so it stores names rather than links.
4. Preserve the non-template Schedule fields such as `Instructor`,
   `Instructor ID`, `Email`, `Sessions`, `Confirmed`, `Rejected`,
   `Volunteer`, `Supply State`, and the event ID field.

Backfill while the `Class` link still exists; once the link is removed or the
field type is changed, the link target needed for the copy is harder to
recover.

### 3. Update configuration and deploy

Set the environment variable used by `config.yaml`:

```text
AIRTABLE_CLASS_AUTOMATION_LINKED_SCHEDULE_FIELDS=false
```

Then restart the API/worker processes so the new config value is loaded.

If the event ID field is also changing (`Neon ID` to `Event ID`, or vice
versa), set `AIRTABLE_SCHEDULE_EVENT_ID_FIELD` as well. The code reads the
configured field first and falls back to the legacy field name for reads.

### 4. Validate

- Fetch the schedule through `get_class_automation_schedule()` and confirm
  `ScheduledClass.from_schedule()` returns names, hours, descriptions,
  clearances, areas, capacity, and price from the plain fields.
- Schedule a new class through `push_class_to_schedule()` and confirm the
  inserted Schedule row contains copied template fields and a text `Class`
  name.
- Publish or update a class and confirm the Eventbrite event ID is written to
  the configured event ID field.
- If the class-listing frontend is in use, confirm class cards still render;
  see the caveat below.

### 5. Clean up

After the unlinked mode has been verified, the now-unused `(from Class)`
lookup fields can be removed from the Schedule table. Do not remove them until
you have verified the backfill and are comfortable with the rollback plan.

## Rollback

To return to linked mode, set
`AIRTABLE_CLASS_AUTOMATION_LINKED_SCHEDULE_FIELDS=true` and restart. This only
works cleanly if the linked `Class` field and `(from Class)` lookup fields are
still present (or can be restored), because linked mode reads the suffixed
fields and treats `Class` as a link reference.

## Caveat: raw Schedule data in the class-listing frontend

The Python backend normalizes most Schedule access through `schedule_field()`.
However, `svelte/src/lib/classes/class_card.svelte` currently reads raw
Schedule fields with hardcoded linked names such as
`Days (from Class)` and `Price (from Class)`. If unlinked mode is enabled
without also normalizing the `airtable_data` returned by `/class_listing` or
updating that frontend component, class cards will not show template-derived
values. Check and update that path as part of the migration.
