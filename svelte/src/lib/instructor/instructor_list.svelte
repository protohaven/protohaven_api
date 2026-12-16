<script type="typescript" lang="ts">
	import {
		Alert,
		Table,
		Button,
		Card,
		CardHeader,
		Badge,
		CardTitle,
		CardSubtitle,
		CardBody,
		Input,
		Spinner,
		Toast,
		ToastBody,
		ToastHeader,
		ListGroup,
		ListGroupItem
	} from '@sveltestrap/sveltestrap';
	import { post } from '$lib/api.ts';
	import type {
		SearchResult,
		ToastMessage,
		InstructorListData,
		InstructorCapability
	} from './types';

	// Utility functions
	function debounce<A extends unknown[]>(
		func: (...args: A) => void,
		wait: number
	): (...args: A) => void {
		let timeout: ReturnType<typeof setTimeout> | null = null;

		return (...args: A) => {
			if (timeout) {
				clearTimeout(timeout);
			}
			timeout = setTimeout(() => {
				func(...args);
			}, wait);
		};
	}

	function handleApiError(error: unknown, context: string): ToastMessage {
		console.error(`${context}:`, error);
		return {
			color: 'danger',
			msg: `Failed to ${context}. Please try again.`,
			title: 'Error'
		};
	}

	// Component props
	export let visible: boolean;
	export let admin: boolean;
	export let data: InstructorListData | null = null;
	export let onEnrollmentChanged: () => void;

	// State
	let new_instructor: { neon_id: string | null; name: string; email: string } = {
		neon_id: null,
		name: '',
		email: ''
	};
	let toast_msg: ToastMessage | null = null;
	let search_term = '';
	let search_results: SearchResult[] = [];
	let searching = false;
	let show_create_account = false;
	let enrolling = false;

	let capabilities: InstructorCapability[] = [];
	let enrollment_map: Record<string, string> = {};
	let without_capabilities: string[] = [];
	let without_enrollment: InstructorCapability[] = [];
	let instructor_name_filter = '';
	let private_instruction_filter = '';
	let private_instruction_options: string[] = [];
	let visible_capabilities: InstructorCapability[] = [];
	let editing_notes_for: string | null = null;
	let notes_draft = '';
	let saving_notes = false;

	// Debounced search function
	const debouncedSearch = debounce(() => {
		new_instructor = { neon_id: null, name: '', email: '' };
		if (!search_term.trim()) {
			search_results = [];
			return;
		}

		searching = true;
		post(`/neon_lookup?search=${encodeURIComponent(search_term)}`, {})
			.then((results: SearchResult[]) => {
				search_results = results;
				search_results.push({ name: '+ Create New', email: 'Neon CRM', neon_id: '' });
				return search_results;
			})
			.catch((err) => {
				console.error('Search failed:', err);
				search_results = [];
				toast_msg = handleApiError(err, 'search Neon accounts');
				return search_results;
			})
			.finally(() => {
				searching = false;
			});
	}, 300);

	// Functions
	// Process data when it becomes available
	$: if (data) {
		const next_capabilities = data.capabilities || [];
		const next_enrollment_map = data.enrollment_map || {};
		capabilities = next_capabilities;
		enrollment_map = next_enrollment_map;
		console.log(next_enrollment_map);

		const cap_neon_ids = new Set(next_capabilities.map((c) => c.neon_id));
		const enrolled_neon_ids = new Set(Object.keys(next_enrollment_map));
		without_capabilities = Array.from(enrolled_neon_ids).filter((nid) => !cap_neon_ids.has(nid));
		without_enrollment = next_capabilities.filter(
			(c) => !c.neon_id || !next_enrollment_map[c.neon_id]
		);
	}

	$: {
		const names = new Set<string>();
		for (const inst of capabilities) {
			for (const name of inst.private_instruction_names || []) {
				names.add(name);
			}
		}
		private_instruction_options = Array.from(names).sort((a, b) =>
			a.toLowerCase().localeCompare(b.toLowerCase())
		);
		if (
			private_instruction_filter &&
			!private_instruction_options.includes(private_instruction_filter)
		) {
			private_instruction_filter = '';
		}

		const name_filter = instructor_name_filter.trim().toLowerCase();
		visible_capabilities = capabilities
			.filter(
				(inst) =>
					!private_instruction_filter ||
					(inst.private_instruction_names || []).includes(private_instruction_filter)
			)
			.filter((inst) => !name_filter || inst.name.toLowerCase().includes(name_filter))
			.sort((a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase()));
	}

	function clear_filters() {
		instructor_name_filter = '';
		private_instruction_filter = '';
	}

	function search_neon_accounts() {
		debouncedSearch();
	}

	// Reactive search term
	function on_search_term_edit(e: KeyboardEvent) {
		console.log(e);
		if (search_term !== `${new_instructor.name} (${new_instructor.email})`) {
			search_neon_accounts();
		} else {
			search_results = [];
			new_instructor.neon_id = null;
			new_instructor.name = '';
			new_instructor.email = '';
		}
	}

	function is_enrolled(neon_id: string | null): boolean {
		return Boolean(neon_id && enrollment_map[neon_id]);
	}

	function set_enrollment(enroll: boolean) {
		// If we're trying to enroll but haven't selected a Neon account from search,
		// and we're not in create account mode, we can't proceed
		if (enroll && !new_instructor.neon_id && !show_create_account) {
			toast_msg = {
				color: 'warning',
				msg: 'Please select a Neon account from search results or create a new account',
				title: 'No account selected'
			};
			return;
		}

		enrolling = true;

		const payload: {
			neon_id: string | null;
			name: string;
			email: string;
			enroll: boolean;
			create_account?: boolean;
		} = {
			...new_instructor,
			enroll
		};

		// If we're creating a new account, include name and email
		if (show_create_account && enroll) {
			payload.create_account = true;
		}

		post('/instructor/enroll', payload)
			.then(() => {
				toast_msg = {
					color: 'success',
					msg: `${payload.name} successfully ${enroll ? 'enrolled' : 'disenrolled'} as instructor.`,
					title: 'Enrollment changed'
				};

				// Reset form
				search_term = '';
				search_results = [];
				if (show_create_account) {
					show_create_account = false;
					new_instructor.name = '';
					new_instructor.email = '';
				}
				new_instructor.neon_id = null;

				// Refresh the list
				onEnrollmentChanged();
			})
			.catch((error) => {
				toast_msg = handleApiError(error, 'change enrollment');
			})
			.finally(() => {
				enrolling = false;
			});
	}
	function start_edit_notes(inst: InstructorCapability) {
		editing_notes_for = inst.id;
		notes_draft = inst.notes || '';
	}

	function cancel_edit_notes() {
		editing_notes_for = null;
		notes_draft = '';
	}

	function save_notes(inst: InstructorCapability) {
		saving_notes = true;
		post('/instructor/notes', {
			id: inst.id,
			notes: notes_draft
		})
			.then(() => {
				capabilities = capabilities.map((c) =>
					c.id === inst.id ? { ...c, notes: notes_draft } : c
				);
				editing_notes_for = null;
				toast_msg = {
					color: 'success',
					msg: `Notes updated for ${inst.name}.`,
					title: 'Notes saved'
				};
			})
			.catch((error) => {
				toast_msg = handleApiError(error, 'save instructor notes');
			})
			.finally(() => {
				saving_notes = false;
			});
	}
</script>

{#if visible}
	<Card>
		<CardHeader>
			<CardTitle>Instructor Roster</CardTitle>
			<CardSubtitle>Current info on all instructors</CardSubtitle>
		</CardHeader>
		<CardBody>
			<div class="d-flex">
				{#if enrolling}
					<Spinner size="sm" class="me-2" aria-label="Processing enrollment..." />
				{/if}

				{#if admin}
					{#if !show_create_account}
						<div class="mx-1 position-relative">
							<div class="d-flex align-items-center">
								<div data-help="this div needed for on:keydown">
									<Input
										class="me-1"
										type="text"
										bind:value={search_term}
										on:keydown={on_search_term_edit}
										placeholder="Search by name or email"
										disabled={enrolling}
										aria-label="Search Neon accounts by name or email"
										aria-describedby="search-help"
									/>
								</div>
								{#if searching}
									<Spinner size="sm" class="me-1" aria-label="Searching..." />
								{/if}
							</div>

							<div id="search-help" class="visually-hidden">
								Search for Neon accounts by name or email. Results will appear below.
							</div>

							{#if search_results.length > 0}
								<div
									class="position-absolute bg-white border rounded shadow mt-1"
									style="z-index: 1000; width: 100%; max-height: 300px; overflow-y: auto;"
									role="listbox"
									aria-label="Search results"
									aria-expanded="true"
								>
									<ListGroup flush>
										{#each search_results as result}
											<ListGroupItem
												tag="button"
												action
												on:click={() => {
													if (result.name === '+ Create New') {
														show_create_account = true;
														search_results = [];
														return;
													}
													new_instructor.neon_id = result.neon_id;
													new_instructor.name = result.name;
													new_instructor.email = result.email;
													search_term = `${new_instructor.name} (${new_instructor.email})`; // For visibility
													search_results = [];
												}}
												class="text-start"
												role="option"
												aria-selected={new_instructor.neon_id === result.neon_id}
											>
												{result.name} ({result.email})
											</ListGroupItem>
										{/each}
									</ListGroup>
								</div>
							{/if}
						</div>
					{:else}
						<div class="mx-1 d-flex align-items-center">
							<Input
								class="me-1"
								type="text"
								bind:value={new_instructor.name}
								placeholder="Full name"
								disabled={enrolling}
								aria-label="Full name for new account"
							/>
							<Input
								class="me-1"
								type="email"
								bind:value={new_instructor.email}
								placeholder="Email address"
								disabled={enrolling}
								aria-label="Email address for new account"
							/>
							<Button
								color="secondary"
								size="sm"
								on:click={() => {
									show_create_account = false;
									new_instructor.name = '';
									new_instructor.email = '';
									search_term = '';
									search_results = [];
								}}
								disabled={enrolling}
								aria-label="Cancel new account creation"
							>
								Cancel
							</Button>
						</div>
					{/if}

					<Button
						class="mx-1"
						size="sm"
						on:click={() => set_enrollment(true)}
						disabled={enrolling ||
							is_enrolled(new_instructor.neon_id) ||
							!new_instructor.name ||
							!new_instructor.email}
						aria-label={show_create_account
							? 'Create and enroll new account'
							: 'Enroll selected account'}
					>
						{#if show_create_account}
							Create & Enroll
						{:else}
							Enroll
						{/if}
					</Button>
					<Button
						class="mx-1"
						size="sm"
						on:click={() => set_enrollment(false)}
						disabled={enrolling ||
							(new_instructor.neon_id && !is_enrolled(new_instructor.neon_id)) ||
							!new_instructor.neon_id}
						aria-label="Disenroll selected account"
					>
						Disenroll
					</Button>
				{/if}
			</div>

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
			{#if without_enrollment.length > 0}
				<Alert color="danger">
					The following people have Instructor Capabilities in Airtable but are not enrolled as
					instructors in Neon CRM:
					<ul>
						{#each without_enrollment as inst}
							<li>
								{#if inst.neon_id}
									<a
										href={'https://protohaven.app.neoncrm.com/admin/accounts/' + inst.neon_id}
										target="_blank">{inst.name}</a
									>
								{:else}
									{inst.name}
								{/if}
							</li>
						{/each}
					</ul>
					<p>
						They are missing the <strong>Instructor</strong> API Server Role custom field setting in Neon
						CRM. Add that role in Neon CRM using the "Enroll" button above, or remove their Instructor
						Capabilities in Airtable if this is a mistake.
					</p>
				</Alert>
			{/if}
			{#if without_capabilities.length > 0}
				<Alert color="warning"
					>The following people are enrolled as instructors in Neon CRM but they have no
					capabilities in airtable:
					<ul>
						{#each without_capabilities as nid}
							<li>
								<a href={'https://protohaven.app.neoncrm.com/admin/accounts/' + nid} target="_blank"
									>{enrollment_map[nid]}</a
								>
							</li>
						{/each}
					</ul>
					<p>
						To enable class scheduling and reminders, they must also be added to <a
							href="https://airtable.com/applultHGJxHNg69H/tbltv8tpiCqUnLTp4/viwqTK2puFGyz0RhI"
							>Instructor Capabilities</a
						>. If this is a mistake, disenroll them using the search box above.
					</p>
				</Alert>
			{/if}
			<h3>Capabilities</h3>
			<div class="my-3">
				<p>
					Instructor data is fetched from <a
						href="https://airtable.com/applultHGJxHNg69H/tbltv8tpiCqUnLTp4/viwqTK2puFGyz0RhI"
						target="_blank">Airtable</a
					>. Contact the Software Dev team via Discord if you need to make a change to anything
					listed here.
				</p>
			</div>

			<div class="row g-2 my-3 align-items-end">
				<div class="col-12 col-md-6 col-xl-5">
					<label class="form-label" for="instructor-name-filter">Instructor name</label>
					<Input
						id="instructor-name-filter"
						type="text"
						placeholder="Start typing a name..."
						bind:value={instructor_name_filter}
						aria-label="Filter by instructor name"
					/>
				</div>
				<div class="col-12 col-md-6 col-xl-4">
					<label class="form-label" for="private-instruction-filter"
						>Private instruction capability</label
					>
					<Input
						id="private-instruction-filter"
						type="select"
						bind:value={private_instruction_filter}
						aria-label="Filter by private instruction clearance"
					>
						<option value="">All capabilities</option>
						{#each private_instruction_options as name}
							<option value={name}>{name}</option>
						{/each}
					</Input>
				</div>
				{#if instructor_name_filter || private_instruction_filter}
					<div class="col-12 col-md-auto">
						<Button color="outline-secondary" size="sm" on:click={clear_filters}
							>Clear filters</Button
						>
					</div>
				{/if}
			</div>

			<Table striped hover class="instructor-roster-table mt-2">
				<thead>
					<tr>
						<th class="inst-name-col">Name</th>
						<th class="inst-email-col">Email</th>
						<th class="inst-enrolled-col">Enrolled</th>
						<th class="inst-active-col">Active</th>
						<th class="inst-paperwork-col">Paperwork</th>
						<th class="inst-classes-col">Classes</th>
						<th class="inst-private-col">Private Instruction</th>
						<th class="inst-notes-col">Notes</th>
						<th class="inst-actions-col">Actions</th>
					</tr>
				</thead>
				<tbody>
					{#if visible_capabilities.length === 0}
						<tr>
							<td colspan="9" class="inst-empty-cell text-muted"
								>No instructors match the current filters.</td
							>
						</tr>
					{/if}
					{#each visible_capabilities as inst}
						<tr class:table-warning={!is_enrolled(inst.neon_id)}>
							<td class="inst-name-cell" data-label="Name">
								{inst.name}
							</td>
							<td class="inst-email-cell" data-label="Email">{inst.email}</td>
							<td class="inst-enrolled-cell" data-label="Enrolled">
								{#if is_enrolled(inst.neon_id)}
									<Badge color="success">Yes</Badge>
								{:else}
									<Badge color="danger">No</Badge>
								{/if}
							</td>
							<td class="inst-active-cell" data-label="Active">
								{#if inst.active}
									<Badge color="success">Active</Badge>
								{:else}
									<Badge color="secondary">Inactive</Badge>
								{/if}
							</td>
							<td class="inst-paperwork-cell" data-label="Paperwork">
								<div class="d-flex flex-wrap gap-1">
									{#if !inst.w9}
										<Badge color="warning">No W9</Badge>
									{/if}
									{#if !inst.direct_deposit}
										<Badge color="warning">No DD</Badge>
									{/if}
									{#if !inst.bio || !inst.profile_pic}
										<Badge color="warning">No pic/bio</Badge>
									{/if}
									{#if inst.w9 && inst.direct_deposit && inst.bio && inst.profile_pic}
										<span class="text-muted">—</span>
									{/if}
								</div>
							</td>
							<td class="inst-classes-cell" data-label="Classes">
								{#if Object.keys(inst.classes).length > 0}
									<div class="d-flex flex-wrap gap-1">
										{#each Object.entries(inst.classes) as [, name]}
											<Badge color="primary" pill>{name}</Badge>
										{/each}
									</div>
								{:else}
									<span class="text-muted">—</span>
								{/if}
							</td>
							<td class="inst-private-cell" data-label="Private Instruction">
								{#if (inst.private_instruction_names || []).length > 0}
									<div class="d-flex flex-wrap gap-1">
										{#each inst.private_instruction_names || [] as name}
											<Badge color="info" pill>{name}</Badge>
										{/each}
									</div>
								{:else}
									<span class="text-muted">—</span>
								{/if}
							</td>
							<td class="inst-notes-cell" data-label="Notes">
								{#if editing_notes_for === inst.id}
									<div class="d-flex flex-column">
										<Input
											type="textarea"
											bind:value={notes_draft}
											disabled={saving_notes}
											aria-label={`Edit notes for ${inst.name}`}
										/>
										<div class="d-flex mt-1">
											<Button
												color="primary"
												size="sm"
												on:click={() => save_notes(inst)}
												disabled={saving_notes}
												aria-label={`Save notes for ${inst.name}`}
											>
												Save
											</Button>
											<Button
												color="secondary"
												size="sm"
												on:click={cancel_edit_notes}
												disabled={saving_notes}
												class="ms-1"
												aria-label={`Cancel editing notes for ${inst.name}`}
											>
												Cancel
											</Button>
										</div>
									</div>
								{:else}
									<div class="instructor-notes-text">{inst.notes || '—'}</div>
									{#if admin}
										<Button
											color="link"
											size="sm"
											on:click={() => start_edit_notes(inst)}
											disabled={saving_notes}
											aria-label={`Edit notes for ${inst.name}`}
										>
											Edit
										</Button>
									{/if}
								{/if}
							</td>
							<td class="inst-actions-cell" data-label="Actions">
								<div class="d-grid gap-1">
									<a
										href={'/instructor?email=' + encodeURIComponent(inst.email)}
										target="_blank"
										class="btn btn-sm btn-primary"
									>
										View Page
									</a>
									<a
										href={'https://protohaven.app.neoncrm.com/admin/accounts/' + inst.neon_id}
										class="btn btn-sm btn-outline-primary">Neon CRM</a
									>
								</div>
							</td>
						</tr>
					{/each}
				</tbody>
			</Table>
		</CardBody>
	</Card>
{/if}

<style>
	:global(.instructor-roster-table) {
		width: 100%;
		table-layout: fixed;
	}

	:global(.instructor-roster-table th),
	:global(.instructor-roster-table td) {
		overflow-wrap: anywhere;
	}

	:global(.instructor-roster-table .badge) {
		white-space: normal;
		text-align: left;
	}

	:global(.instructor-roster-table .inst-actions-cell .btn) {
		white-space: normal;
	}

	:global(.instructor-roster-table .instructor-notes-text) {
		white-space: pre-wrap;
		overflow-wrap: anywhere;
	}

	:global(.instructor-roster-table .inst-name-col) {
		width: 12%;
	}

	:global(.instructor-roster-table .inst-email-col) {
		width: 15%;
	}

	:global(.instructor-roster-table .inst-enrolled-col) {
		width: 8%;
	}

	:global(.instructor-roster-table .inst-active-col) {
		width: 7%;
	}

	:global(.instructor-roster-table .inst-paperwork-col) {
		width: 12%;
	}

	:global(.instructor-roster-table .inst-classes-col) {
		width: 11%;
	}

	:global(.instructor-roster-table .inst-private-col) {
		width: 12%;
	}

	:global(.instructor-roster-table .inst-notes-col) {
		width: 11%;
	}

	:global(.instructor-roster-table .inst-actions-col) {
		width: 12%;
	}

	@media (max-width: 767.98px) {
		:global(.instructor-roster-table) {
			table-layout: auto;
		}

		:global(.instructor-roster-table thead) {
			position: absolute;
			width: 1px;
			height: 1px;
			padding: 0;
			margin: -1px;
			overflow: hidden;
			clip: rect(0, 0, 0, 0);
			white-space: nowrap;
			border: 0;
		}

		:global(.instructor-roster-table tbody),
		:global(.instructor-roster-table tr),
		:global(.instructor-roster-table td) {
			display: block;
			width: 100%;
		}

		:global(.instructor-roster-table tbody tr) {
			border: 1px solid var(--bs-border-color);
			border-radius: var(--bs-border-radius);
			margin-bottom: 1rem;
			padding: 0.75rem;
		}

		:global(.instructor-roster-table tbody td) {
			border: 0;
			padding: 0.5rem 0;
			white-space: normal;
		}

		:global(.instructor-roster-table tbody td::before) {
			content: attr(data-label);
			display: block;
			margin-bottom: 0.25rem;
			color: var(--bs-secondary-color);
			font-size: 0.875rem;
			font-weight: 600;
		}
	}
</style>
