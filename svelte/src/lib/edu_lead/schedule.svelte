<script type="typescript" lang="ts">
	import {
		Alert,
		Button,
		Card,
		CardHeader,
		CardTitle,
		CardBody,
		Spinner,
		Table
	} from '@sveltestrap/sveltestrap';
	import { get, post } from '$lib/api.ts';
	import ClassScheduler from './class_scheduler.svelte';
	import type { InstructorListData } from '$lib/instructor/types';

	interface ClassTemplate {
		class_id: string;
		name: string;
		hours: number[];
		capacity: number;
		price: number;
		period: number;
		areas: string[];
		clearances: string[];
		approved: boolean;
		schedulable: boolean;
	}

	interface InstructorOption {
		neon_id: string;
		name: string;
		email: string;
	}

	interface PendingClass {
		schedule_id: string;
		class_id: string;
		name: string;
		instructor_name: string;
		instructor_email: string;
		instructor_id: string;
		sessions: [string, string][];
		confirmed: string | null;
		supply_state: string;
		capacity: number;
		price: number;
	}

	export let visible: boolean;
	export let data: InstructorListData | null = null;

	let scheduler_open = false;
	let running_post_classes = false;
	let force_scheduling_id: string | null = null;
	let error: Error | null = null;
	let message: string | null = null;
	let message_event_id: string | null = null;
	let message_event_url: string | null = null;
	let message_job_ids: string[] = [];
	let message_job_links: string[] = [];
	let pending_promise: Promise<PendingClass[]> = new Promise<PendingClass[]>(() => {});

	let templates: Record<string, ClassTemplate> = {};
	let instructors: InstructorOption[] = [];

	function build_scheduler_options(next: InstructorListData | null) {
		if (!next) {
			templates = {};
			instructors = [];
			return;
		}
		const class_templates = (next.classes || []) as unknown as ClassTemplate[];
		templates = Object.fromEntries(
			class_templates
				.map((c) => [c.class_id, c] as [string, ClassTemplate])
				.filter(([id, c]) => Boolean(id && c))
		);
		instructors = (next.capabilities || [])
			.filter((c) => Boolean(c.neon_id && c.email))
			.map((c) => ({
				neon_id: String(c.neon_id),
				name: c.name,
				email: c.email
			}));
	}

	$: build_scheduler_options(data);

	function refresh_schedule() {
		error = null;
		pending_promise = get('/edu_lead/schedule')
			.then((rep: PendingClass[]) => rep)
			.catch((err) => {
				error = err;
				return [];
			});
	}

	$: if (visible) {
		refresh_schedule();
	}

	function force_schedule(schedule_id: string) {
		force_scheduling_id = schedule_id;
		error = null;
		message = null;
		message_event_id = null;
		message_event_url = null;
		message_job_ids = [];
		message_job_links = [];
		post('/edu_lead/force_schedule', { schedule_id })
			.then((rep) => {
				message = `Class ${rep.event_id} was posted to Eventbrite.`;
				message_event_id = String(rep.event_id);
				message_event_url = `https://www.eventbrite.com/e/${rep.event_id}/`;
				refresh_schedule();
			})
			.catch((err) => {
				error = err;
			})
			.finally(() => (force_scheduling_id = null));
	}

	function run_post_classes() {
		running_post_classes = true;
		error = null;
		message = null;
		message_event_id = null;
		message_event_url = null;
		message_job_ids = [];
		message_job_links = [];
		post('/edu_lead/post_classes', {})
			.then((rep) => {
				message_job_ids = rep.job_ids || [];
				message_job_links = rep.job_links || [];
				message = `post_classes started via Cronicle (job IDs: ${message_job_ids.join(', ')}).`;
			})
			.catch((err) => {
				error = err;
			})
			.finally(() => (running_post_classes = false));
	}

	function fmt_session(sessions: [string, string][]) {
		return sessions
			.map(([s, e]) => `${new Date(s).toLocaleString()} - ${new Date(e).toLocaleTimeString()}`)
			.join('; ');
	}
</script>

{#if visible}
	<Card>
		<CardHeader>
			<CardTitle>Schedule</CardTitle>
		</CardHeader>
		<CardBody>
			<div class="d-flex flex-wrap gap-2 mb-3">
				<Button color="primary" on:click={() => (scheduler_open = true)}>Schedule a Class</Button>
				<Button color="secondary" on:click={run_post_classes} disabled={running_post_classes}>
					{#if running_post_classes}<Spinner size="sm" />{/if}
					Run post_classes via Cronicle
				</Button>
			</div>

			{#if error}
				<Alert color="danger">{String(error)}</Alert>
			{/if}
			{#if message}
				<Alert color="success">
					{#if message_event_id && message_event_url}
						Class <a href={message_event_url} target="_blank" rel="noreferrer">{message_event_id}</a
						> was posted to Eventbrite.
					{:else if message_job_links.length > 0}
						post_classes started via Cronicle (job IDs:
						{#each message_job_links as link, i}
							<a href={link} target="_blank" rel="noreferrer">{message_job_ids[i]}</a>{i <
							message_job_links.length - 1
								? ', '
								: ''}
						{/each}
						).
					{:else}
						{message}
					{/if}
				</Alert>
			{/if}

			<h5>Pending classes</h5>
			{#await pending_promise}
				<Spinner />
				<strong>Loading pending classes...</strong>
			{:then pending}
				{#if pending.length === 0}
					<Alert color="info">No pending classes.</Alert>
				{:else}
					<Table bordered responsive>
						<thead>
							<tr>
								<th>Class</th>
								<th>Instructor</th>
								<th>Sessions</th>
								<th>Confirmed</th>
								<th>Supply State</th>
								<th></th>
							</tr>
						</thead>
						<tbody>
							{#each pending as c}
								<tr>
									<td>
										{c.name}
										<small class="d-block text-muted">
											${c.price}, {c.capacity} student(s)
										</small>
									</td>
									<td
										>{c.instructor_name}<small class="d-block text-muted"
											>{c.instructor_email}</small
										></td
									>
									<td>{fmt_session(c.sessions)}</td>
									<td>{c.confirmed ? 'Yes' : 'No'}</td>
									<td>{c.supply_state}</td>
									<td>
										<Button
											color="danger"
											size="sm"
											disabled={force_scheduling_id === c.schedule_id}
											on:click={() => force_schedule(c.schedule_id)}
										>
											{#if force_scheduling_id === c.schedule_id}<Spinner size="sm" />{/if}
											Force schedule
										</Button>
									</td>
								</tr>
							{/each}
						</tbody>
					</Table>
				{/if}
			{:catch err}
				<Alert color="danger">{String(err)}</Alert>
			{/await}
		</CardBody>
	</Card>

	<ClassScheduler
		bind:open={scheduler_open}
		{templates}
		{instructors}
		onScheduled={refresh_schedule}
	/>
{/if}
