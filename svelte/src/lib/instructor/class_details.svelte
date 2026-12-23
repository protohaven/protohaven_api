<script lang="ts">
	import { Alert, Spinner } from '@sveltestrap/sveltestrap';
	import ClassCard from './class_card.svelte';
	import { get } from '$lib/api.ts';
	import FetchError from '../fetch_error.svelte';

	interface ClassScheduleItem {
		schedule_id: string;
		name: string;
		sessions: Array<[string, string]>;
		clearances: string[];
		Rejected?: boolean | string;
		event_id?: string | null;
		capacity?: number;
		supply_state?: string;
		volunteer?: boolean;
		confirmed?: string;
	}

	export let email: string = '';
	export let scheduler_open: boolean = false; // Watched to trigger refresh
	/// Passed through to each class card's "Submit Log" action
	export let on_submit_log: ((schedule_id: string) => void) | null = null;

	let promise: Promise<ClassScheduleItem[]> = Promise.resolve([]);
	let submissions: Record<string, string[]> | Error | null = null;

	async function refresh() {
		get('/instructor/submissions?email=' + encodeURIComponent(email))
			.then((data) => {
				submissions = data;
				console.log('Log submissions:', submissions);
			})
			.catch((err) => {
				console.warn('Failed to fetch instructor submissions:', err);
				submissions = err; // Explicitly set submission to error state
			});
		promise = get('/instructor/class_details?email=' + encodeURIComponent(email)).then((data) => {
			console.log('Class schedule:', data);
			return data.schedule;
		});
	}

	$: {
		if (!scheduler_open) {
			refresh();
		}
	}
</script>

{#await promise}
	<Spinner />
{:then classes}
	{#if classes}
		{#if classes.some((c) => c.event_id)}
			<Alert class="my-3" color="info">
				<i class="bi bi-megaphone"></i>
				Share your scheduled classes! Use <strong>Copy link</strong> on a class below to share externally.
			</Alert>
		{/if}

		{#each classes as c}
			{#if !c['Rejected']}
				<ClassCard schedule_id={c.schedule_id} c_init={c} {submissions} {on_submit_log} />
			{/if}
		{/each}

		{#if classes.length == 0}
			<Alert class="my-3" color="warning">
				<em>No classes found - please schedule more using the Scheduler button above.</em>
			</Alert>
		{/if}
	{:else}
		Loading...
	{/if}
{:catch error}
	<FetchError {error} />
{/await}
