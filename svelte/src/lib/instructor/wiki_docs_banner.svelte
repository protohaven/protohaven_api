<script lang="ts">
	import { get } from '$lib/api.ts';
	import type { WikiDocState } from './types';

	export let email: string;

	// Doc state is a courtesy reminder; if the wiki can't be reached we simply
	// show nothing rather than blocking the dashboard.
	let state: WikiDocState | null = null;
	let loaded_for = '';

	const DEFAULT_APPROVALS_URL = 'https://wiki.protohaven.org/approvals';

	const CATEGORY_PHRASES: Record<string, [string, string]> = {
		missing: ['doc is missing', 'docs are missing'],
		duplicate: ['doc is duplicated', 'docs are duplicated'],
		needs_approval: ['doc needs approval', 'docs need approval']
	};

	function join_words(parts: string[]): string {
		if (parts.length <= 1) {
			return parts.join('');
		}
		return `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}`;
	}

	function summarize(counts: Record<string, number>): string {
		const parts: string[] = [];
		for (const [category, [singular, plural]] of Object.entries(CATEGORY_PHRASES)) {
			const n = counts[category] || 0;
			if (n) {
				parts.push(`${n} ${n === 1 ? singular : plural}`);
			}
		}
		return join_words(parts);
	}

	function load(email: string) {
		get('/instructor/wiki_docs?email=' + encodeURIComponent(email))
			.then((data) => {
				state = data;
			})
			.catch((error) => {
				console.warn('Unable to fetch wiki documentation state; skipping banner', error);
				state = null;
			});
	}

	$: if (email && email !== loaded_for) {
		loaded_for = email;
		load(email);
	}

	$: issues = state?.issues || [];
	$: counts_present = Object.values(state?.counts || {}).some((n) => n > 0);
	$: show = issues.length > 0 || counts_present;
	$: summary = summarize(state?.counts || {});
	$: approvals_url = state?.approvals_url || DEFAULT_APPROVALS_URL;
</script>

{#if show}
	<div class="wiki-docs-callout" role="status">
		<div class="wiki-docs-message">
			<strong>Wiki documentation reminder:</strong>
			<span>
				{#if summary}
					some documentation for clearances you teach isn't ready yet ({summary}).
				{:else}
					some documentation for clearances you teach needs attention.
				{/if}
			</span>
			{#if issues.length}
				<details class="wiki-docs-details">
					<summary>Show {issues.length} wiki {issues.length === 1 ? 'doc' : 'docs'}</summary>
					<ul>
						{#each issues as issue}
							<li>
								<span class="wiki-docs-clearance">{issue.name}</span>
								&mdash;
								{#if issue.url}
									<a href={issue.url} target="_blank" rel="noopener">
										{issue.label}: {issue.message}
									</a>
								{:else}
									{issue.label}: {issue.message}
								{/if}
							</li>
						{/each}
					</ul>
				</details>
			{/if}
		</div>
		<a
			class="btn btn-sm btn-outline-primary wiki-docs-link"
			href={approvals_url}
			target="_blank"
			rel="noopener"
		>
			Review approvals &raquo;
		</a>
	</div>
{/if}

<style>
	.wiki-docs-callout {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: 0.5rem 1rem;
		border: 1px solid var(--bs-primary-border-subtle, #b6d4fe);
		border-radius: 0.375rem;
		background-color: var(--bs-primary-bg-subtle, #cfe2ff);
		color: var(--bs-body-color, #212529);
		font-size: 0.9em;
		padding: 0.5rem 0.75rem;
		margin: 0.75rem 0 0.25rem 0;
	}

	.wiki-docs-message {
		flex: 1 1 20rem;
	}

	.wiki-docs-details {
		margin-top: 0.25rem;
	}

	.wiki-docs-details ul {
		margin: 0.25rem 0 0 0;
		padding-left: 1.25rem;
	}

	.wiki-docs-clearance {
		font-weight: 600;
	}

	.wiki-docs-link {
		white-space: nowrap;
	}
</style>
