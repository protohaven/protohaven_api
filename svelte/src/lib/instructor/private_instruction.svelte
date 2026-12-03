<script lang="ts">
	import { onMount } from 'svelte';
	import {
		Alert,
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
	import type { PrivateInstructionData, ToastMessage } from './types';

	export let email: string;

	let promise: Promise<PrivateInstructionData> = Promise.resolve({
		options: [],
		selected: []
	});
	let selected: string[] = [];
	let airtable_id: string | null = null;
	let saving = false;
	let dirty = false;
	let toast_msg: ToastMessage | null = null;

	function toggle(id: string) {
		if (selected.includes(id)) {
			selected = selected.filter((x) => x !== id);
		} else {
			selected = [...selected, id];
		}
		dirty = true;
	}

	function save() {
		if (!airtable_id) {
			toast_msg = {
				color: 'warning',
				msg: 'Your Instructor Capabilities record is missing in Airtable, so preferences cannot be saved.',
				title: 'Cannot Save'
			};
			return;
		}

		saving = true;
		post('/instructor/private_instruction?email=' + encodeURIComponent(email), {
			private_instruction: selected
		})
			.then(() => {
				toast_msg = {
					color: 'success',
					msg: 'Private instruction preferences saved.',
					title: 'Saved'
				};
				dirty = false;
			})
			.catch((error) => {
				console.error('Failed to save private instruction preferences:', error);
				toast_msg = {
					color: 'danger',
					msg: 'Failed to save private instruction preferences. Please try again.',
					title: 'Error'
				};
			})
			.finally(() => {
				saving = false;
			});
	}

	onMount(() => {
		promise = get('/instructor/private_instruction?email=' + encodeURIComponent(email)).then(
			(data: PrivateInstructionData) => {
				selected = data.selected || [];
				airtable_id = data.airtable_id || null;
				dirty = false;
				return data;
			}
		);
	});
</script>

<Card class="my-3">
	<CardHeader>
		<CardTitle>Private Instruction</CardTitle>
		<CardSubtitle>
			Select the tools you are able and willing to provide private instruction on.
		</CardSubtitle>
	</CardHeader>
	<CardBody>
		{#await promise}
			<Spinner aria-label="Loading private instruction preferences..." />
		{:then data}
			{#if !airtable_id}
				<Alert color="warning">
					No Instructor Capabilities record was found in Airtable for your account, so private
					instruction preferences cannot be saved. Contact the Education Lead if this looks wrong.
				</Alert>
			{:else if data.options.length === 0}
				<Alert color="info">No clearance codes are configured in Airtable yet.</Alert>
			{:else}
				<div class="d-flex flex-wrap gap-2">
					{#each data.options as opt}
						<div class="form-check">
							<input
								class="form-check-input"
								type="checkbox"
								id={'private-instruction-' + opt.id}
								checked={selected.includes(opt.id)}
								on:change={() => toggle(opt.id)}
							/>
							<label class="form-check-label" for={'private-instruction-' + opt.id}>
								{opt.name || opt.code}
								{#if opt.code && opt.code !== opt.name}
									<span class="text-muted"> ({opt.code})</span>
								{/if}
							</label>
						</div>
					{/each}
				</div>

				<Button class="mt-3" color="primary" on:click={save} disabled={saving || !dirty}>
					{#if saving}
						<Spinner size="sm" aria-label="Saving..." />
					{:else}
						Save
					{/if}
				</Button>
			{/if}
		{:catch error}
			<FetchError {error} />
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
