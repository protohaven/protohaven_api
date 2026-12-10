<script type="typescript" lang="ts">
	import {
		Dropdown,
		DropdownToggle,
		DropdownItem,
		DropdownMenu,
		Card,
		CardHeader,
		Badge,
		Button,
		CardTitle,
		CardSubtitle,
		CardFooter,
		CardBody,
		Spinner,
		Table
	} from '@sveltestrap/sveltestrap';
	import { get } from '$lib/api.ts';
	import ToolStateChart from './tool_state_chart.svelte';
	import {
		TOOL_STATUSES,
		DOC_STATUSES,
		tool_status_label,
		doc_status_label,
		type DocsByCategory,
		type DocState,
		type ToolStateItem
	} from './tool_state_utils';

	export let visible: boolean;
	let loaded = false;
	let promise: Promise<unknown> = new Promise(() => {});

	const URGENCY = [
		'Unknown',
		'Red (non-functional or unsafe)',
		'Yellow (usable with caution)',
		'Blue (needs set-up)',
		'Green (fully operational)'
	];

	type SortType = 'state_age_asc' | 'state_age_desc' | 'urgency' | 'name';

	let tool_state: ToolStateItem[] | null = null;
	let tools_filtered: ToolStateItem[] = [];
	let tools_sorted: ToolStateItem[] = [];
	let areas: Set<string> = new Set();
	let area_filter: string | null = null;
	let status_filter: string | null = null;
	let doc_filter: string | null = null;
	let sort_type: SortType = 'urgency';
	let sort_name: Record<SortType, string> = {
		state_age_asc: 'Longest time in State',
		state_age_desc: 'Shortest time in State',
		urgency: 'Urgency (red/yellow/blue/green)',
		name: 'By Name'
	};
	let sort_keys: SortType[] = Object.keys(sort_name) as SortType[];

	function clear_filters() {
		area_filter = null;
		status_filter = null;
		doc_filter = null;
	}

	$: {
		if (tool_state) {
			tools_filtered = tool_state.filter(
				(t) =>
					(!area_filter || t.area.indexOf(area_filter) !== -1) &&
					(!status_filter || tool_status_label(t.status) === status_filter) &&
					(!doc_filter ||
						doc_status_label(t.clearance_doc) === doc_filter ||
						doc_status_label(t.tutorial_doc) === doc_filter)
			);
			tools_sorted = [...tools_filtered].sort((a, b) => {
				if (sort_type === 'state_age_asc') {
					return b.modified - a.modified;
				}
				if (sort_type === 'state_age_desc') {
					return a.modified - b.modified;
				}
				if (sort_type === 'name') {
					return a.name.toLowerCase().localeCompare(b.name.toLowerCase());
				}
				return URGENCY.indexOf(a.status) - URGENCY.indexOf(b.status);
			});
		}
	}

	function resolve_docs_category(
		docs: DocsByCategory,
		cat: string,
		required: boolean,
		allow_unrequired = true
	): DocState | null {
		let url =
			typeof docs[`${cat}_not_found_url`] === 'string'
				? (docs[`${cat}_not_found_url`] as string)
				: undefined;
		const pages = docs && docs[cat];
		if (!Array.isArray(pages) || pages.length === 0) {
			if (!required) {
				return null;
			}
			return { status: 'missing', color: 'warning', url };
		}
		url = pages[0]['url'];
		if (!required && !allow_unrequired) {
			return { status: 'unexpected (no clearance code)', color: 'orange', url };
		}
		if (pages.length != 1) {
			return { status: `expecting exactly 1 page, got ${pages.length}`, color: 'purple', url };
		}
		if (!pages[0]['approved_revision']) {
			const needed = pages[0]['thresh'] - Object.keys(pages[0]['approvals']).length;
			return { status: `page missing ${needed} approval(s)`, color: 'warning', url };
		}
		return { status: 'approved', color: 'success', url };
	}

	function refresh() {
		let docs_promise = get('/techs/docs_state').catch((e) => {
			console.error(e);
			console.warn('Continuing without docs info');
			return null;
		});

		promise = Promise.all([get('/techs/tool_state'), docs_promise]).then((data) => {
			tool_state = [];
			let docs_state = data[1];
			areas = new Set();
			for (let tool of data[0] as ToolStateItem[]) {
				if (tool.status === 'Grey (N/A)') {
					continue;
				}
				if (docs_state) {
					let docs = (tool.code && docs_state['by_code']?.[tool.code]) || {};
					tool.clearance_doc = resolve_docs_category(
						docs,
						'clearance',
						Boolean(tool.clearance_code),
						false
					);
					tool.tutorial_doc = resolve_docs_category(
						docs,
						'tool_tutorial',
						Boolean(tool.reservable),
						true
					);
				} else {
					tool.docs_err = true;
				}
				tool_state.push(tool);
				for (let area of tool.area) {
					areas.add(area.trim());
				}
			}
			loaded = true;
		});
	}
	function get_color(status: string) {
		if (status.startsWith('Blue')) {
			return 'info';
		} else if (status.startsWith('Yellow')) {
			return 'warning';
		} else if (status.startsWith('Red')) {
			return 'danger';
		} else if (status.startsWith('Green')) {
			return 'success';
		}
		return 'light';
	}

	$: {
		if (visible && !loaded) {
			refresh();
		}
	}
</script>

{#if visible}
	<Card>
		<CardHeader
			><CardTitle>Tool Maintenance State</CardTitle>
			<CardSubtitle>Click on a tool to see details and make reports</CardSubtitle>
		</CardHeader>
		<CardBody>
			{#await promise}
				<Spinner />
			{:then}
				{#if tools_sorted}
					<ToolStateChart {tool_state} bind:status_filter bind:doc_filter />
					<div class="d-flex flex-wrap align-items-center gap-2 my-2">
						<Dropdown>
							<DropdownToggle color="light" caret>
								Sort by {sort_name[sort_type]}
							</DropdownToggle>
							<DropdownMenu>
								{#each sort_keys as sn}
									<DropdownItem on:click={() => (sort_type = sn)}>{sort_name[sn]}</DropdownItem>
								{/each}
							</DropdownMenu>
						</Dropdown>
						<Dropdown>
							<DropdownToggle color="light" caret>
								{#if !area_filter}Show All Areas{:else}Show {area_filter}{/if}
							</DropdownToggle>
							<DropdownMenu>
								<DropdownItem on:click={() => (area_filter = null)}>All Areas</DropdownItem>
								{#each areas as a}
									<DropdownItem on:click={() => (area_filter = a)}>{a}</DropdownItem>
								{/each}
							</DropdownMenu>
						</Dropdown>
						<Dropdown>
							<DropdownToggle color="light" caret>
								{#if !status_filter}Show All States{:else}State: {status_filter}{/if}
							</DropdownToggle>
							<DropdownMenu>
								<DropdownItem on:click={() => (status_filter = null)}>All States</DropdownItem>
								{#each TOOL_STATUSES as st}
									<DropdownItem on:click={() => (status_filter = st.label)}>{st.label}</DropdownItem
									>
								{/each}
							</DropdownMenu>
						</Dropdown>
						<Dropdown>
							<DropdownToggle color="light" caret>
								{#if !doc_filter}Show All Doc Categories{:else}Docs: {doc_filter}{/if}
							</DropdownToggle>
							<DropdownMenu>
								<DropdownItem on:click={() => (doc_filter = null)}>All Doc Categories</DropdownItem>
								{#each DOC_STATUSES as docCat}
									<DropdownItem on:click={() => (doc_filter = docCat.label)}
										>{docCat.label}</DropdownItem
									>
								{/each}
							</DropdownMenu>
						</Dropdown>
						{#if area_filter || status_filter || doc_filter}
							<Button color="outline-secondary" size="sm" on:click={clear_filters}
								>Clear filters</Button
							>
						{/if}
					</div>

					<Table striped hover class="tool-state-table mt-2">
						<thead>
							<tr>
								<th>Tool</th>
								<th>Status</th>
								<th>Code</th>
								<th>Area</th>
								<th>Docs</th>
								<th>History</th>
							</tr>
						</thead>
						<tbody>
							{#if tools_sorted.length === 0}
								<tr>
									<td colspan="6" class="tool-empty-cell text-muted"
										>No tools match the selected filters.</td
									>
								</tr>
							{/if}
							{#each tools_sorted as tool}
								<tr>
									<td class="tool-name-cell" data-label="Tool">
										{tool.name}
									</td>
									<td class="tool-status-cell" data-label="Status">
										<div class="d-flex flex-wrap align-items-center gap-1">
											<Badge id="btn-{tool.code}" color={get_color(tool.status)}
												>{tool.status}</Badge
											>
											<small class="text-muted">
												{#if tool.date}{tool.date}
												{/if}({tool.modified} day{#if tool.modified !== 1}s{/if} ago)
											</small>
										</div>
										<div class="small mt-1">{tool.message}</div>
									</td>
									<td class="tool-code-cell" data-label="Code">
										{tool.code || '—'}
									</td>
									<td class="tool-area-cell" data-label="Area">
										{Array.isArray(tool.area) ? tool.area.join(', ') : tool.area}
									</td>
									<td class="tool-docs-cell" data-label="Docs">
										{#if tool.docs_err}
											<em>Error fetching documentation state - see browser console</em>
										{:else}
											<div class="d-flex flex-wrap gap-2">
												{#if tool.clearance_doc}
													<span>
														Clearance doc: <Badge
															color={tool.clearance_doc.color}
															href={tool.clearance_doc.url}
															target="_blank">{tool.clearance_doc.status}</Badge
														>
													</span>
												{/if}
												{#if tool.tutorial_doc}
													<span>
														Tutorial doc: <Badge
															color={tool.tutorial_doc.color}
															href={tool.tutorial_doc.url}
															target="_blank">{tool.tutorial_doc.status}</Badge
														>
													</span>
												{/if}
											</div>
										{/if}
									</td>
									<td class="tool-history-cell" data-label="History">
										<a
											href="https://airtable.com/appbIlORlmbIxNU1L/shr9Hbyf7tdf7Y5LD/tblalZYdLVoTICzE6?filter_Tool Name={tool.name}"
											target="_blank">history</a
										>
									</td>
								</tr>
							{/each}
						</tbody>
					</Table>
				{/if}
			{/await}
		</CardBody>
		<CardFooter>
			Looking for a task? Check the <a
				href="https://app.asana.com/0/1202469740885594/1204138662113052"
				target="_blank">Shop & Maintenance Tasks Asana project.</a
			></CardFooter
		>
	</Card>
{/if}

<style>
	:global(.text-bg-orange) {
		background-color: #fd7e14;
		color: #000;
	}

	:global(.text-bg-purple) {
		background-color: #6f42c1;
		color: #fff;
	}

	:global(.tool-state-table td.tool-name-cell) {
		font-weight: 600;
		font-size: 1.05rem;
		color: var(--bs-emphasis-color);
	}

	:global(.tool-state-table .badge) {
		white-space: normal;
		text-align: left;
	}

	@media (max-width: 767.98px) {
		:global(.tool-state-table thead) {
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

		:global(.tool-state-table tbody),
		:global(.tool-state-table tr) {
			display: block;
			width: 100%;
		}

		:global(.tool-state-table tbody tr) {
			display: grid;
			grid-template-columns: minmax(0, 1fr) auto;
			grid-template-areas:
				'name code'
				'status status'
				'area history'
				'docs docs';
			gap: 0.35rem 0.75rem;
			padding: 0.75rem 0.5rem;
			border-bottom: 1px solid var(--bs-border-color);
		}

		:global(.tool-state-table tbody td) {
			display: block;
			padding: 0;
			border: 0;
			background: transparent;
		}

		:global(.tool-state-table td.tool-name-cell) {
			grid-area: name;
			font-weight: 600;
			font-size: 1rem;
			word-break: break-word;
		}

		:global(.tool-state-table td.tool-code-cell) {
			grid-area: code;
			font-family: var(--bs-font-monospace);
			font-size: 0.875rem;
			align-self: center;
		}

		:global(.tool-state-table td.tool-status-cell) {
			grid-area: status;
		}

		:global(.tool-state-table td.tool-area-cell) {
			grid-area: area;
			font-size: 0.875rem;
		}

		:global(.tool-state-table td.tool-area-cell::before) {
			content: attr(data-label) ': ';
			font-weight: 600;
		}

		:global(.tool-state-table td.tool-history-cell) {
			grid-area: history;
			font-size: 0.875rem;
			justify-self: end;
		}

		:global(.tool-state-table td.tool-docs-cell) {
			grid-area: docs;
		}

		:global(.tool-state-table td.tool-empty-cell) {
			grid-column: 1 / -1;
		}
	}
</style>
