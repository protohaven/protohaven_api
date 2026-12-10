<script type="typescript" lang="ts">
	import {
		TOOL_STATUSES,
		DOC_STATUSES,
		tool_status_label,
		doc_status_label
	} from './tool_state_utils';

	export let tool_state: ToolStateChartItem[] | null = null;
	export let status_filter: string | null = null;
	export let doc_filter: string | null = null;

	interface ToolStateChartItem {
		status: string;
		docs_err?: boolean;
		clearance_doc?: { status: string; color?: string } | null;
		tutorial_doc?: { status: string; color?: string } | null;
	}

	interface Segment {
		label: string;
		count: number;
		pct: number;
		color: string;
		description: string;
	}

	function toggle_status_filter(label: string) {
		status_filter = status_filter === label ? null : label;
	}

	function toggle_doc_filter(label: string) {
		doc_filter = doc_filter === label ? null : label;
	}

	function build_tool_segments(tools: ToolStateChartItem[]): Segment[] {
		const counts = new Map<string, number>(TOOL_STATUSES.map(({ label }) => [label, 0]));
		for (const tool of tools) {
			const label = tool_status_label(tool.status);
			counts.set(label, (counts.get(label) || 0) + 1);
		}
		const total = tools.length;
		return TOOL_STATUSES.map(({ label, color, description }) => {
			const count = counts.get(label) || 0;
			return {
				label,
				color,
				description,
				count,
				pct: total > 0 ? (count / total) * 100 : 0
			};
		});
	}

	function build_doc_segments(tools: ToolStateChartItem[]): Segment[] {
		const counts = new Map<string, number>(DOC_STATUSES.map(({ label }) => [label, 0]));
		for (const tool of tools) {
			for (const doc of [tool.clearance_doc, tool.tutorial_doc]) {
				const label = doc_status_label(doc);
				if (label) {
					counts.set(label, (counts.get(label) || 0) + 1);
				}
			}
		}
		const total = Array.from(counts.values()).reduce((sum, count) => sum + count, 0);
		return DOC_STATUSES.map(({ label, color, description }) => {
			const count = counts.get(label) || 0;
			return {
				label,
				color,
				description,
				count,
				pct: total > 0 ? (count / total) * 100 : 0
			};
		});
	}

	$: tools = tool_state || [];
	$: docs_err = tools.some((tool) => tool.docs_err);
	$: tool_segments = build_tool_segments(tools);
	$: doc_segments = docs_err ? [] : build_doc_segments(tools);
	$: doc_total = doc_segments.reduce((sum, seg) => sum + seg.count, 0);
</script>

{#if tools.length > 0}
	<section class="tool-state-charts mb-3" aria-label="Tool and documentation completion levels">
		<small class="text-muted d-block mb-2">
			Click a segment or legend item to filter the tools below.
		</small>
		<div class="tool-state-chart">
			<div class="d-flex justify-content-between">
				<span>Tools</span>
				<span>{tools.length} total</span>
			</div>
			<div
				class="tool-state-chart-bar d-flex"
				role="img"
				aria-label="Tool states stacked bar chart"
			>
				{#each tool_segments as seg}
					<button
						type="button"
						class="tool-state-chart-segment bg-{seg.color}"
						class:active={status_filter === seg.label}
						class:dimmed={status_filter !== null && status_filter !== seg.label}
						style="width:{seg.pct}%;"
						title="{seg.label}: {seg.count} — {seg.description}"
						aria-label="Filter by tool state {seg.label} ({seg.count})"
						aria-pressed={status_filter === seg.label}
						on:click={() => toggle_status_filter(seg.label)}
					></button>
				{/each}
			</div>
			<div class="tool-state-chart-legend d-flex flex-wrap gap-2 mt-1">
				{#each tool_segments as seg}
					<button
						type="button"
						class="tool-state-legend-btn me-2"
						class:active={status_filter === seg.label}
						class:dimmed={status_filter !== null && status_filter !== seg.label}
						title="{seg.label}: {seg.count} — {seg.description}"
						aria-pressed={status_filter === seg.label}
						on:click={() => toggle_status_filter(seg.label)}
						><span class="badge bg-{seg.color}">{seg.count}</span> {seg.label}</button
					>
				{/each}
			</div>
		</div>
		<div class="tool-state-chart mt-2">
			<div class="d-flex justify-content-between">
				<span>Tool docs</span>
				<span>{doc_total} total</span>
			</div>
			{#if docs_err}
				<em>Documentation status unavailable</em>
			{:else}
				<div
					class="tool-state-chart-bar d-flex"
					role="img"
					aria-label="Tool documentation states stacked bar chart"
				>
					{#each doc_segments as seg}
						<button
							type="button"
							class="tool-state-chart-segment bg-{seg.color}"
							class:active={doc_filter === seg.label}
							class:dimmed={doc_filter !== null && doc_filter !== seg.label}
							style="width:{seg.pct}%;"
							title="{seg.label}: {seg.count} — {seg.description}"
							aria-label="Filter by tool doc category {seg.label} ({seg.count})"
							aria-pressed={doc_filter === seg.label}
							on:click={() => toggle_doc_filter(seg.label)}
						></button>
					{/each}
				</div>
				<div class="tool-state-chart-legend d-flex flex-wrap gap-2 mt-1">
					{#each doc_segments as seg}
						<button
							type="button"
							class="tool-state-legend-btn me-2"
							class:active={doc_filter === seg.label}
							class:dimmed={doc_filter !== null && doc_filter !== seg.label}
							title="{seg.label}: {seg.count} — {seg.description}"
							aria-pressed={doc_filter === seg.label}
							on:click={() => toggle_doc_filter(seg.label)}
							><span class="badge bg-{seg.color}">{seg.count}</span> {seg.label}</button
						>
					{/each}
				</div>
			{/if}
		</div>
	</section>
{/if}

<style>
	.tool-state-chart-bar {
		height: 1.5rem;
		border-radius: 0.25rem;
		overflow: hidden;
	}

	.tool-state-chart-segment {
		height: 100%;
		min-width: 0;
		border: 0;
		padding: 0;
		margin: 0;
		cursor: pointer;
		transition: opacity 0.15s ease;
	}

	.tool-state-chart-segment.active {
		box-shadow: inset 0 0 0 2px #000;
	}

	.tool-state-chart-segment.dimmed,
	.tool-state-legend-btn.dimmed {
		opacity: 0.4;
	}

	.tool-state-legend-btn {
		background: transparent;
		border: 1px solid transparent;
		border-radius: 0.25rem;
		padding: 0.1rem 0.35rem;
		font-size: inherit;
		color: inherit;
		cursor: pointer;
	}

	.tool-state-legend-btn.active {
		border-color: var(--bs-border-color-translucent, rgba(0, 0, 0, 0.25));
		background-color: var(--bs-tertiary-bg, rgba(0, 0, 0, 0.05));
		font-weight: 600;
	}

	.bg-orange {
		background-color: #fd7e14;
		color: #000;
	}

	.bg-purple {
		background-color: #6f42c1;
		color: #fff;
	}
</style>
