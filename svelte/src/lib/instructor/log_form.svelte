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
	import FetchError from '../fetch_error.svelte';
	import type {
		LogFormAttendee,
		LogFormClass,
		EmailSuggestion,
		LogFormData,
		LogFormStudent,
		LogFormToolArea,
		StudentLookup,
		ToastMessage
	} from './types';

	export let email: string;

	/// Session start times are all in shop-local time, so dates must be
	/// formatted in that timezone rather than the browser's.
	const TZ = 'America/New_York';

	let promise: Promise<LogFormData> = Promise.resolve(null) as unknown as Promise<LogFormData>;
	let data: LogFormData | null = null;

	let class_id = '';
	let session_idx = 0;
	let class_name = '';
	let date = '';
	let hours = '';
	let session_type = '';
	let volunteer = false;

	let students: LogFormStudent[] = [];
	let all_passed_confirmed = false;
	let manual_email = '';
	let manual_lookup: StudentLookup | null = null;
	let lookup_pending = false;

	let selected_tools: string[] = [];
	let tool_query = '';

	let feedback: Record<string, string> = {};
	let comments = '';

	let submitting = false;
	let submit_error: string | null = null;
	let toast_msg: ToastMessage | null = null;

	function today_local(): string {
		return new Date().toLocaleDateString('en-CA', { timeZone: TZ });
	}

	function fmt_date(iso: string): string {
		if (!iso) {
			return '';
		}
		return new Date(iso).toLocaleDateString('en-CA', { timeZone: TZ });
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
	$: fallback_url = selected_class?.prefill || data?.fallback_url || '';
	$: needs_all_passed_confirm = students.length > 0 && !students.some((s) => s.mark === 'fail');

	function closest_hour_option(value: number): string {
		if (!data || data.hours.length === 0) {
			return String(value);
		}
		let best = data.hours[0];
		let best_diff = Math.abs(parseFloat(best) - value);
		for (const opt of data.hours) {
			const diff = Math.abs(parseFloat(opt) - value);
			if (diff < best_diff) {
				best = opt;
				best_diff = diff;
			}
		}
		return best;
	}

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

	function select_tools_from_clearances(clearances: string[]) {
		if (!data) {
			return;
		}
		const codes = clearances.map((x) => x.toUpperCase());
		const values: string[] = [];
		for (const area of data.tool_areas) {
			for (const opt of area.options) {
				if (codes.includes((opt.code || '').toUpperCase())) {
					values.push(opt.value);
				}
			}
		}
		selected_tools = values;
	}

	function fetch_attendees(schedule_id: string) {
		students = [];
		all_passed_confirmed = false;
		get('/instructor/log_form/attendees?schedule_id=' + encodeURIComponent(schedule_id))
			.then((attendees: LogFormAttendee[]) => {
				students = (attendees || []).map((a) => ({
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

	function on_class_change() {
		manual_lookup = null;
		manual_email = '';
		// Note: `selected_class` is computed reactively and may not have been
		// updated yet when this runs, so look the class up by ID directly.
		const cls = class_for(class_id);
		if (!cls) {
			class_name = '';
			date = today_local();
			hours = closest_hour_option(1);
			session_type = session_type_default(1, 0);
			volunteer = false;
			selected_tools = [];
			students = [];
			return;
		}
		const c = cls;
		class_name = c.name;
		volunteer = c.volunteer;
		session_idx = c.sessions.length > 0 ? c.sessions.length - 1 : 0;
		apply_session(c, session_idx);
		select_tools_from_clearances(c.clearances || []);
		fetch_attendees(c.schedule_id);
	}

	function on_session_change() {
		if (selected_class) {
			apply_session(selected_class, session_idx);
			// A different session may have a different cohort
			fetch_attendees(selected_class.schedule_id);
		}
	}

	function lookup_student() {
		const addr = manual_email.trim();
		if (!addr) {
			manual_lookup = null;
			return;
		}
		lookup(addr);
	}

	function lookup(addr: string): Promise<StudentLookup> {
		lookup_pending = true;
		return get('/instructor/log_form/student?email=' + encodeURIComponent(addr))
			.then((res: StudentLookup) => {
				manual_lookup = res;
				return res;
			})
			.catch((e) => {
				manual_lookup = { email: addr, found: false, error: `${e}` };
				return manual_lookup;
			})
			.finally(() => {
				lookup_pending = false;
			});
	}

	function apply_suggestion(suggestion: EmailSuggestion) {
		// Swap in the suggested address and vet it like a fresh entry
		manual_email = suggestion.email;
		manual_lookup = null;
		lookup(manual_email);
	}

	function push_student(addr: string, res: StudentLookup | null) {
		students = [
			...students,
			{
				email: addr,
				name: res?.found ? res.name || undefined : undefined,
				membership_status: res?.found ? res.membership_status : undefined,
				mark: 'pass',
				attendee: false
			}
		];
		manual_email = '';
		manual_lookup = null;
		all_passed_confirmed = false;
	}

	function add_student() {
		const addr = manual_email.trim();
		if (!addr) {
			return;
		}
		if (students.some((s) => s.email.toLowerCase() === addr.toLowerCase())) {
			manual_email = '';
			manual_lookup = null;
			return;
		}
		// Don't add until the email has been vetted against Neon
		if (manual_lookup && manual_lookup.email === addr) {
			push_student(addr, manual_lookup);
			return;
		}
		lookup(addr).then((res) => push_student(addr, res));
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
			const options = q
				? area.options.filter((opt) => `${opt.code} ${opt.name}`.toLowerCase().includes(q))
				: area.options;
			return { area: area.area, options };
		})
		.filter((area) => area.options.length > 0);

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

	function area_selected_count(area: { area: string; options: { value: string }[] }): number {
		return area.options.filter((o) => selected_tools.includes(o.value)).length;
	}

	function fetch_data(): Promise<LogFormData> {
		return get('/instructor/log_form?email=' + encodeURIComponent(email)).then(
			(result: LogFormData) => {
				data = result;
				if (!class_id) {
					date = today_local();
					hours = result.hours.includes('1') ? '1' : result.hours[0] || '';
					session_type = result.session_type_defaults?.single || result.session_types[0] || '';
				}
				return result;
			}
		);
	}

	onMount(() => {
		promise = fetch_data();
	});

	function build_payload() {
		return {
			schedule_id: class_id || null,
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
		if (!class_name.trim()) {
			submit_error = 'Please enter the class name.';
			return;
		}
		if (!date) {
			submit_error = 'Please enter the class date.';
			return;
		}
		if (needs_all_passed_confirm && !all_passed_confirmed) {
			submit_error = 'Please confirm that all students passed before submitting.';
			return;
		}
		submitting = true;
		post('/instructor/log_form?email=' + encodeURIComponent(email), build_payload())
			.then((res: { success: boolean; warnings?: string[] }) => {
				toast_msg = {
					color: res.warnings && res.warnings.length ? 'warning' : 'success',
					title: 'Log submitted',
					msg:
						res.warnings && res.warnings.length
							? res.warnings.join(' ')
							: 'Thanks! Your class log has been submitted.'
				};
				// Refresh so the "already logged" markers update
				return fetch_data().then(() => {
					if (class_id) {
						on_class_change();
					}
				});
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
			Record hours, student results, and the tool clearances earned by your class. Submissions go to
			the same log as the Google Form.
		</CardSubtitle>
	</CardHeader>
	<CardBody>
		{#await promise}
			<Spinner aria-label="Loading the instructor log form..." />
		{:then}
			{#if data}
				<p class="text-muted">
					Logging as <strong>{data.instructor.name || data.instructor.email}</strong>
					<small>
						— <a href={fallback_url} target="_blank" rel="noreferrer"
							>open the old Google Form instead</a
						></small
					>
				</p>

				<div class="mb-3">
					<label class="form-label" for="log-class">Class</label>
					<select
						id="log-class"
						class="form-select"
						bind:value={class_id}
						on:change={on_class_change}
					>
						<option value="">Other / Private Instruction (not listed)</option>
						{#each data.classes as c}
							<option value={c.schedule_id}>
								{c.name} — {fmt_short_date(c.sessions[0]?.start)}{#if c.sessions.length > 1}
									({c.sessions.length} sessions){/if}{#if c.logged.length}
									✓ logged{/if}
							</option>
						{/each}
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
						<label class="form-label" for="log-name">Class name</label>
						<input id="log-name" class="form-control" bind:value={class_name} />
					</div>
					<div class="col-md-3">
						<label class="form-label" for="log-date">Date</label>
						<input id="log-date" type="date" class="form-control" bind:value={date} />
					</div>
					<div class="col-md-3">
						<label class="form-label" for="log-hours">Hours</label>
						<select id="log-hours" class="form-select" bind:value={hours}>
							{#each data.hours as h}
								<option value={h}>{h}</option>
							{/each}
						</select>
					</div>
				</div>

				<fieldset class="mb-3">
					<legend class="form-label fs-6">Sessions</legend>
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

				<h3 class="h5">Students</h3>
				<p class="text-muted">
					Everyone from the class roster is listed below and marked as <em>Passed</em> by default. Mark
					anyone who did not pass. Emails are checked against Neon accounts so no one has to be typed
					by hand. Guests without a Neon account are fine, but any clearances earned won't apply to them
					unless they create one later.
				</p>
				{#if students.length === 0}
					<p class="text-muted fst-italic">No students added yet.</p>
				{:else}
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
										{#if s.membership_status}
											<Badge
												color={s.membership_status === 'active'
													? 'success'
													: s.membership_status === 'guest'
														? 'secondary'
														: 'warning'}
											>
												{s.membership_status}
											</Badge>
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
												class="btn {s.mark === 'fail' ? 'btn-warning' : 'btn-outline-warning'}"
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
						</tbody>
					</table>
				{/if}

				<div class="mb-3">
					<label class="form-label" for="log-student-email">Add a student</label>
					<div class="d-flex gap-2">
						<input
							id="log-student-email"
							type="email"
							class="form-control"
							placeholder="student@example.com"
							bind:value={manual_email}
							on:blur={lookup_student}
						/>
						<Button
							color="secondary"
							disabled={!manual_email.trim() || lookup_pending}
							on:click={add_student}>Add</Button
						>
					</div>
					{#if manual_lookup}
						<small class="d-block mt-1">
							{#if manual_lookup.found}
								<span class="text-success">
									Neon account: {manual_lookup.name || manual_lookup.email}
									{manual_lookup.membership_status ? ` (${manual_lookup.membership_status})` : ''}
								</span>
							{:else if manual_lookup.error}
								<span class="text-danger">Lookup failed: {manual_lookup.error}</span>
							{:else}
								<span class="text-warning">
									No Neon account found for {manual_lookup.email}. Guests are fine, but clearances
									won't apply to them unless they create a Neon account later. Double check the
									spelling.
								</span>
							{/if}
						</small>
						{#if !manual_lookup.found && (manual_lookup.suggestions || []).length > 0}
							<div class="mt-1" data-testid="student-suggestions">
								<small class="text-muted">Did you mean:</small>
								<ul class="list-unstyled d-flex flex-column gap-1 mb-0">
									{#each manual_lookup.suggestions || [] as s}
										<li>
											<button
												type="button"
												class="btn btn-link btn-sm p-0 text-start"
												on:click={() => apply_suggestion(s)}
											>
												{s.email}{#if s.name}
													<span class="text-muted"> ({s.name})</span>{/if}
											</button>
										</li>
									{/each}
								</ul>
							</div>
						{/if}
					{/if}
				</div>

				<h3 class="h5 mt-4">Tool clearances earned</h3>
				<p class="text-muted">
					Select every clearance this class earned. Clearances are grouped by area; each area has
					<em>Select all</em> / <em>Clear</em> buttons.
				</p>
				<input
					class="form-control mb-2"
					type="search"
					aria-label="Search tool clearances"
					placeholder="Search tools and codes..."
					bind:value={tool_query}
				/>
				<p class="text-muted small">
					{selected_tools.length} clearance{selected_tools.length === 1 ? '' : 's'} selected
				</p>
				{#each filtered_areas as area}
					<div class="mb-3" data-testid={'tool-area-' + area.area}>
						<div class="d-flex align-items-center gap-2 mb-1">
							<h4 class="h6 mb-0">{area.area}</h4>
							<small class="text-muted">
								{area_selected_count(area)}/{area.options.length}
							</small>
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
						<div class="d-flex flex-wrap gap-3">
							{#each area.options as opt}
								<div class="form-check">
									<input
										class="form-check-input"
										type="checkbox"
										id={tool_dom_id(opt)}
										checked={selected_tools.includes(opt.value)}
										on:change={() => toggle_tool(opt.value)}
									/>
									<label class="form-check-label" for={tool_dom_id(opt)}>
										{opt.code ? `${opt.code}: ${opt.name}` : opt.name}
									</label>
								</div>
							{/each}
						</div>
					</div>
				{:else}
					<Alert color="info">No tool clearances match your search.</Alert>
				{/each}

				<h3 class="h5 mt-4">Instructor feedback</h3>
				{#each data.feedback as q}
					<fieldset class="mb-3">
						<legend class="form-label fs-6">{q.prompt}</legend>
						<div class="d-flex flex-wrap gap-3">
							{#each q.options as opt}
								<div class="form-check">
									<input
										class="form-check-input"
										type="radio"
										name={'fb-' + q.key}
										id={'fb-' + slug(q.key + '-' + opt)}
										bind:group={feedback[q.key]}
										value={opt}
									/>
									<label class="form-check-label" for={'fb-' + slug(q.key + '-' + opt)}>{opt}</label
									>
								</div>
							{/each}
						</div>
						<div class="d-flex justify-content-between text-muted small">
							<span>{q.min_label}</span>
							<span>{q.max_label}</span>
						</div>
					</fieldset>
				{/each}
				<div class="mb-3">
					<label class="form-label" for="log-comments">Other comments for the Education Lead</label>
					<textarea id="log-comments" class="form-control" rows="3" bind:value={comments}
					></textarea>
				</div>

				{#if needs_all_passed_confirm}
					<div class="form-check mb-3">
						<input
							class="form-check-input"
							type="checkbox"
							id="log-all-passed"
							bind:checked={all_passed_confirmed}
						/>
						<label class="form-check-label" for="log-all-passed">
							Confirm all students passed
						</label>
					</div>
				{/if}

				{#if submit_error}
					<Alert color="danger">
						{submit_error}
						<br />
						If this keeps happening, use the
						<a href={fallback_url} target="_blank" rel="noreferrer">old Google Form</a> and let the Education
						Lead know what went wrong.
					</Alert>
				{/if}

				<Button
					color="primary"
					on:click={submit}
					disabled={submitting || (needs_all_passed_confirm && !all_passed_confirmed)}
				>
					{#if submitting}
						<Spinner size="sm" aria-label="Submitting..." />
						Submitting...
					{:else}
						Submit Log
					{/if}
				</Button>
			{/if}
		{:catch error}
			<FetchError {error} />
			<p class="mt-2">
				You can still use the
				<a
					href={data?.fallback_url ||
						'https://docs.google.com/forms/d/e/1FAIpQLScX3HbZJ1-Fm_XPufidvleu6iLWvMCASZ4rc8rPYcwu_G33gg/viewform'}
					target="_blank"
					rel="noreferrer">old Google Form</a
				>.
			</p>
		{/await}
	</CardBody>
</Card>

<Toast
	class="me-1"
	style="z-index: 10000; position:fixed; bottom: 2vh; right: 2vh;"
	autohide
	isOpen={toast_msg !== null}
	on:close={() => (toast_msg = null)}
	aria-live="polite"
	aria-atomic="true"
>
	<ToastHeader icon={toast_msg?.color}>{toast_msg?.title}</ToastHeader>
	<ToastBody>{toast_msg?.msg}</ToastBody>
</Toast>
