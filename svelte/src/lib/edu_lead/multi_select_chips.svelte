<script type="typescript" lang="ts">
	import { Input } from '@sveltestrap/sveltestrap';

	export let label: string;
	export let input_id: string;
	export let search_label: string;
	export let help_text: string = '';
	export let options: { id: string; name?: string | null; code?: string | null }[] = [];
	export let selected: string[] = [];

	let query = '';
	let dropdown_open = false;

	$: filtered_options = options.filter((opt) => {
		if (selected.includes(opt.id)) {
			return false;
		}
		const q = query.trim().toLowerCase();
		if (!q) {
			return true;
		}
		return `${opt.name || ''} ${opt.code || ''}`.toLowerCase().includes(q);
	});

	$: selected_options = selected
		.map((id) => options.find((opt) => opt.id === id))
		.filter((opt) => opt !== undefined);

	function add(id: string) {
		if (!selected.includes(id)) {
			selected = [...selected, id];
		}
		query = '';
		dropdown_open = false;
	}

	function remove(id: string) {
		selected = selected.filter((x) => x !== id);
	}
</script>

<div class="mb-3 position-relative">
	<label class="form-label" for={input_id}>{label}</label>
	<Input
		type="search"
		id={input_id}
		placeholder={search_label}
		aria-label={search_label}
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
				<li class="list-group-item text-muted">No matching options</li>
			{/each}
		</ul>
	{/if}

	<div class="d-flex flex-wrap gap-2 mt-2">
		{#each selected_options as opt}
			<span class="badge rounded-pill bg-secondary d-inline-flex align-items-center gap-2">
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
		{/each}
	</div>
	{#if help_text}
		<div class="form-text">{help_text}</div>
	{/if}
</div>
