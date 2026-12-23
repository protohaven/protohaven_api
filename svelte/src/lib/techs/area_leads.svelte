<script type="typescript" lang="ts">
	import {
		Button,
		Card,
		CardHeader,
		CardTitle,
		CardSubtitle,
		CardBody,
		Spinner,
		Table,
		Toast,
		ToastBody,
		ToastHeader
	} from '@sveltestrap/sveltestrap';
	import { get, post } from '$lib/api.ts';
	import type { ToastMessage } from './types';

	interface AreaLeadTech {
		neon_id?: number | string | null;
		name: string;
		email?: string;
		shift: string[];
	}

	interface AreaLeadsData {
		area_leads: Record<string, AreaLeadTech[]>;
		other_leads: Record<string, AreaLeadTech[]>;
	}

	interface AreaLeadRow {
		area: string;
		neon_id?: number | string | null;
		name: string;
		email?: string;
		shift: string[];
	}

	// Matches the roles the API allows to edit area lead assignments
	const REMOVE_ROLES = ['Shop Tech Lead', 'Education Lead', 'Admin', 'Staff', 'Board Member'];

	export let visible: boolean;
	export let user: { roles?: string[] } | null = null;

	let loaded = false;
	let promise: Promise<AreaLeadsData> = new Promise(() => {});
	let removing: string | null = null;
	let toast_msg: ToastMessage | null = null;

	$: can_remove = (user?.roles || []).some((r) => REMOVE_ROLES.includes(r));

	function refresh() {
		promise = get('/techs/area_leads').then((data) => {
			loaded = true;
			return data;
		});
	}
	$: {
		if (visible && !loaded) {
			refresh();
		}
	}

	function rows(leads: Record<string, AreaLeadTech[]>): AreaLeadRow[] {
		return Object.entries(leads).flatMap(([area, techs]) => {
			if (techs.length === 0) {
				return [{ area, neon_id: null, name: '', email: '', shift: [] }];
			}
			return techs.map((tech) => ({ area, ...tech }));
		});
	}

	function remove_area_lead(row: AreaLeadRow) {
		if (!row.neon_id || removing) {
			return;
		}
		removing = `${row.neon_id}:${row.area}`;
		post('/techs/area_leads/remove', { neon_id: row.neon_id, area: row.area })
			.then(() => {
				toast_msg = {
					color: 'success',
					title: 'Area lead removed',
					msg: `${row.name || `Account ${row.neon_id}`} removed as area lead for ${row.area}`
				};
				refresh();
			})
			.catch((err) => {
				toast_msg = {
					color: 'danger',
					title: 'Error',
					msg: `Failed to remove ${row.name || `account ${row.neon_id}`} from ${row.area}: ${err.message}`
				};
			})
			.finally(() => {
				removing = null;
			});
	}
</script>

{#if visible}
	<Card>
		<CardHeader>
			<CardTitle>Areas &amp; Leads</CardTitle>
			<CardSubtitle>Contact points for different parts of the shop</CardSubtitle>
		</CardHeader>
		<CardBody>
			<Toast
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
			{#await promise}
				<Spinner />
			{:then p}
				<Table responsive striped hover>
					<thead>
						<tr>
							<th>Area</th>
							<th>Person</th>
							<th>Contact</th>
							<th>Shift</th>
							<th></th>
						</tr>
					</thead>
					<tbody>
						{#each rows(p['area_leads']) as row}
							<tr class={row.name ? '' : 'table-warning'}>
								<td>{row.area}</td>
								<td>{row.name || ''}</td>
								<td>{row.email || ''}</td>
								<td>{row.shift.join(' ')}</td>
								<td class="text-end">
									{#if can_remove && row.neon_id}
										<Button
											color="link"
											size="sm"
											class="p-0"
											disabled={removing === `${row.neon_id}:${row.area}`}
											aria-label="Remove {row.name} as area lead for {row.area}"
											on:click={() => remove_area_lead(row)}>Remove</Button
										>
									{/if}
								</td>
							</tr>
						{/each}
					</tbody>
				</Table>

				<h2 class="my-2">Additional Contacts</h2>
				<em
					>Contacts will appear here if they are assigned an "Area Lead" role for an area which is
					not tracked.</em
				>
				<Table responsive striped hover>
					<thead>
						<tr>
							<th>Area</th>
							<th>Person</th>
							<th>Contact</th>
							<th>Shift</th>
							<th></th>
						</tr>
					</thead>
					<tbody>
						{#each rows(p['other_leads']) as row}
							<tr>
								<td>{row.area}</td>
								<td>{row.name || ''}</td>
								<td>{row.email || ''}</td>
								<td>{row.shift.join(' ')}</td>
								<td class="text-end">
									{#if can_remove && row.neon_id}
										<Button
											color="link"
											size="sm"
											class="p-0"
											disabled={removing === `${row.neon_id}:${row.area}`}
											aria-label="Remove {row.name} as area lead for {row.area}"
											on:click={() => remove_area_lead(row)}>Remove</Button
										>
									{/if}
								</td>
							</tr>
						{/each}
						{#if Object.keys(p['other_leads']).length === 0}
							<tr>
								<td colspan="5" class="text-muted">No additional contacts found.</td>
							</tr>
						{/if}
					</tbody>
				</Table>
			{/await}
		</CardBody>
	</Card>
{/if}
