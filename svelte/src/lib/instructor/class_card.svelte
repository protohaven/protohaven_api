<script lang="ts">
	import {
		Tooltip,
		Button,
		Card,
		CardHeader,
		CardTitle,
		CardSubtitle,
		CardText,
		CardFooter,
		CardBody,
		Spinner,
		Dropdown,
		DropdownMenu,
		DropdownItem,
		DropdownToggle,
		Alert
	} from '@sveltestrap/sveltestrap';
	import { onDestroy } from 'svelte';
	import { get, post } from '$lib/api.ts';
	import FetchError from '../fetch_error.svelte';

	interface ClassData {
		event_id?: string | null;
		name: string;
		rejected?: boolean;
		sessions: Array<[string, string]>;
		capacity?: number;
		supply_state?: string;
		volunteer?: boolean;
		confirmed?: string;
		clearances: string[];
		schedule_id?: string;
		prefill?: string;
	}

	interface Attendee {
		name: string;
		email: string;
		registration_status?: string;
		registration_date?: string;
		membership_status?: 'guest' | 'active' | 'inactive';
		roles?: string[];
	}

	interface EventState {
		publishEvent?: boolean;
		archived?: boolean;
	}

	export let schedule_id: string;
	export let submissions: Record<string, string[]> | Error | null = null;

	export let c_init: ClassData;
	let meta_promise: Promise<ClassData> = Promise.resolve(c_init);

	let attendees: Attendee[] = [];
	let copied = false;
	let copy_timer: ReturnType<typeof setTimeout> | null = null;

	onDestroy(() => {
		if (copy_timer) {
			clearTimeout(copy_timer);
		}
	});

	function fetch_event_state(data: ClassData): Promise<EventState> | null {
		if (data.event_id) {
			console.log('Fetching state for', data.event_id);
			return get('/instructor/class/neon_state?id=' + encodeURIComponent(data.event_id)).then(
				(data) => {
					return data;
				}
			);
		}
		return null;
	}

	// Get submission timestamps for this class
	function getSubmissionTimestamps(classData: ClassData): string[] {
		if (!submissions || submissions instanceof Error) return [];
		if (!classData.event_id || !(classData.event_id in submissions)) {
			console.log('No submission for', classData.event_id);
			return [];
		}
		return submissions[classData.event_id];
	}

	function fetch_attendees(data: ClassData): Promise<Attendee[]> | Attendee[] {
		if (data.event_id) {
			console.log('Fetching attendees for', data.event_id);
			return get('/instructor/class/attendees?id=' + encodeURIComponent(data.event_id)).then(
				(data) => {
					attendees = data;
					return data;
				}
			);
		}
		return [];
	}
	let promise: Promise<Attendee[]> = meta_promise.then(fetch_attendees);
	let event_state_promise: Promise<EventState | null> = meta_promise.then(fetch_event_state);

	function refresh(event_id: string | null | undefined): Promise<Attendee[]> {
		if (event_id) {
			promise = get('/instructor/class/attendees?id=' + encodeURIComponent(event_id));
		}
		return promise;
	}

	function confirm(pub: boolean) {
		meta_promise = post('/instructor/class/update', { eid: schedule_id, pub });
		promise = meta_promise.then(fetch_attendees);
		event_state_promise = meta_promise.then(fetch_event_state);
	}

	function submit_log(url: string | undefined) {
		let attendees_for_log: string[] = [];
		for (const d of attendees) {
			attendees_for_log.push(`${d.name} (${d.email})`);
		}
		console.log('Attendees:', attendees_for_log);
		url = (url ?? '').replace('ATTENDEE_NAMES', encodeURIComponent(attendees_for_log.join(', ')));
		console.log('Opening log url', url);
		window.open(url, '_blank');
	}

	function supply(ok: boolean) {
		meta_promise = post('/instructor/class/supply_req', { eid: schedule_id, missing: !ok });
		promise = meta_promise.then(fetch_attendees);
		event_state_promise = meta_promise.then(fetch_event_state);
	}

	function membership_status_title(status?: 'guest' | 'active' | 'inactive'): string {
		if (status === 'active') {
			return 'Active or future Neon membership on file';
		}
		if (status === 'inactive') {
			return 'Neon account found, but membership is not active';
		}
		return 'No Neon membership data found';
	}

	function volunteer(v: boolean) {
		meta_promise = post('/instructor/class/volunteer', { eid: schedule_id, volunteer: v });
		promise = meta_promise.then(fetch_attendees);
		event_state_promise = meta_promise.then(fetch_event_state);
	}

	function cancel(class_id: string | undefined) {
		// Note: class_id here is the scheduled class ID
		meta_promise = post('/instructor/class/cancel', { class_id });
		promise = meta_promise.then(fetch_attendees);
		event_state_promise = meta_promise.then(fetch_event_state);
	}

	function eventbrite_url(event_id: string | null | undefined): string | null {
		if (!event_id) {
			return null;
		}
		return `https://www.eventbrite.com/e/${event_id}/`;
	}

	async function copy_link(event_id: string | null | undefined) {
		const url = eventbrite_url(event_id);
		if (!url) {
			return;
		}

		try {
			await navigator.clipboard.writeText(url);
		} catch (err) {
			console.warn('Failed to copy class link:', err);
			window.prompt('Copy this link to share your class:', url);
			return;
		}

		copied = true;
		if (copy_timer) {
			clearTimeout(copy_timer);
		}
		copy_timer = setTimeout(() => {
			copied = false;
			copy_timer = null;
		}, 2000);
	}
</script>

{#await meta_promise}
	<Spinner />
{:then c}
	<Card class="my-3">
		<CardHeader style={c.event_id ? 'background-color: rgb(230, 225, 249)' : ''}>
			<CardTitle id={schedule_id}>
				{#if c.event_id}
					<i class="bi bi-calendar-check"></i>
				{:else}
					<a href="https://protohaven.org/wiki/instructors#scheduling" target="_blank"
						><i class="bi bi-question-circle"></i></a
					> PROPOSED:
				{/if}
				{c.name}
				{#if getSubmissionTimestamps(c).length > 0}
					<span class="badge bg-success ms-2" title="Log submitted">
						<i class="bi bi-check-circle"></i> Logged
						{#if getSubmissionTimestamps(c).length > 1}
							({getSubmissionTimestamps(c).length}x)
						{/if}
					</span>
				{:else if c.event_id}
					<span class="badge bg-warning ms-2" title="No log submitted yet">
						<i class="bi bi-exclamation-circle"></i> Not Yet Logged
					</span>
				{/if}
			</CardTitle>
			{#if !c.event_id}
				<Tooltip target={schedule_id} placement="right">
					Proposed classes are not guaranteed to run; they aren't yet available for people to
					register on Eventbrite. Click the ? icon for more details.
				</Tooltip>
			{/if}
		</CardHeader>
		<CardBody>
			{#await event_state_promise}
				<Spinner />
			{:then p}
				{#if p && (!p.publishEvent || p.archived)}
					<Alert color="warning">This class has been canceled.</Alert>
				{/if}
			{:catch error}
				<Alert color="warning" class="mx-3"
					>Error fetching state from Eventbrite: {error.message.substr(0, 128)}</Alert
				>
			{/await}

			{#if c.rejected}
				<Alert color="warning" class="mx-3"
					>This card will disappear upon refreshing the page.</Alert
				>
			{/if}

			<CardSubtitle>Dates:</CardSubtitle>
			<CardText>
				<ul>
					{#each c.sessions as ss}
						<li>
							{new Date(ss[0]).toLocaleString('en-US', { timeZone: 'America/New_York' })} -
							{new Date(ss[1]).toLocaleString('en-US', { timeZone: 'America/New_York' })}
						</li>
					{/each}
				</ul>
			</CardText>

			{#await promise}
				<Spinner />
			{:then p}
				<CardSubtitle>Attendees:</CardSubtitle>
				<CardText>
					{#if p.length == 0}
						None
					{:else}
						<ul class="attendees">
							{#each p as a}
								<li>
									{#if a.registration_status !== 'SUCCEEDED'}
										<strong>{a.registration_status}</strong> -
									{/if}
									{a.name} ({a.email})
									{#if a.membership_status}
										<span
											title={membership_status_title(a.membership_status)}
											class="badge ms-2 {a.membership_status === 'active'
												? 'bg-success'
												: a.membership_status === 'inactive'
													? 'bg-warning'
													: 'bg-info'}">{a.membership_status}</span
										>
									{/if}
									{#if a.roles && a.roles.length > 0}
										<span class="ms-2">Roles: {a.roles.join(', ')}</span>
									{/if}
									{#if a.registration_date}
										registered {a.registration_date}
									{/if}
								</li>
							{/each}
						</ul>
					{/if}
				</CardText>
			{:catch error}
				Error: {error.message}
			{/await}

			<CardSubtitle>Details:</CardSubtitle>
			<CardText>
				<ul>
					<li># Seats: {c.capacity}</li>
					<li>
						{c.supply_state}
						{#if c.supply_state == 'Supplies Requested'}
							<strong
								>- remember to file <a
									href="https://form.asana.com/?k=syF2O04JfU-Z82q6NcEJKg&d=1199692158232291"
									target="_blank">purchase requests</a
								></strong
							>
						{/if}
					</li>
					<li>
						Instruction: {#if c.volunteer}Volunteer (no pay){:else}Paid{/if}
					</li>
					{#if c.confirmed}
						<li>
							Proposed {new Date(c.confirmed).toLocaleString('en-US', {
								timeZone: 'America/New_York'
							})}
						</li>
					{/if}
				</ul>

				{#if c.event_id}
					<div>Log submissions:</div>
					<ul>
						{#if getSubmissionTimestamps(c).length > 0}
							{#each getSubmissionTimestamps(c) as timestamp}
								<li>
									Submitted: {new Date(timestamp).toLocaleString('en-US', {
										timeZone: 'America/New_York'
									})}
								</li>
							{/each}
						{:else if submissions instanceof Error}
							<Alert color="warning">{submissions}</Alert>
						{:else}
							<li><em>No log submissions yet</em></li>
						{/if}
					</ul>
				{/if}

				{#if c.clearances.length > 0}
					<div>Clearances earned:</div>
					<ul>
						{#each c.clearances as clr}
							<li>{clr}</li>
						{/each}
					</ul>
				{:else}
					No clearances earned
				{/if}
			</CardText>
		</CardBody>
		<CardFooter class="d-flex align-items-center">
			{#if c.event_id}
				<Button
					color="link"
					class="px-0 me-auto"
					on:click={() => copy_link(c.event_id)}
					title="Copy the Eventbrite link for this class"
				>
					<i class="bi bi-link-45deg"></i>
					{copied ? 'Link copied!' : 'Copy link'}
				</Button>
			{/if}
			<Dropdown autoClose={true}>
				<DropdownToggle caret>Actions</DropdownToggle>
				<DropdownMenu>
					<DropdownItem on:click={() => refresh(c.event_id)}>Refresh Attendees</DropdownItem>

					{#if c.supply_state != 'Supplies Requested'}
						<DropdownItem on:click={() => supply(false)}>Supplies needed</DropdownItem>
					{/if}
					{#if c.supply_state != 'Supplies Confirmed'}
						<DropdownItem on:click={() => supply(true)}>Supplies OK</DropdownItem>
					{/if}

					<DropdownItem divider />

					<DropdownItem
						href="https://form.asana.com/?k=syF2O04JfU-Z82q6NcEJKg&d=1199692158232291"
						target="_blank">Purchase Request</DropdownItem
					>
					{#if c.volunteer}
						<DropdownItem on:click={() => volunteer(false)}>Switch to Paid</DropdownItem>
					{:else}
						<DropdownItem on:click={() => volunteer(true)}>Volunteer</DropdownItem>
					{/if}

					<DropdownItem divider />

					{#if c.event_id}
						<DropdownItem on:click={() => submit_log(c.prefill)}>Submit Log</DropdownItem>
					{/if}

					{#if !c.event_id}
						<DropdownItem divider />
						<DropdownItem on:click={() => confirm(false)}
							>Mark unavailable (hides permanently)</DropdownItem
						>
					{:else}
						<DropdownItem divider />
						<DropdownItem on:click={() => cancel(schedule_id)}
							>Cancel class (requires no attendees)</DropdownItem
						>
					{/if}
				</DropdownMenu>
			</Dropdown>
		</CardFooter>
	</Card>
{:catch error}
	<FetchError {error} />
{/await}
