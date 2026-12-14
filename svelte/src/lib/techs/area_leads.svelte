<script type="typescript" lang="ts">
	import {
		Card,
		CardHeader,
		CardTitle,
		CardSubtitle,
		CardBody,
		Spinner,
		Table
	} from '@sveltestrap/sveltestrap';
	import { get } from '$lib/api.ts';

	interface AreaLeadTech {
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
		name: string;
		email?: string;
		shift: string[];
	}

	export let visible: boolean;
	let loaded = false;
	let promise: Promise<AreaLeadsData> = new Promise(() => {});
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
				return [{ area, name: '', email: '', shift: [] }];
			}
			return techs.map((tech) => ({ area, ...tech }));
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
						</tr>
					</thead>
					<tbody>
						{#each rows(p['area_leads']) as row}
							<tr class={row.name ? '' : 'table-warning'}>
								<td>{row.area}</td>
								<td>{row.name || ''}</td>
								<td>{row.email || ''}</td>
								<td>{row.shift.join(' ')}</td>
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
						</tr>
					</thead>
					<tbody>
						{#each rows(p['other_leads']) as row}
							<tr>
								<td>{row.area}</td>
								<td>{row.name || ''}</td>
								<td>{row.email || ''}</td>
								<td>{row.shift.join(' ')}</td>
							</tr>
						{/each}
						{#if Object.keys(p['other_leads']).length === 0}
							<tr>
								<td colspan="4" class="text-muted">No additional contacts found.</td>
							</tr>
						{/if}
					</tbody>
				</Table>
			{/await}
		</CardBody>
	</Card>
{/if}
