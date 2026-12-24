<script lang="ts">
	import { onMount } from 'svelte';
	import {
		Alert,
		Badge,
		Button,
		Card,
		CardBody,
		CardHeader,
		CardSubtitle,
		CardTitle,
		Spinner,
		Toast,
		ToastBody,
		ToastHeader
	} from '@sveltestrap/sveltestrap';
	import { get, post } from '$lib/api.ts';
	import { debounce } from '$lib/util';
	import FetchError from '../fetch_error.svelte';
	import type {
		LogFormAttendee,
		LogFormClass,
		LogFormFeedbackQuestion,
		EmailSuggestion,
		LogFormData,
		LogFormStudent,
		LogFormToolArea,
		StudentLookup,
		ToastMessage
	} from './types';

	export let email: string;
	/// Class to preselect, when the tab was opened from a class' Actions menu
	export let schedule_id: string | null = null;

	/// Session start times are all in shop-local time, so dates must be
	/// formatted in that timezone rather than the browser's.
	const TZ = 'America/New_York';

	let promise: Promise<LogFormData> = Promise.resolve(null) as unknown as Promise<LogFormData>;
	let data: LogFormData | null = null;

	/// Value of the "not listed" class option; private instruction has no
	/// schedule row to reference, so only the typed class name is submitted.
	const OTHER_CLASS = 'other';
	let class_id = '';
	let session_idx = 0;
	let class_name = '';
	let date = '';
	let hours = '';
	let session_type = '';
	let volunteer = false;

	let students: LogFormStudent[] = [];
	let all_passed_confirmed = false;
	/// Set when Submit Log was clicked without confirming, so the checkbox can
	/// be highlighted in the validation error's yellow.
	let all_passed_missing = false;
	/// What the instructor has typed in the "add a student" box; may be an email
	/// address or a name to search Neon accounts by.
	let manual_query = '';
	let manual_lookup: StudentLookup | null = null;
	let lookup_pending = false;

	let selected_tools: string[] = [];
	let tool_query = '';

	let feedback: Record<string, string> = {};
	let comments = '';

	let submitting = false;
	let submit_error: string | null = null;
	let toast_msg: ToastMessage | null = null;

	/// Unsent log entries, as kept in the browser between visits
	interface LogFormDraft {
		class_id: string;
		session_idx: number;
		class_name: string;
		date: string;
		hours: string;
		session_type: string;
		volunteer: boolean;
		students: LogFormStudent[];
		all_passed_confirmed: boolean;
		selected_tools: string[];
		feedback: Record<string, string>;
		comments: string;
	}

	/// Drafts are per instructor, so a shared browser doesn't hand one
	/// instructor's half-filled log to the next
	const DRAFT_KEY = 'log_form_draft:' + (email || '').toLowerCase();
	/// A week-old draft is stale: the class has likely been logged another way
	const DRAFT_MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;
	/// Set once the form has its data, so a draft is never saved over with the
	/// empty form shown while it loads
	let draft_ready = false;
	/// Class asked for from the Classes tab, until the log is submitted
	let preselect: string | null = schedule_id;

	/// Format a date as YYYY-MM-DD (what <input type="date"> requires) in the
	/// shop's timezone. `toLocaleDateString('en-CA')` would be shorter, but
	/// browsers without full locale data return a US-ordered string instead,
	/// which the date input then rejects as invalid.
	function iso_date(d: Date): string {
		const parts: Record<string, string> = {};
		for (const { type, value } of new Intl.DateTimeFormat('en-US', {
			timeZone: TZ,
			year: 'numeric',
			month: '2-digit',
			day: '2-digit'
		}).formatToParts(d)) {
			parts[type] = value;
		}
		return `${parts.year}-${parts.month}-${parts.day}`;
	}

	function today_local(): string {
		return iso_date(new Date());
	}

	function fmt_date(iso: string): string {
		if (!iso) {
			return '';
		}
		return iso_date(new Date(iso));
	}

	function fmt_short_date(iso: string): string {
		if (!iso) {
			return '';
		}
		return new Date(iso).toLocaleDateString('en-US', {
			timeZone: TZ,
			month: 'short',
			day: 'numeric',
			year: 'numeric'
		});
	}

	function fmt_time(iso: string): string {
		if (!iso) {
			return '';
		}
		return new Date(iso).toLocaleTimeString('en-US', {
			timeZone: TZ,
			hour: 'numeric',
			minute: '2-digit'
		});
	}

	$: selected_class = data?.classes.find((c) => c.schedule_id === class_id) || null;
	/// How long the submission toast stays up; warnings get twice as long
	const TOAST_MS = 5000;
	let toast_delay = TOAST_MS;

	/// Where to report problems with this form
	const DISCORD_HELP_URL = 'https://discord.com/channels/791673872529358869/1329811588068282430';

	/// The Google Form this tab replaces, used when the API can't be reached
	const FALLBACK_FORM_URL =
		'https://docs.google.com/forms/d/e/1FAIpQLScX3HbZJ1-Fm_XPufidvleu6iLWvMCASZ4rc8rPYcwu_G33gg/viewform';
	$: fallback_url = selected_class?.prefill || data?.fallback_url || FALLBACK_FORM_URL;
	$: needs_all_passed_confirm = students.length > 0 && !students.some((s) => s.mark === 'fail');

	// The highlight goes away as soon as it's no longer the problem
	$: if (all_passed_confirmed || !needs_all_passed_confirm) {
		all_passed_missing = false;
	}

	function closest_hour_option(value: number): string {
		const options = data?.hours || [];
		if (options.length === 0) {
			return String(value);
		}
		return options.reduce((best, opt) =>
			Math.abs(parseFloat(opt) - value) < Math.abs(parseFloat(best) - value) ? opt : best
		);
	}

	/// Single-session classes (and "other / private instruction") always log the
	/// single session answer; multi-session classes ask which session this is.
	function session_type_default(session_count: number, idx: number): string {
		const defaults = data?.session_type_defaults || {};
		const types = data?.session_types || [];
		if (session_count <= 1) {
			return defaults.single || types[0] || '';
		}
		return idx >= session_count - 1
			? defaults.wrapup || types[types.length - 1] || ''
			: defaults.continue || types[1] || types[0] || '';
	}

	function apply_session(c: LogFormClass, idx: number) {
		const s = c.sessions[idx];
		if (!s) {
			return;
		}
		date = fmt_date(s.start);
		hours = closest_hour_option(s.hours);
		session_type = session_type_default(c.sessions.length, idx);
	}

	/// Clearances this class is supposed to grant, as Google Form checkbox
	/// labels (the server matches them; see `tool_options_for_clearances`).
	/// They stay highlighted even if the instructor un-checks one, so it is
	/// obvious what the class is expected to teach.
	$: class_tools = new Set(selected_class?.tools || []);

	function fetch_attendees(schedule_id: string) {
		students = [];
		all_passed_confirmed = false;
		student_error = null;
		get('/instructor/log_form/attendees?schedule_id=' + encodeURIComponent(schedule_id))
			.then((attendees: LogFormAttendee[]) => {
				students = (attendees || [])
					.filter(
						(a, i, all) =>
							all.findIndex((b) => b.email.toLowerCase() === a.email.toLowerCase()) === i
					)
					.map((a) => ({
						email: a.email,
						name: a.name,
						membership_status: a.membership_status,
						mark: 'pass' as const,
						attendee: true
					}));
			})
			.catch((e) => {
				console.warn('Failed to load attendees', e);
			});
	}

	function class_for(id: string): LogFormClass | null {
		return data?.classes.find((c) => c.schedule_id === id) || null;
	}

	/// Reset the log to a blank one, for classes that aren't on the schedule
	/// (private instruction, or anything else the instructor has to type out)
	function blank_form() {
		class_name = '';
		date = today_local();
		hours = closest_hour_option(1);
		session_type = session_type_default(1, 0);
		volunteer = false;
		selected_tools = [];
		students = [];
	}

	function on_class_change() {
		clear_student_search();
		// Note: `selected_class` is computed reactively and may not have been
		// updated yet when this runs, so look the class up by ID directly.
		const c = class_for(class_id);
		if (!c) {
			blank_form();
			return;
		}
		class_name = c.name;
		volunteer = c.volunteer;
		session_idx = c.sessions.length > 0 ? c.sessions.length - 1 : 0;
		apply_session(c, session_idx);
		selected_tools = [...(c.tools || [])];
		fetch_attendees(c.schedule_id);
	}

	function on_session_change() {
		if (selected_class) {
			apply_session(selected_class, session_idx);
			// A different session may have a different cohort
			fetch_attendees(selected_class.schedule_id);
		}
	}

	/// Neon lookups happen while typing, but only after a pause that long: the
	/// account cache is large and every keystroke would be a round trip.
	const LOOKUP_DEBOUNCE_MS = 400;
	const debounced_lookup = debounce((q: string) => lookup(q), LOOKUP_DEBOUNCE_MS);

	function clear_student_search() {
		debounced_lookup.cancel();
		manual_query = '';
		manual_lookup = null;
		lookup_pending = false;
	}

	/// Look up the typed text once typing pauses; the result is ignored if the
	/// box has changed again in the meantime.
	function on_student_input() {
		student_error = null;
		const q = manual_query.trim();
		if (!q) {
			debounced_lookup.cancel();
			manual_lookup = null;
			lookup_pending = false;
			return;
		}
		debounced_lookup(q);
	}

	/// Enter adds the typed email, the same as clicking "Add", so a student can
	/// be entered without reaching for the mouse.
	function on_student_keydown(e: KeyboardEvent) {
		if (e.key === 'Enter' && can_add_manual) {
			e.preventDefault();
			add_student();
		}
	}

	/// Blurring looks the address up right away rather than waiting out the
	/// debounce.
	function on_student_blur() {
		debounced_lookup.cancel();
		const q = manual_query.trim();
		if (q && manual_lookup?.query !== q) {
			lookup(q);
		}
	}

	function vet_email(q: string): Promise<StudentLookup> {
		return get('/instructor/log_form/student?q=' + encodeURIComponent(q));
	}

	function lookup(q: string): Promise<StudentLookup> {
		lookup_pending = true;
		return vet_email(q)
			.then((res: StudentLookup) => {
				// Drop the response if the instructor has typed something else
				if (manual_query.trim() === q) {
					manual_lookup = res;
				}
				return res;
			})
			.catch((e) => {
				if (manual_query.trim() === q) {
					manual_lookup = { query: q, is_email: q.includes('@'), found: false, error: `${e}` };
				}
				return manual_lookup as StudentLookup;
			})
			.finally(() => {
				lookup_pending = false;
			});
	}

	function apply_suggestion(suggestion: EmailSuggestion) {
		// Swap in the suggested address and vet it like a fresh entry
		debounced_lookup.cancel();
		manual_query = suggestion.email;
		manual_lookup = null;
		lookup(manual_query);
	}

	/// The same student must not appear twice: they'd end up in both the passed
	/// and did-not-pass columns, or be counted twice in the log.
	let student_error: string | null = null;

	/// Index of the student with this email address, or -1 when they're not in
	/// the list yet. Emails are compared case-insensitively.
	function student_index(addr: string, except: number = -1): number {
		const key = addr.trim().toLowerCase();
		return students.findIndex((s, i) => i !== except && s.email.trim().toLowerCase() === key);
	}

	/// Refuse an address that is already listed, reporting why. Returns true
	/// when the address was rejected.
	function reject_duplicate(addr: string): boolean {
		if (student_index(addr) < 0) {
			return false;
		}
		student_error = `${addr} is already in the list.`;
		clear_student_search();
		return true;
	}

	function push_student(addr: string, res: StudentLookup | null) {
		if (reject_duplicate(addr)) {
			return;
		}
		student_error = null;
		students = [
			...students,
			{
				email: addr,
				name: res?.found ? res.name || undefined : undefined,
				membership_status: res?.found ? res.membership_status || undefined : undefined,
				mark: 'pass',
				attendee: false
			}
		];
		clear_student_search();
		all_passed_confirmed = false;
	}

	function add_student() {
		debounced_lookup.cancel();
		const addr = manual_query.trim();
		if (!addr.includes('@') || reject_duplicate(addr)) {
			return;
		}
		student_error = null;
		// Don't add until the email has been vetted against Neon
		if (manual_lookup?.is_email && manual_lookup.query === addr) {
			push_student(addr, manual_lookup);
			return;
		}
		lookup(addr).then((res) => push_student(addr, res));
	}

	$: can_add_manual = manual_query.trim().includes('@');
	/// Whether the last lookup was for an email address; only the address itself
	/// can be added as a student, names must be picked from the suggestions.
	$: lookup_is_email = manual_lookup?.is_email ?? manual_query.trim().includes('@');

	/// A student with no Neon account is usually just a guest, but it can also
	/// be a mistyped address. Spell-check those against Neon and offer the real
	/// account as a one-click fix; anything less similar than a character or two
	/// is left alone (the address may simply not be in Neon).
	const EMAIL_FIX_MIN_SCORE = 90;
	let email_fixes: Record<string, EmailSuggestion> = {};
	let email_fixes_checked: Record<string, boolean> = {};

	/// `students` that still need spell-checking: no Neon account behind them,
	/// and not already looked at.
	$: unchecked_emails = Array.from(
		new Set(
			students
				.filter((s) => s.email && (!s.membership_status || s.membership_status === 'guest'))
				.map((s) => s.email)
				.filter((e) => !email_fixes_checked[e.toLowerCase()])
		)
	);

	/// Offered typo fixes, minus any whose address is already listed - applying
	/// one of those would just duplicate an existing student.
	$: visible_fixes = Object.fromEntries(
		Object.entries(email_fixes).filter(
			([, fix]) => !students.some((s) => s.email.toLowerCase() === fix.email.toLowerCase())
		)
	) as Record<string, EmailSuggestion>;

	$: if (unchecked_emails.length > 0) {
		check_email_fixes(unchecked_emails);
	}

	function check_email_fixes(emails: string[]) {
		for (const email of emails) {
			const key = email.toLowerCase();
			email_fixes_checked[key] = true;
			vet_email(email)
				.then((res: StudentLookup) => {
					const best = (res.suggestions || [])[0];
					if (!best || best.email.toLowerCase() === key) {
						return;
					}
					if ((best.score ?? 0) < EMAIL_FIX_MIN_SCORE) {
						return;
					}
					email_fixes = { ...email_fixes, [key]: best };
				})
				.catch((e) => {
					console.warn('Failed to spell-check student email', e);
				});
		}
	}

	/// Replace a mistyped address with the Neon account it was meant to be, and
	/// vet it again so the row shows the student's real membership status.
	function apply_email_fix(idx: number, fix: EmailSuggestion) {
		if (student_index(fix.email, idx) >= 0) {
			student_error = `${fix.email} is already in the list.`;
			return;
		}
		const previous = students[idx]?.email;
		students = students.map((s, i) =>
			i === idx
				? { ...s, email: fix.email, name: fix.name || s.name, membership_status: undefined }
				: s
		);
		all_passed_confirmed = false;
		if (previous) {
			const { [previous.toLowerCase()]: _, ...rest } = email_fixes;
			email_fixes = rest;
		}
		vet_email(fix.email).then((res: StudentLookup) => {
			if (!res?.found) {
				return;
			}
			students = students.map((s) =>
				s.email === fix.email
					? {
							...s,
							name: res.name || s.name,
							membership_status: res.membership_status || 'guest'
						}
					: s
			);
		});
	}

	function set_mark(idx: number, mark: 'pass' | 'fail') {
		students = students.map((s, i) => (i === idx ? { ...s, mark } : s));
		all_passed_confirmed = false;
	}

	function remove_student(idx: number) {
		students = students.filter((_, i) => i !== idx);
		all_passed_confirmed = false;
	}

	$: filtered_areas = (data?.tool_areas || [])
		.map((area: LogFormToolArea) => {
			const q = tool_query.trim().toLowerCase();
			if (!q) {
				return area;
			}
			// Searching for an area name shows every clearance in that area
			if (area.area.toLowerCase().includes(q)) {
				return area;
			}
			const options = area.options.filter((opt) =>
				`${opt.code} ${opt.name}`.toLowerCase().includes(q)
			);
			return { area: area.area, options };
		})
		.filter((area) => area.options.length > 0);

	/// Hover text explaining what a student's Neon membership status means for
	/// this log, e.g. whether earned clearances will apply to them.
	function membership_help(status: string): string {
		switch (status) {
			case 'active':
				return 'Active Protohaven member with a Neon account. Clearances earned in this class will be applied to their account.';
			case 'inactive':
				return 'Has a Neon account, but their membership is not active. Clearances earned in this class will be applied if they renew.';
			default:
				return "No Neon account found for this email, so clearances earned in this class won't be applied to them unless they create one.";
		}
	}

	/// The descriptive text for a selected feedback rating, e.g. the
	/// "Neither confident nor unconfident" middle of the confidence scale.
	/// The server words every rating; unreachable wording falls back to where
	/// the rating sits on the scale.
	function scale_label(q: LogFormFeedbackQuestion, value: string | undefined): string {
		if (!value || !q.options.length) {
			return '';
		}
		return q.labels?.[value] || `${value} of ${q.options[q.options.length - 1]}`;
	}

	function slug(value: string): string {
		return value.trim().replace(/[^a-zA-Z0-9]+/g, '-');
	}

	function tool_dom_id(opt: { value: string; code: string }): string {
		return 'tool-' + (opt.code || slug(opt.value));
	}

	function toggle_tool(value: string) {
		selected_tools = selected_tools.includes(value)
			? selected_tools.filter((v) => v !== value)
			: [...selected_tools, value];
	}

	function select_area(area: LogFormToolArea, on: boolean) {
		const values = area.options.map((o) => o.value);
		selected_tools = on
			? Array.from(new Set([...selected_tools, ...values]))
			: selected_tools.filter((v) => !values.includes(v));
	}

	/// Whether a draft holds anything worth restoring; a blank form clears the
	/// stored draft rather than leaving an empty one behind
	function draft_has_content(d: LogFormDraft): boolean {
		return Boolean(
			d.class_id ||
			d.class_name ||
			d.students.length ||
			d.selected_tools.length ||
			d.comments ||
			Object.values(d.feedback || {}).some((v) => v)
		);
	}

	function save_draft(d: LogFormDraft) {
		try {
			if (!draft_has_content(d)) {
				localStorage.removeItem(DRAFT_KEY);
				return;
			}
			localStorage.setItem(DRAFT_KEY, JSON.stringify({ ...d, saved: Date.now() }));
		} catch (e) {
			console.warn('Failed to cache the log form draft', e);
		}
	}

	function load_draft(): LogFormDraft | null {
		try {
			const raw = localStorage.getItem(DRAFT_KEY);
			if (!raw) {
				return null;
			}
			const { saved, ...draft } = JSON.parse(raw);
			if (typeof saved === 'number' && Date.now() - saved > DRAFT_MAX_AGE_MS) {
				localStorage.removeItem(DRAFT_KEY);
				return null;
			}
			return draft as LogFormDraft;
		} catch (e) {
			console.warn('Failed to read the cached log form draft', e);
			return null;
		}
	}

	/// Put an unsent log back on screen after a reload. A class picked from the
	/// Classes tab wins over whichever class the draft was for.
	function restore_draft() {
		const draft = load_draft();
		if (!draft || (preselect && draft.class_id !== preselect)) {
			return;
		}
		class_id = draft.class_id || '';
		session_idx = Number(draft.session_idx) || 0;
		class_name = draft.class_name || '';
		date = draft.date || date;
		hours = draft.hours || hours;
		session_type = draft.session_type || session_type;
		volunteer = Boolean(draft.volunteer);
		students = (draft.students || []).filter((s) => s?.email);
		all_passed_confirmed = Boolean(draft.all_passed_confirmed);
		selected_tools = draft.selected_tools || [];
		feedback = draft.feedback || {};
		comments = draft.comments || '';
	}

	// Cache every change, so a reload (or a trip to another tab) doesn't lose a
	// half-filled log
	$: if (draft_ready) {
		save_draft({
			class_id,
			session_idx,
			class_name,
			date,
			hours,
			session_type,
			volunteer,
			students,
			all_passed_confirmed,
			selected_tools,
			feedback,
			comments
		});
	}

	function fetch_data(): Promise<LogFormData> {
		// The class being logged is echoed back in the list when it's outside the
		// usual log window (e.g. opened from the Classes tab), so ask for it
		const wanted = class_id || preselect;
		const url =
			'/instructor/log_form?email=' +
			encodeURIComponent(email) +
			(wanted ? '&schedule_id=' + encodeURIComponent(wanted) : '');
		return get(url).then((result: LogFormData) => {
			data = result;
			const ids = result.classes.map((c) => c.schedule_id);
			if (class_id && ids.includes(class_id)) {
				// An unsent log restored from the browser: keep it as it was
				draft_ready = true;
				return result;
			}
			if (preselect && ids.includes(preselect)) {
				// Opened from a class' Actions menu: fill this log in for it
				class_id = preselect;
				on_class_change();
			} else {
				class_id = '';
				blank_form();
			}
			draft_ready = true;
			return result;
		});
	}

	/// Start over for the next log; a blank form has no draft content, so this
	/// also clears the browser's copy of the submitted one
	function reset_form() {
		class_id = '';
		preselect = null;
		all_passed_confirmed = false;
		feedback = {};
		comments = '';
		clear_student_search();
		blank_form();
	}

	restore_draft();

	onMount(() => {
		promise = fetch_data();
	});

	function build_payload() {
		return {
			schedule_id: class_id && class_id !== OTHER_CLASS ? class_id : null,
			class_name: class_name.trim(),
			date,
			hours: parseFloat(hours),
			session_type,
			volunteer,
			pass_emails: students.filter((s) => s.mark === 'pass').map((s) => s.email),
			fail_emails: students.filter((s) => s.mark === 'fail').map((s) => s.email),
			all_passed_confirmed,
			tools: selected_tools,
			feedback: { ...feedback, comments: comments }
		};
	}

	function submit() {
		submit_error = null;
		if (!class_id) {
			submit_error = 'Please select the class you taught.';
			return;
		}
		if (!class_name.trim()) {
			submit_error = 'Please enter the class name.';
			return;
		}
		if (!date) {
			submit_error = 'Please enter the class date.';
			return;
		}
		if (students.length === 0) {
			// An address typed but not added is the usual reason for this, so
			// point out the button that adds it
			const pending = manual_query.trim();
			submit_error = pending
				? `Please add at least one student. "${pending}" is still in the student box - ` +
					'click the "Add" button to add them to the list.'
				: 'Please add at least one student.';
			return;
		}
		const duplicate = students.find((s, i) => student_index(s.email, i) >= 0);
		if (duplicate) {
			submit_error = `${duplicate.email} is listed more than once. Please remove one of them.`;
			return;
		}
		if (needs_all_passed_confirm && !all_passed_confirmed) {
			all_passed_missing = true;
			submit_error = 'Please confirm that all students passed before submitting.';
			return;
		}
		submitting = true;
		post('/instructor/log_form?email=' + encodeURIComponent(email), build_payload())
			.then((res: { success: boolean; warnings?: string[] }) => {
				const warnings = res.warnings || [];
				toast_msg = {
					color: warnings.length ? 'warning' : 'success',
					title: 'Log submitted',
					msg: warnings.length ? warnings.join(' ') : 'Thanks! Your class log has been submitted.'
				};
				// Warnings (e.g. students with no Neon account, whose clearances
				// won't apply) are worth reading twice, so they stay up longer
				toast_delay = warnings.length ? TOAST_MS * 2 : TOAST_MS;
				// Submitted: start over, which drops the cached draft too
				reset_form();
				// Refresh so the "already logged" markers update
				return fetch_data();
			})
			.catch((e) => {
				submit_error = `${e.message || e}`;
			})
			.finally(() => {
				submitting = false;
			});
	}
</script>

<Card class="my-3">
	<CardHeader>
		<CardTitle>Submit Class Log</CardTitle>
		<CardSubtitle>
			Record hours, student results, and the tool clearances earned by your class.
		</CardSubtitle>
		<p class="text-muted mb-0">
			<small>
				<a href={fallback_url} target="_blank" rel="noreferrer">open the old Google Form instead</a>
			</small>
		</p>
	</CardHeader>
	<CardBody>
		{#await promise}
			<Spinner aria-label="Loading the instructor log form..." />
		{:then}
			{#if data}
				<div class="mb-3">
					<label class="form-label" for="log-class">
						Class <span class="text-danger" aria-hidden="true">*</span>
					</label>
					<select
						id="log-class"
						class="form-select"
						bind:value={class_id}
						on:change={on_class_change}
					>
						<option value="">Select the class you taught...</option>
						{#each data.classes as c}
							<option value={c.schedule_id}>
								{c.name} — {fmt_short_date(c.sessions[0]?.start)}{#if c.sessions.length > 1}
									({c.sessions.length} sessions){/if}{#if c.logged.length}
									✓ logged{/if}
							</option>
						{/each}
						<option value={OTHER_CLASS}>Other / Private Instruction (not listed)</option>
					</select>
					{#if data.classes.length === 0}
						<small class="text-muted">
							No classes are eligible to be logged right now (they must have already run and been
							posted to Eventbrite).
						</small>
					{/if}
				</div>

				{#if selected_class && selected_class.logged.length > 0}
					<Alert color="info">
						This class was already logged on {fmt_short_date(selected_class.logged[0])}
						({fmt_time(selected_class.logged[0])}). Submitting again will add another row to the
						log.
					</Alert>
				{/if}

				{#if selected_class && selected_class.sessions.length > 1}
					<div class="mb-3">
						<label class="form-label" for="log-session">Session</label>
						<select
							id="log-session"
							class="form-select"
							bind:value={session_idx}
							on:change={on_session_change}
						>
							{#each selected_class.sessions as s, i}
								<option value={i}>{fmt_short_date(s.start)} ({s.hours} hrs)</option>
							{/each}
						</select>
					</div>
				{/if}

				<div class="row g-3 mb-3">
					<div class="col-md-6">
						<label class="form-label" for="log-name">
							Class name <span class="text-danger" aria-hidden="true">*</span>
						</label>
						<input
							id="log-name"
							class="form-control"
							aria-required="true"
							bind:value={class_name}
						/>
					</div>
					<div class="col-md-3">
						<label class="form-label" for="log-date">
							Date <span class="text-danger" aria-hidden="true">*</span>
						</label>
						<input
							id="log-date"
							type="date"
							class="form-control"
							aria-required="true"
							bind:value={date}
						/>
					</div>
					<div class="col-md-3">
						<label class="form-label" for="log-hours">
							Hours <span class="text-danger" aria-hidden="true">*</span>
						</label>
						<select id="log-hours" class="form-select" aria-required="true" bind:value={hours}>
							{#each data.hours as h}
								<option value={h}>{h}</option>
							{/each}
						</select>
					</div>
				</div>

				{#if selected_class && selected_class.sessions.length > 1}
					<fieldset class="mb-3">
						<legend class="form-label fs-6">Which session is this?</legend>
						{#each data.session_types as st}
							<div class="form-check">
								<input
									class="form-check-input"
									type="radio"
									name="log-session-type"
									id={'st-' + slug(st)}
									bind:group={session_type}
									value={st}
								/>
								<label class="form-check-label" for={'st-' + slug(st)}>{st}</label>
							</div>
						{/each}
					</fieldset>
				{/if}

				<div class="form-check mb-4">
					<input
						class="form-check-input"
						type="checkbox"
						id="log-volunteer"
						bind:checked={volunteer}
					/>
					<label class="form-check-label" for="log-volunteer">
						Donate my time for this class (unpaid volunteer)
					</label>
				</div>

				<section class="form-section" data-testid="section-students">
					<h3 class="h5">Students</h3>
					<p class="text-muted">
						Everyone from the class roster is listed below and marked as <em>Passed</em> by default. Mark
						anyone who did not pass. Guests without a Neon account are fine, but any clearances earned
						won't apply to them unless they create one later.
					</p>
					<table class="table table-sm align-middle" data-testid="log-students">
						<thead>
							<tr>
								<th>Student</th>
								<th style="width: 15rem;">Result</th>
								<th></th>
							</tr>
						</thead>
						<tbody>
							{#each students as s, i}
								<tr>
									<td>
										{#if s.name}
											{s.name}<br />
										{/if}
										<span class="text-muted">{s.email}</span>
										{#if s.membership_status && s.membership_status !== 'guest'}
											<Badge
												color={s.membership_status === 'active' ? 'success' : 'warning'}
												title={membership_help(s.membership_status)}
											>
												{s.membership_status}
											</Badge>
										{:else}
											<Badge color="secondary" title={membership_help('guest')}>guest</Badge>
										{/if}
										{#if visible_fixes[s.email.toLowerCase()]}
											{@const fix = visible_fixes[s.email.toLowerCase()]}
											<div class="small" data-testid="email-fix">
												<span class="text-warning-emphasis">Did you mean</span>
												<button
													type="button"
													class="btn btn-link btn-sm p-0 align-baseline"
													title="Use this Neon account instead"
													on:click={() => apply_email_fix(i, fix)}
												>
													{fix.email}
												</button>{#if fix.name}<span class="text-muted">({fix.name})</span>{/if}?
											</div>
										{/if}
									</td>
									<td>
										<div class="btn-group btn-group-sm" role="group">
											<button
												type="button"
												class="btn {s.mark === 'pass' ? 'btn-success' : 'btn-outline-success'}"
												aria-pressed={s.mark === 'pass'}
												on:click={() => set_mark(i, 'pass')}>Passed</button
											>
											<button
												type="button"
												class="btn {s.mark === 'fail' ? 'btn-danger' : 'btn-outline-danger'}"
												aria-pressed={s.mark === 'fail'}
												on:click={() => set_mark(i, 'fail')}>Did not pass</button
											>
										</div>
									</td>
									<td>
										{#if !s.attendee}
											<button
												type="button"
												class="btn btn-link btn-sm"
												aria-label={'Remove ' + s.email}
												on:click={() => remove_student(i)}>Remove</button
											>
										{/if}
									</td>
								</tr>
							{/each}
							<tr data-testid="log-student-add">
								<td>
									<input
										id="log-student-search"
										type="text"
										class="form-control form-control-sm"
										placeholder="Add by email or name..."
										aria-label="Add a student by email or name"
										autocomplete="off"
										bind:value={manual_query}
										on:input={on_student_input}
										on:blur={on_student_blur}
										on:keydown={on_student_keydown}
									/>
								</td>
								<td colspan="2">
									<Button
										color="secondary"
										size="sm"
										disabled={!can_add_manual || lookup_pending}
										on:click={add_student}>Add</Button
									>
								</td>
							</tr>
							{#if student_error || manual_lookup}
								<tr>
									<td colspan="3" class="border-top-0 pt-0">
										{#if student_error}
											<small class="d-block text-danger" data-testid="student-error">
												{student_error}
											</small>
										{:else if manual_lookup}
											<small class="d-block">
												{#if manual_lookup.found}
													<span class="text-success">
														Neon account: {manual_lookup.name || manual_lookup.email}
														{manual_lookup.membership_status
															? ` (${manual_lookup.membership_status})`
															: ''}
													</span>
												{:else if manual_lookup.error}
													<span class="text-danger">Lookup failed: {manual_lookup.error}</span>
												{:else if lookup_is_email}
													<span class="text-warning-emphasis">
														No Neon account found for {manual_lookup.query}. Guests are fine, but
														clearances won't apply to them unless they create a Neon account later.
														Double check the spelling.
													</span>
												{:else}
													<span class="text-muted">
														Searching Neon accounts by name. Pick a student below, or type their
														email address.
													</span>
												{/if}
											</small>
											{#if !manual_lookup.found && (manual_lookup.suggestions || []).length > 0}
												<div class="mt-1" data-testid="student-suggestions">
													<small class="text-muted">
														{lookup_is_email ? 'Did you mean:' : 'Matching Neon accounts:'}
													</small>
													<ul class="list-unstyled d-flex flex-column gap-1 mb-0">
														{#each manual_lookup.suggestions || [] as sug}
															<li>
																<button
																	type="button"
																	class="btn btn-link btn-sm p-0 text-start"
																	on:click={() => apply_suggestion(sug)}
																>
																	{#if lookup_is_email}
																		{sug.email}{#if sug.name}<span class="text-muted">
																				({sug.name})</span
																			>{/if}
																	{:else}
																		{sug.name || sug.email}{#if sug.name}<span class="text-muted">
																				({sug.email})</span
																			>{/if}
																	{/if}
																</button>
															</li>
														{/each}
													</ul>
												</div>
											{/if}
										{/if}
									</td>
								</tr>
							{/if}
						</tbody>
					</table>

					{#if needs_all_passed_confirm}
						<div
							class="all-passed-wrap mb-3"
							class:all-passed-missing={all_passed_missing}
							data-testid="all-passed-wrap"
						>
							<div class="form-check">
								<input
									class="form-check-input"
									type="checkbox"
									id="log-all-passed"
									aria-required="true"
									bind:checked={all_passed_confirmed}
								/>
								<label class="form-check-label" for="log-all-passed">
									<span class="text-danger" aria-hidden="true">*</span> Confirm all students passed
									<span class="text-muted small">(required unless someone did not pass)</span>
								</label>
							</div>
						</div>
					{/if}
				</section>

				<section class="form-section" data-testid="section-clearances">
					<h3 class="h5">Tool clearances earned</h3>
					<p class="text-muted">
						Select every clearance this class earned. Clearances are grouped by area; each area has
						<em>Select all</em> / <em>Clear</em> buttons.
					</p>
					<input
						class="form-control mb-2"
						type="search"
						aria-label="Search areas, tools, and clearance codes"
						placeholder="Search areas, tools and codes..."
						bind:value={tool_query}
					/>
					<p class="text-muted small">
						{selected_tools.length} clearance{selected_tools.length === 1 ? '' : 's'} selected
					</p>
					<div class="tool-groups" data-testid="tool-groups">
						{#each filtered_areas as area}
							<div class="tool-group" data-testid={'tool-area-' + area.area}>
								<div class="tool-group-header d-flex align-items-center gap-2">
									<span class="fw-semibold">{area.area}</span>
									<button
										type="button"
										class="btn btn-link btn-sm p-0"
										on:click={() => select_area(area, true)}>Select all</button
									>
									<button
										type="button"
										class="btn btn-link btn-sm p-0"
										on:click={() => select_area(area, false)}>Clear</button
									>
								</div>
								<div class="tool-group-options">
									{#each area.options as opt}
										<div
											class="form-check"
											class:class-tool={class_tools.has(opt.value)}
											data-testid={'tool-' + opt.code}
										>
											<input
												class="form-check-input"
												type="checkbox"
												id={tool_dom_id(opt)}
												checked={selected_tools.includes(opt.value)}
												on:change={() => toggle_tool(opt.value)}
											/>
											<label class="form-check-label" for={tool_dom_id(opt)}>{opt.name}</label>
											{#if class_tools.has(opt.value)}
												<span
													class="class-tool-marker"
													title="This class is scheduled to grant this clearance">class</span
												>
											{/if}
										</div>
									{/each}
								</div>
							</div>
						{:else}
							<Alert color="info">No tool clearances match your search.</Alert>
						{/each}
					</div>
				</section>

				<section class="form-section" data-testid="section-feedback">
					<h3 class="h5">Instructor feedback</h3>
					{#each data.feedback as q}
						<fieldset class="mb-3">
							<legend class="form-label fs-6">{q.prompt}</legend>
							<div class="d-flex align-items-center flex-wrap gap-3">
								{#each q.options as opt}
									{@const opt_id = 'fb-' + slug(q.key + '-' + opt)}
									<div class="form-check">
										<input
											class="form-check-input"
											type="radio"
											name={'fb-' + q.key}
											id={opt_id}
											bind:group={feedback[q.key]}
											value={opt}
										/>
										<label class="form-check-label" for={opt_id}>{opt}</label>
									</div>
								{/each}
								<span class="text-muted small" data-testid={'fb-label-' + q.key}>
									{scale_label(q, feedback[q.key])}
								</span>
							</div>
						</fieldset>
					{/each}
					<div class="mb-3">
						<label class="form-label" for="log-comments"
							>Other comments for the Education Lead</label
						>
						<textarea id="log-comments" class="form-control" rows="3" bind:value={comments}
						></textarea>
					</div>
				</section>

				{#if submit_error}
					<Alert color="danger">
						<div class="fw-semibold">{submit_error}</div>
						<div class="small opacity-75 mt-1" data-testid="bug-report-hint">
							If you think there's a bug, use the
							<a href={fallback_url} target="_blank" rel="noreferrer">old Google Form</a> and
							<a href={DISCORD_HELP_URL} target="_blank" rel="noreferrer"
								>reach out on the #software-bugs-and-feature-requests channel on Discord</a
							> to let us know what went wrong.
						</div>
					</Alert>
				{/if}

				<div class="d-flex align-items-center gap-2">
					<Button color="primary" on:click={submit} disabled={submitting}>
						{#if submitting}
							<Spinner size="sm" aria-label="Submitting..." />
							Submitting...
						{:else}
							Submit Log
						{/if}
					</Button>
					<span class="text-danger small" data-testid="required-note">* required field</span>
				</div>
			{/if}
		{:catch error}
			<FetchError {error} />
			<p class="mt-2">
				You can still use the
				<a href={fallback_url} target="_blank" rel="noreferrer">old Google Form</a>.
			</p>
		{/await}
	</CardBody>
</Card>

<Toast
	class="me-1"
	style="z-index: 10000; position:fixed; bottom: 2vh; right: 2vh;"
	autohide
	delay={toast_delay}
	isOpen={toast_msg !== null}
	on:close={() => (toast_msg = null)}
	aria-live="polite"
	aria-atomic="true"
>
	<ToastHeader icon={toast_msg?.color}>{toast_msg?.title}</ToastHeader>
	<ToastBody>{toast_msg?.msg}</ToastBody>
</Toast>

<style>
	/* A rule and some breathing room above each section (students, clearances,
	   feedback) keeps the long form scannable. */
	.form-section {
		border-top: 1px solid var(--bs-border-color, #dee2e6);
		margin-top: 1.75rem;
		padding-top: 1rem;
	}

	.form-section > h3 {
		border-bottom: 2px solid var(--bs-border-color, #dee2e6);
		margin-bottom: 0.75rem;
		padding-bottom: 0.35rem;
	}

	/* Highlighted in warning yellow when Submit Log was clicked without
	   confirming, so it's obvious which control the error refers to. */
	.all-passed-wrap {
		border-left: 4px solid transparent;
		border-radius: 0.375rem;
		padding: 0.25rem 0.5rem;
	}

	.all-passed-missing {
		background-color: var(--bs-warning-bg-subtle, #fff3cd);
		border-left-color: var(--bs-warning, #ffc107);
	}

	/* Clearances are a long list; keep them in a scrollbox so the rest of the
	   form (feedback, submit) stays reachable. */
	.tool-groups {
		max-height: 22rem;
		overflow-y: auto;
		border: 1px solid var(--bs-border-color, #dee2e6);
		border-radius: 0.375rem;
	}

	/* Sticky group headers with a tinted background separate each area from the
	   clearances below it while scrolling. */
	.tool-group-header {
		position: sticky;
		top: 0;
		z-index: 1;
		padding: 0.35rem 0.75rem;
		background: var(--bs-tertiary-bg, #f8f9fa);
		border-top: 1px solid var(--bs-border-color, #dee2e6);
		border-bottom: 1px solid var(--bs-border-color, #dee2e6);
	}

	.tool-group:first-child .tool-group-header {
		border-top: none;
	}

	.tool-group-options {
		padding: 0.25rem 0.75rem 0.5rem;
	}

	/* Clearances the selected class is scheduled to grant. This is tied to the
	   class, not the checkbox, so it stays visible if one is un-checked. The
	   highlight is painted by a pseudo-element that bleeds into the list's
	   padding, so the checkbox and label keep exactly the same alignment as
	   every other clearance row. */
	.form-check.class-tool {
		position: relative;
		isolation: isolate;
	}

	.form-check.class-tool::before {
		content: '';
		position: absolute;
		inset: 0 -0.75rem;
		z-index: -1;
		border-left: 3px solid var(--bs-primary, #0d6efd);
		background: var(--bs-primary-bg-subtle, #cfe2ff);
	}

	.form-check.class-tool .form-check-label {
		font-weight: 600;
	}

	.class-tool-marker {
		margin-left: 0.4rem;
		padding: 0 0.35rem;
		border-radius: 0.25rem;
		background: var(--bs-primary, #0d6efd);
		color: #fff;
		font-size: 0.7rem;
		line-height: 1.4;
		text-transform: uppercase;
		letter-spacing: 0.03em;
	}
</style>
