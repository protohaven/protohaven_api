<script type="typescript" lang="ts">
	import {
		Row,
		Col,
		Form,
		FormGroup,
		ListGroup,
		ListGroupItem,
		Button,
		Card,
		CardHeader,
		CardTitle,
		CardSubtitle,
		CardBody,
		Input,
		Spinner
	} from '@sveltestrap/sveltestrap';

	import FetchError from '../fetch_error.svelte';
	import { post, get } from '$lib/api.ts';

	interface UserInfo {
		neon_id?: string | number;
		email?: string;
		fullname?: string;
	}

	interface EventAttendee {
		name?: string;
		email?: string;
		phone?: string;
		is_volunteer?: boolean;
		neon_id?: string | number;
		membership_status?: string;
		roles?: string[];
	}

	interface EventItem {
		id: string | number;
		name: string;
		start: string;
		capacity: number;
		attendee_count?: number;
		attendees: (string | number)[];
		attendee_emails?: string[];
		attendee_details?: EventAttendee[];
		ticket_id?: string | number | null;
	}

	interface EventsData {
		events: EventItem[];
		can_register: boolean;
		can_edit: boolean;
		is_admin: boolean;
	}

	interface NewEventForm {
		name: string;
		capacity: number;
		start: string;
		hours: number;
	}

	export let visible: boolean;
	let loaded = false;
	export let user: UserInfo | null = null;
	let promise: Promise<EventsData> = Promise.resolve({
		events: [],
		can_register: false,
		can_edit: false,
		is_admin: false
	});
	function reload() {
		promise = get('/techs/events').then((data) => {
			loaded = true;
			return data;
		});
	}
	$: {
		if (visible && !loaded) {
			reload();
		}
	}

	let submitting = false;
	let submission: Promise<unknown> = new Promise((r) => r(null));
	function action(
		event_id: string | number | null,
		ticket_id: string | number | null | undefined,
		action: 'register'
	) {
		submitting = true;
		const data: {
			event_id: string | number | null;
			ticket_id: string | number | null | undefined;
			action: string;
		} = { event_id, ticket_id, action };
		// Open the tab synchronously so popup blockers allow it; we point it at
		// Eventbrite after the backend has generated any short-lived discount code.
		const newTab = window.open('', '_blank');
		submission = post('/techs/event', data)
			.then((result) => {
				console.log(result);
				if (newTab) {
					if (result && result.redirect_url) {
						newTab.location.href = result.redirect_url;
					} else {
						newTab.close();
					}
				}
			})
			.catch((error) => {
				if (newTab) {
					newTab.close();
				}
				throw error;
			})
			.finally(() => {
				reload();
				submitting = false;
			});
	}

	function is_registered(r: EventItem): boolean {
		const neon_id = user?.neon_id;
		const email = (user?.email || '').toLowerCase();
		return (
			(neon_id !== undefined && (r.attendees || []).indexOf(neon_id) !== -1) ||
			(r.attendee_emails || []).indexOf(email) !== -1
		);
	}

	function is_eventbrite_id(id: string | number): boolean {
		return Number(id) >= 375402919237;
	}

	function membership_status_title(status?: string): string {
		if (status === 'active') {
			return 'Active or future Neon membership on file';
		}
		if (status === 'inactive') {
			return 'Neon account found, but membership is not active';
		}
		return 'No Neon membership data found';
	}

	let new_event_form: NewEventForm = {
		name: '',
		capacity: 6,
		start: '',
		hours: 3
	};
	function new_tech_event() {
		if (!new_event_form.name.trim().length) {
			alert('Please name your tech class');
			return;
		}
		let d = new Date(new_event_form.start);
		if (isNaN(d.getTime()) || d < new Date()) {
			alert('Start date must be set, and in the future');
			return;
		}
		console.log('Date parsed as', d);
		console.log(new_event_form);
		console.log('Create event', new_event_form);
		submitting = true;
		submission = post('/techs/new_event', new_event_form)
			.then((result) => {
				console.log(result);
			})
			.finally(() => {
				reload();
				submitting = false;
			});
	}

	function delete_event(eid: string | number) {
		submitting = true;
		submission = post('/techs/rm_event', { eid })
			.then((result) => {
				console.log(result);
			})
			.finally(() => {
				reload();
				submitting = false;
			});
	}
</script>

{#if visible}
	<Card>
		<CardHeader>
			<CardTitle>Events for Backfill</CardTitle>
			<CardSubtitle>Register to fill open seats on upcoming events!</CardSubtitle>
		</CardHeader>
		<CardBody>
			<p>Note: you will need to pay the cost of materials when you show up.</p>
			<p>
				You can pay at the front desk via Square - select "Walk-In (3 Hr Class / add price)", set to
				the cost listed above, charge as normal.
			</p>
			<p>
				Clicking <strong>Register</strong> below will open Eventbrite in a new tab. A 100% discount
				coupon will be applied automatically for paid classes. Complete the Eventbrite registration
				using the <strong>same email address you use to sign in at the front desk</strong>.
			</p>
			{#await promise}
				<Spinner />loading...
			{:then p}
				{#await submission}
					<Spinner />
				{:then s}
					{#if s}
						{JSON.stringify(s)}
					{/if}
				{:catch error}
					<FetchError {error} />
				{/await}
				{#if p.events.length === 0}
					<em>No event available for backfill - please check back later.</em>
				{:else if !user || !p.can_register}
					<p>
						<strong
							>You must <a href="http://api.protohaven.org/login">login</a> as a Shop Tech or Shop Tech
							Lead to register for events.</strong
						>
					</p>
				{:else}
					<p>
						Click Register on events below to register as <br /><strong>{user.fullname}</strong>
						({user.email})
					</p>
				{/if}
				<ListGroup>
					{#each p.events as r}
						<ListGroupItem>
							<div><strong>{r.name}</strong></div>
							<div>
								On {new Date(r.start).toLocaleString('en-US', { timeZone: 'America/New_York' })}
							</div>
							<div>
								<a href={`https://www.eventbrite.com/e/${r.id}/`} target="_blank">Event Details</a>
							</div>
							<div>{r.capacity - (r.attendee_count ?? r.attendees.length)} seat(s) left</div>

							{#if r.attendee_details && r.attendee_details.length > 0}
								<div class="mt-3">
									<strong>Registrants ({r.attendee_details.length}):</strong>
									<ul class="list-unstyled mt-2">
										{#each r.attendee_details as attendee}
											<li class="mb-2 p-2 border rounded">
												<div><strong>{attendee.name}</strong></div>
												{#if attendee.email}
													<div>Email: {attendee.email}</div>
												{/if}
												{#if attendee.phone}
													<div>Phone: {attendee.phone}</div>
												{/if}
												{#if attendee.membership_status}
													<div>
														Membership:
														<span
															title={membership_status_title(attendee.membership_status)}
															class="badge ms-1 {attendee.membership_status === 'active'
																? 'bg-success'
																: attendee.membership_status === 'inactive'
																	? 'bg-warning'
																	: 'bg-info'}">{attendee.membership_status}</span
														>
													</div>
												{/if}
												{#if attendee.roles && attendee.roles.length > 0}
													<div>Roles: {attendee.roles.join(', ')}</div>
												{/if}
											</li>
										{/each}
									</ul>
								</div>
							{/if}

							{#if p.is_admin && is_eventbrite_id(r.id)}
								<div class="mt-2">
									<a href={`https://www.eventbrite.com/myevent?eid=${r.id}`} target="_blank">
										Manage Eventbrite attendees
									</a>
								</div>
							{/if}

							{#if user && p.can_register}
								<div>
									{#if is_registered(r)}
										<strong>You are registered!</strong>
									{:else if r.capacity - (r.attendee_count ?? r.attendees.length) > 0}
										<Button
											color="primary"
											on:click={() => action(r.id, r.ticket_id, 'register')}
											disabled={submitting}>Register</Button
										>
									{/if}
									{#if p.can_edit && r.name.startsWith('(SHOP TECH ONLY)')}
										<Button color="secondary" class="mx-4" on:click={() => delete_event(r.id)}
											>Delete Permanently</Button
										>
									{/if}
								</div>
							{/if}
						</ListGroupItem>
					{/each}
				</ListGroup>

				{#if p.can_edit}
					<h4 class="my-2">Create a new event for techs</h4>
					<p>
						Note: this event is unlisted and will not appear on the <a
							href="protohaven.org/classes/">Classes and Events</a
						> page. Event creation is only visible to logged-in users with the Shop Tech Lead role set
						in Neon CRM.
					</p>

					<Form>
						<FormGroup>
							<Row>
								<Col md="6">
									<span>Class name:</span>
									(SHOP TECH ONLY) <Input
										type="text"
										id="class_name"
										label="Class Name"
										bind:value={new_event_form.name}
									/>
								</Col>
								<Col md="6">
									<span>Max participants:</span>
									<Input
										type="number"
										id="capacity"
										label="Capacity"
										bind:value={new_event_form.capacity}
									/>
								</Col>
							</Row>
							<Row>
								<Col md="6">
									<span>Start date and time:</span>
									<Input
										type="datetime-local"
										id="start"
										label="Start Time"
										bind:value={new_event_form.start}
									/>
								</Col>
								<Col md="6">
									<span>Duration (hours)</span>
									<Input
										type="number"
										id="hours"
										label="Duration (hours)"
										bind:value={new_event_form.hours}
									/>
								</Col>
							</Row>
							<Row>
								<Col md="12" class="d-flex justify-content-end">
									<Button on:click={new_tech_event} type="button" color="primary">Submit</Button>
								</Col>
							</Row>
						</FormGroup>
					</Form>

					<hr />
				{/if}
			{:catch error}
				<FetchError {error} />
			{/await}
		</CardBody>
	</Card>
{/if}
