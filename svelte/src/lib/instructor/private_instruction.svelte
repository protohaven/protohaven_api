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
		Input,
		Spinner,
		Toast,
		ToastBody,
		ToastHeader
	} from '@sveltestrap/sveltestrap';
	import { get, post } from '$lib/api.ts';
	import FetchError from '../fetch_error.svelte';
	import type { ClearanceCodeOption, PrivateInstructionData, ToastMessage } from './types';

	export let email: string;

	let promise: Promise<PrivateInstructionData> = Promise.resolve({
		options: [],
		selected: []
	});
	let selected: string[] = [];
	let options: ClearanceCodeOption[] = [];
	let airtable_id: string | null = null;
	let saving = false;
	let dirty = false;
	let toast_msg: ToastMessage | null = null;
	let query = '';
	let dropdown_open = false;

	$: filtered_options = options
		.filter((opt) => {
			if (selected.includes(opt.id)) {
				return false;
			}
			const q = query.trim().toLowerCase();
			if (!q) {
				return true;
			}
			return `${opt.name || ''} ${opt.code || ''}`.toLowerCase().includes(q);
		})
		.sort((a, b) => (a.name || a.code || '').localeCompare(b.name || b.code || ''));

	$: selected_options = selected
		.map((id) => options.find((opt) => opt.id === id))
		.filter((opt): opt is ClearanceCodeOption => Boolean(opt))
		.sort((a, b) => (a.name || a.code || '').localeCompare(b.name || b.code || ''));

	let selected_by_area: Array<[string, ClearanceCodeOption[]]> = [];
	$: {
		const groups: Record<string, ClearanceCodeOption[]> = {};
		for (const opt of selected_options) {
			const area = opt.area || 'Other';
			groups[area] = groups[area] || [];
			groups[area].push(opt);
		}
		selected_by_area = Object.entries(groups).sort(([a], [b]) => a.localeCompare(b));
	}

	function add(id: string) {
		if (!selected.includes(id)) {
			selected = [...selected, id];
			dirty = true;
		}
		query = '';
		dropdown_open = false;
	}

	function remove(id: string) {
		selected = selected.filter((x) => x !== id);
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
				options = data.options || [];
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
				<div class="mb-3 position-relative">
					<Input
						type="search"
						placeholder="Search tools..."
						aria-label="Search private instruction tools"
						bind:value={query}
						on:focus={() => (dropdown_open = true)}
						on:blur={() => setTimeout(() => (dropdown_open = false), 100)}
					/>
					{#if dropdown_open}
						<ul
							class="list-group position-absolute w-100 shadow-sm"
							style="z-index: 10; max-height: 240px; overflow-y: auto;"
						>
							{#each filtered_options as opt}
								<li class="list-group-item p-0">
									<button
										type="button"
										class="dropdown-item"
										on:mousedown|preventDefault
										on:click={() => add(opt.id)}
									>
										{opt.name || opt.code}
										{#if opt.code && opt.code !== opt.name}
											<span class="text-muted"> ({opt.code})</span>
										{/if}
									</button>
								</li>
							{:else}
								<li class="list-group-item text-muted">No matching tools</li>
							{/each}
						</ul>
					{/if}
				</div>

				{#if selected_options.length === 0}
					<p class="text-muted">No private instruction tools selected yet.</p>
				{:else}
					<div class="private-instruction-areas">
						{#each selected_by_area as [area, area_options]}
							<div class="mb-3">
								<h4 class="h6 mb-2">{area}</h4>
								<ul class="list-unstyled d-flex flex-column gap-2 mb-0">
									{#each area_options as opt}
										<li>
											<span
												class="badge rounded-pill bg-secondary d-inline-flex align-items-center gap-2"
											>
												{opt.name || opt.code}
												{#if opt.code && opt.code !== opt.name}
													<span class="text-muted"> ({opt.code})</span>
												{/if}
												<button
													type="button"
													class="btn-close"
													aria-label={'Remove ' + (opt.name || opt.code)}
													on:click={() => remove(opt.id)}
												></button>
											</span>
										</li>
									{/each}
								</ul>
							</div>
						{/each}
					</div>
				{/if}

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
