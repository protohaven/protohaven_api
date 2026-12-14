<script type="typescript" lang="ts">
	import { Spinner } from '@sveltestrap/sveltestrap';

	export let label: string;
	export let input_id: string;
	export let search_label: string;
	export let help_text: string = '';
	export let options: { id: string; name?: string | null; code?: string | null }[] = [];
	export let selected: string[] = [];
	export let loading = false;

	let query = '';
	let dropdown_open = false;
	let input_el: HTMLInputElement | undefined;
	let blur_timeout: ReturnType<typeof setTimeout> | undefined;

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

	function open_dropdown() {
		clearTimeout(blur_timeout);
		dropdown_open = true;
	}

	function handle_blur() {
		clearTimeout(blur_timeout);
		blur_timeout = setTimeout(() => {
			dropdown_open = false;
		}, 100);
	}

	function add(id: string) {
		if (!selected.includes(id)) {
			selected = [...selected, id];
		}
		query = '';
		clearTimeout(blur_timeout);
		dropdown_open = false;
		input_el?.blur();
	}

	function remove(id: string) {
		selected = selected.filter((x) => x !== id);
	}
</script>

<div class="mb-3 position-relative">
	<label class="form-label" for={input_id}>{label}</label>
	{#if loading}
		<div class="d-flex align-items-center gap-2 py-2" aria-live="polite">
			<Spinner size="sm" aria-label={`Loading ${label.toLowerCase()}...`} />
			<span class="text-muted">Loading {label.toLowerCase()}...</span>
		</div>
	{:else}
		<input
			type="search"
			class="form-control"
			id={input_id}
			placeholder={search_label}
			aria-label={search_label}
			bind:this={input_el}
			bind:value={query}
			on:focus={open_dropdown}
			on:click={open_dropdown}
			on:input={open_dropdown}
			on:blur={handle_blur}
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
