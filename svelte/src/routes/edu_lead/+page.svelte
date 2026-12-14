<script type="typescript" lang="ts">
	import '../../app.scss';
	import { onMount } from 'svelte';
	import { get } from '$lib/api.ts';

	import {
		Container,
		Navbar,
		NavbarBrand,
		Nav,
		NavItem,
		NavLink,
		Spinner
	} from '@sveltestrap/sveltestrap';
	import InstructorList from '$lib/instructor/instructor_list.svelte';
	import ClassTemplates from '$lib/instructor/class_templates.svelte';
	import Schedule from '$lib/edu_lead/schedule.svelte';
	import CustomEvent from '$lib/edu_lead/custom_event.svelte';
	import FetchError from '$lib/fetch_error.svelte';
	import type { InstructorListData } from '$lib/instructor/types';

	interface WhoAmI {
		fullname?: string;
		email?: string;
		roles?: string[];
		[key: string]: unknown;
	}

	const console_roles = ['Shop Tech Lead', 'Education Lead', 'Admin', 'Staff', 'Board Member'];
	const tab_titles: Record<string, string> = {
		roster: 'Roster',
		templates: 'Class Templates',
		schedule: 'Schedule',
		custom_event: 'Custom Event'
	};

	let activeTab = 'roster';
	let user: WhoAmI | null = null;
	let access_error: Error | null = null;
	let promise: Promise<WhoAmI> = new Promise<WhoAmI>(() => {});
	let instructorListData: Promise<InstructorListData> = new Promise<InstructorListData>(() => {});
	let resolvedInstructorListData: InstructorListData | null = null;
	let instructorListError: Error | null = null;
	let login_href = 'http://api.protohaven.org/login?referrer=/edu_lead';

	$: page_title = `Education Lead Console: ${tab_titles[activeTab] || 'Roster'}`;

	function on_tab(e: MouseEvent) {
		const target = e.target as HTMLAnchorElement;
		if (!target.href) {
			return;
		}
		activeTab = target.href.split('#')[1] || 'roster';
		window.location.hash = activeTab;
		console.log('activeTab', activeTab);
	}

	function fetch_instructor_list() {
		resolvedInstructorListData = null;
		instructorListError = null;
		instructorListData = get('/instructor/list')
			.then((d: InstructorListData) => {
				resolvedInstructorListData = d;
				return d;
			})
			.catch((err) => {
				instructorListError = err;
				throw err;
			});
	}

	onMount(() => {
		const hash = (window.location.hash || '#roster').substring(1).trim();
		activeTab = tab_titles[hash] ? hash : 'roster';
		login_href = `http://api.protohaven.org/login?referrer=${encodeURIComponent(
			window.location.pathname + window.location.hash
		)}`;

		promise = get('/whoami').then((d: WhoAmI) => {
			user = d;
			if (!(d.roles || []).some((role) => console_roles.includes(role))) {
				access_error = new Error('Access denied. You must have an admin role to view this page.');
			} else {
				fetch_instructor_list();
			}
			return d;
		});
	});
</script>

<svelte:head>
	<title>{page_title}</title>
</svelte:head>

<Navbar color="primary-subtle" sticky="">
	<NavbarBrand>Education Lead Console</NavbarBrand>
	<Nav>
		<NavItem>
			<NavLink href="/instructor">Instructor Dashboard</NavLink>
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
	<NavItem><NavLink href="#roster" on:click={on_tab}>Roster</NavLink></NavItem>
	<NavItem><NavLink href="#templates" on:click={on_tab}>Class Templates</NavLink></NavItem>
	<NavItem><NavLink href="#schedule" on:click={on_tab}>Schedule</NavLink></NavItem>
	<NavItem><NavLink href="#custom_event" on:click={on_tab}>Custom Event</NavLink></NavItem>
</Nav>

{#await promise}
	<Spinner />
	<strong>Loading education lead console...</strong>
{:then}
	{#if access_error}
		<FetchError error={access_error} />
	{:else}
		<main>
			<Container>
				{#if activeTab === 'roster'}
					{#await instructorListData}
						<Spinner />
						<strong>Loading instructor roster...</strong>
					{:then data}
						<InstructorList
							{data}
							admin={true}
							visible={activeTab === 'roster'}
							onEnrollmentChanged={fetch_instructor_list}
						/>
					{:catch error}
						<FetchError {error} />
					{/await}
				{:else if activeTab === 'templates'}
					{#await instructorListData}
						<Spinner />
						<strong>Loading class templates...</strong>
					{:then data}
						<ClassTemplates {data} visible={activeTab === 'templates'} />
					{:catch error}
						<FetchError {error} />
					{/await}
				{:else if activeTab === 'schedule'}
					{#await instructorListData}
						<Spinner />
						<strong>Loading schedule...</strong>
					{:then data}
						<Schedule {data} visible={activeTab === 'schedule'} />
					{:catch error}
						<FetchError {error} />
					{/await}
				{:else if activeTab === 'custom_event'}
					<CustomEvent
						data={resolvedInstructorListData}
						instructors_loading={resolvedInstructorListData === null &&
							instructorListError === null}
						instructors_error={instructorListError}
						visible={activeTab === 'custom_event'}
						on_created={() => {
							activeTab = 'schedule';
							window.location.hash = 'schedule';
						}}
					/>
				{/if}
			</Container>
		</main>
	{/if}
{:catch error}
	<FetchError {error} />
{/await}

<style>
	main {
		width: 100%;
		padding: 15px;
		margin: 0 auto;
		display: flex;
		flex-direction: row;
		justify-content: center;
		align-items: flex-start;
	}
</style>
