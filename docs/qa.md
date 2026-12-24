# Post-deploy QA process

## Cronicle jobs

Convert `protohaven_api/scripts/backup_cronicle_jobs.py` to a CLI command (e.g.
python3 -m protohaven_api.cli backup_cronicle --api_key=...

## Web services

If these test cases can be exercised in Cypress/python tests, implement tests.

If they require a production environment to test, add them to `qa/`.

- https://api.protohaven.org/
  - After login, page redirects to /member, loads and displays clearances
  - Can logout via top right link
  - Shop Status and Instructor Dashboard links are clickable if shown
  - Recert card is not visible unless opted in (hello+testmember@protohaven.org
    should not see the link)
  - Recert card shows link to wiki as well as some tools with recerts
    configured.
- https://api.protohaven.org/welcome
  - Cannot trigger login with empty or all-whitespace entries
  - Member sign in fails with hello+testnonmember@protohaven.org
  - Member sign in with hello+testalert@protohaven.org sends the notice
  - Member sign in at the wrong time presents a warning display
  - Member sign in with hello+testmember@protohaven.org succeeds but sends
    "multiple accounts" validation alert to `#membership-automation` on Discord
  - Displays the day's reservations when valid member logs in, including ones
    from earlier in the day
  - Member sign in with hello+testampmake@protohaven.org succeeds, no validation
    alerts
  - Guest sign in presents waiver (but not member agreement) and completes -
    check the `Sign Ins` airtable.
- https://api.protohaven.org/events
  - Displays upcoming calendar events
  - Shows reservations; can hover to see more details
  - Shows classes including instructor and attendee data, both Neon and
    Eventbrite
- https://api.protohaven.org/techs
  - Door lock state shown at top nav if logged in; matches Wyze state
  - Cal loads, individual shifts can be clicked, overridden, reverted
  - Cal can change date range, highlights current day
  - Cal swap overrides send an alert to the #techs channel
  - Nov 11 is NOT overriden to have zero techs (i.e. Veteran's Day not a
    Protohaven observed holiday)
  - Nov 27 IS overridden to have zero techs (Thanksgiving is a protohaven
    holiday)
  - Members tab shows today's sign-ins, different dates can be shown
  - Searching by member is possible; shows sign in day stats
  - Tool states load
  - Can view history for a tool by clicking the link
  - Tool guide and clearance documentation status are shown
  - Docs pages missing approvals can click to the wiki page
  - Can sort tools by name, urgency, time in state etc.
  - Can filter tools by area
  - Storage tab allows for looking up Neon ID by name/email
  - Storage subscriptions card shows active subscription state - but no unpaid
    invoices if not lead
  - Storage subscription data is not shown if not logged in
  - Storage subs have badges where unpaid invoices and can be clicked to show
    links
  - Storage sub type, ID, and note can all be edited and saved successfully
  - Airtable-based storage subs shown; help text link to Airtable works
  - Areas have some leads assigned to them
  - Areas has populated "additional contacts" section at the bottom of the pane
  - If a lead: techs roster can set interest, expertise, shift info
  - If logged in as Shop Tech: techs roster can set interest and expertise (but
    not other fields) for that user
  - Techs roster can view clearances and sort by name/clearances
  - Techs roster has some tech photos & bios shown
  - Techs roster not visible if not a tech (e.g. not logged in)
  - Techs roster can disenroll via button click and confirmation modal (use Shop
    Tech user)
  - Techs roster can enroll by search and submit (use Shop Tech user)
  - Techs roster can enroll and create a new member (delete in Neon CRM after)
  - Events tab can create, register, unregister, and delete a techs-only class
  - Attendance tab can run an attendance report over a time period
  - Attendance tab not shown when not logged in as a lead
  - Full tech name is visible on calendar only when logged in as a tech / tech
    lead
  - Members tab shows "access denied" when not logged in
  - Area leads only show first name when not signed in
  - Unauthenticated user cannot see tech roster
  - In incognito window (not logged in) cannot make edits to tech data, cal
    overrides
  - Non-tech (hello+testmember@protohavenorg) cannot make edits to tech data,
    cal overrides
- https://api.protohaven.org/instructor
  - Cannot access if not logged in/instructor
  - Loads profile data for instructor
  - Loads classes for instructor, including attendance data
  - Adding a new class on a holiday triggers validation error
  - Adding a new class on a day with similar area reservations triggers
    validation error
  - Adding a new class too close to a recent run of that class triggers
    validation error
  - Scheduling sessions more than 10 days apart triggers validation error (check
    dates to ensure same days/times on validation step)
  - Instructor can override schedule validation error
  - Schedule overrides send alerts to #edu-leads discord
  - Can mark unavailable for a class that hasn't posted
  - Class timing is correct (i.e. 6pm on scheduler -> 6pm when scheduled)
  - Can set supplies needed / supplies OK; sends notice to #supply-automation
  - Can switch between volunteer and paid state for class
  - "Actions > Submit Log" on a class switches to the Submit Log tab with that
    class selected and its details prefilled (no new window or Google Form) -
    including classes too old for the log tab's usual window, and future ones;
    the Submit Log nav link still starts from a blank log
  - Submit Log tab: selecting a class prefills name/date/hours/session type,
    preselects the class clearances, and lists the class roster with Neon
    membership badges
  - Submit Log tab: marking a student "Did not pass" sends them in the
    did-not-pass field; adding a student email vets it against Neon
  - Submit Log tab: the Students, Tool clearances earned and Instructor feedback
    sections are separated by rules and headed by their own titles
  - Submit Log tab: feedback scales word every rating, not just the ends (e.g.
    "Neither confident nor unconfident" for a 3 on the confidence scale)
  - Submit Log tab: validation messages point at the #software-bugs-and-feature-requests
    Discord channel (and the old Google Form) for problems, and a typed-but-not-added
    student email says to click "Add"
  - Submit Log tab: a mistyped student email shows "Did you mean" suggestions
    from the Neon account cache, and clicking one re-vets the corrected address
  - Submit Log tab: every student listed without a Neon account (roster or
    hand-added) is spell-checked against the Neon account cache; a typo-level
    match is offered as a one-click fix in that student's row, and applying it
    replaces the address and shows the account's real membership status
  - Submit Log tab: guests without a Neon account are accepted with a notice
    that clearances won't apply until they create an account
  - Submit Log tab: when every listed student passed, Submit Log refuses the
    submission with "Please confirm that all students passed before
    submitting." until "Confirm all students passed" is checked, and that
    checkbox is highlighted in yellow when it does; marking anyone as
    not-passed removes the requirement. The checkbox is marked with a red
    asterisk while it applies
  - Submit Log tab: a submitted log's toast lists any students with no Neon
    account and stays up twice as long (10s) as the plain "log submitted"
    toast, and the bug-report hint under a validation error is smaller and
    faded so the error itself stands out
  - Submit Log tab: pressing Enter in the student box adds the typed email,
    the same as clicking "Add"
  - Submit Log tab: the same student can't be listed twice - adding an email
    that's already in the list (in any capitalization) is refused with
    "already in the list", a roster that repeats an email is collapsed, a
    typo fix that would duplicate an existing student isn't offered, and
    submitting a duplicated list is refused
  - Submit Log tab: tool clearances are grouped by area and Select all / Clear
    selects an entire area; search matches area names (e.g. "Elec" lists the
    Electronics section), tool names and clearance codes
  - Submit Log tab: the clearances the selected class is scheduled to grant are
    highlighted and marked "class"; the highlight stays if one is un-checked
  - Submit Log tab: students are added by email or name (Name is fuzzy-matched
    against Neon accounts and offered as suggestions); emails with no Neon
    account show a "guest" badge whose hover text explains that clearances
    won't apply, and the "Did not pass" button is red for visibility
  - Submit Log tab: Class, Class name, Date and Hours are marked with a red
    asterisk and a "* required field" note sits by the Submit Log button; the
    class list starts on "Select the class you taught..." and submitting
    without picking one (or without any student) is refused with a message
  - Submit Log tab: classes that aren't listed can be logged with
    "Other / Private Instruction (not listed)", which submits no schedule ID
  - Submit Log tab: tool clearance options come from the Class Automation >
    Clearance Codes table; each row's "Form Name" is the Google Form checkbox
    label and spells out its area first (e.g. "3D Printing - 3D: 3D Printers"),
    so adding, renaming or regrouping a clearance there updates the form after
    a cache refresh (about 10 minutes); no separate mapping is maintained in
    config
  - Submit Log tab: submission appears in Logged Hours (and the Google Form
    response sheet) with instructor name/email, hours, students, clearances and
    feedback; students with a Neon account are listed by name
    ("Eve Johnson (eve@example.com)") in the passed / did-not-pass fields, and
    the Neon event ID is never shown in the UI
  - Submit Log tab: a part-filled log survives a page reload (browser cache,
    kept per instructor email, dropped after a week) - class, students and
    results, clearances, feedback and comments all come back; submitting the
    log clears it and leaves the form blank for the next one; opening the tab
    from a class' Actions menu still prefills that class rather than the draft
  - Submit Log tab: the "old Google Form" link is available both normally and
    when the log form fails to load
- https://api.protohaven.org/edu_lead
  - Admin Console button shown on instructor dashboard for education leads and
    other admin roles.
  - Cannot access without an admin role.
  - Roster page shown; view page and Neon CRM links work.
  - Instructor creation / enrollment / disenrollment via roster.
  - Instructors missing the Instructor API Server Role in Neon are highlighted
    on the roster.
  - Instructors missing a Neon account but present in Capabilities are
    highlighted on the roster.
  - Roster highlights missing paperwork on file (DD/Bio/W9).
  - Class Templates tab loads and shows class template metadata.
- https://api.protohaven.org/event_ticker
- https://api.protohaven.org/staff

## Webhooks

Convert these scripts to run using the environment in `qa/`, including comms
redirects and operating on ephemeral testing data.

Membership creation webhook

```shell
PH_SERVER_MODE=prod python3 -m protohaven_api.cli webhook_qa new_member
```

Clearance webhook

```shell
PH_SERVER_MODE=prod python3 -m protohaven_api.cli webhook_qa clearance
```

Maintenance data webhook

```shell
PH_SERVER_MODE=prod python3 -m protohaven_api.cli webhook_qa maintenance
```
