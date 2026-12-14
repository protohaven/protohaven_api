<script type="typescript" lang="ts">
	import '../../app.scss';
	import FetchError from '$lib/fetch_error.svelte';
	import { Spinner, Navbar, NavItem, NavbarBrand, NavLink, Nav } from '@sveltestrap/sveltestrap';
	import { get } from '$lib/api.ts';
	import TechsList from '$lib/techs/techs_list.svelte';
	import Attendance from '$lib/techs/attendance.svelte';
	import ToolState from '$lib/techs/tool_state.svelte';
	import Shifts from '$lib/techs/shifts.svelte';
	import Members from '$lib/techs/members.svelte';
	import AreaLeads from '$lib/techs/area_leads.svelte';
	import Storage from '$lib/techs/storage.svelte';
	import Violations from '$lib/techs/violations.svelte';
	import Events from '$lib/techs/events.svelte';
	import DoorLocks from '$lib/techs/door_locks.svelte';
	import { onMount } from 'svelte';

	interface WhoAmI {
		fullname?: string;
		email?: string;
		roles?: string[];
		[key: string]: unknown;
	}

	const tab_titles: Record<string, string> = {
		cal: 'Cal',
		members: 'Members',
		tools: 'Tools',
		storage: 'Storage',
		violations: 'Violations',
		areas: 'Areas',
		techs: 'Roster',
		events: 'Events',
		attendance: 'Attendance'
	};

	let promise: Promise<unknown> = Promise.resolve(null);
	let admin = false;
	let user: WhoAmI | null = null;
	let activeTab = 'cal';
	let login_href = 'http://api.protohaven.org/login?referrer=/techs';
	$: page_title = `Techs Dashboard: ${tab_titles[activeTab] || 'Cal'}`;
	onMount(() => {
		activeTab = (window.location.hash || '#cal').substring(1).trim();
		login_href = `http://api.protohaven.org/login?referrer=${encodeURIComponent(
			'/techs' + window.location.search + window.location.hash
		)}`;
		const urlParams = new URLSearchParams(window.location.search);
		let e = urlParams.get('email');
		if (!e) {
			promise = get('/whoami')
				.then((d) => {
					admin = (d.roles || []).some((role: string) =>
						['Shop Tech Lead', 'Education Lead', 'Admin', 'Staff'].includes(role)
					);
					user = d;
				})
				.catch((e) => {
					if (e.message.indexOf('You are not logged in') !== -1) {
						return '';
					}
					throw e;
				});
		}
	});
	function on_tab(e: MouseEvent) {
		const target = e.target as HTMLAnchorElement;
		activeTab = target.href.split('#')[1] || 'cal';
		window.location.hash = activeTab;
		console.log('activeTab', activeTab);
	}
</script>

<svelte:head>
	<title>{page_title}</title>
</svelte:head>

<Navbar color="secondary-subtle" sticky="">
	<NavbarBrand>Techs Dashboard</NavbarBrand>
	<Nav>
		<NavItem>
			<DoorLocks />
		</NavItem>
		<NavItem>
			<NavLink href="/events" target="_blank">Events Dashboard</NavLink>
		</NavItem>
		<NavItem>
			<NavLink href="https://protohaven.org/maintenance" target="_blank">Tool Report</NavLink>
		</NavItem>
		<NavItem>
			<NavLink href="https://protohaven.org/injury" target="_blank">Injury Report</NavLink>
		</NavItem>
		<NavItem>
			<NavLink
				href="https://form.asana.com/?k=syF2O04JfU-Z82q6NcEJKg&d=1199692158232291"
				target="_blank">Purchase Requests</NavLink
			>
		</NavItem>
		<NavItem>
			<NavLink
				href="https://form.asana.com/?k=451Hcri9SaktORnZKKj63w&d=1199692158232291"
				target="_blank">Phone Message Form</NavLink
			>
		</NavItem>
		<NavItem>
			<NavLink href="https://wiki.protohaven.org/shelves/shop-techs" target="_blank">Wiki</NavLink>
		</NavItem>
		<NavItem>
			{#await promise}
				<Spinner />
			{:then}
				{#if !user || !user.fullname}
					<NavLink href={login_href}>Login</NavLink>
				{:else}
					<NavLink href="/logout">{user.fullname} (Logout)</NavLink>
				{/if}
			{/await}
		</NavItem>
	</Nav>
</Navbar>
<!-- Note: Nav is used here instead of Tabs directly because Tabs does not
     support URL anchor based routing - see
     https://github.com/sveltestrap/sveltestrap/issues/82 -->
<Nav tabs>
	<NavItem><NavLink href="#cal" on:click={on_tab}>Cal</NavLink></NavItem>
	<NavItem><NavLink href="#members" on:click={on_tab}>Members</NavLink></NavItem>
	<NavItem><NavLink href="#tools" on:click={on_tab}>Tools</NavLink></NavItem>
	<NavItem><NavLink href="#storage" on:click={on_tab}>Storage</NavLink></NavItem>
	<NavItem><NavLink href="#violations" on:click={on_tab}>Violations</NavLink></NavItem>
	<NavItem><NavLink href="#areas" on:click={on_tab}>Areas</NavLink></NavItem>
	<NavItem><NavLink href="#techs" on:click={on_tab}>Roster</NavLink></NavItem>
	<NavItem><NavLink href="#events" on:click={on_tab}>Events</NavLink></NavItem>
	{#if admin}
		<NavItem><NavLink href="#attendance" on:click={on_tab}>Attendance</NavLink></NavItem>
	{/if}
</Nav>
<Shifts {user} visible={activeTab == 'cal'} />
<Members {user} visible={activeTab == 'members'} />
<ToolState visible={activeTab == 'tools'} />
<Storage visible={activeTab == 'storage'} />
<Violations {user} visible={activeTab == 'violations'} />
<AreaLeads visible={activeTab == 'areas'} />
<TechsList {user} visible={activeTab === 'techs'} />
<Attendance visible={activeTab === 'attendance'} />
<Events {user} visible={activeTab === 'events'} />
{#await promise}
	<span></span>
{:catch error}
	<FetchError {error} />
{/await}
