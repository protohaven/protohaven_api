import Page from '../../routes/instructor/+page.svelte';

function mountInstructorPage(
	profile: Record<string, unknown>,
	roles: string[] = [],
	wikiDocs: Record<string, unknown> = {
		issues: [],
		counts: { missing: 0, duplicate: 0, needs_approval: 0 },
		total_issues: 0,
		approvals_url: 'https://wiki.protohaven.org/approvals'
	}
) {
	cy.clearLocalStorage();
	cy.intercept('GET', '**/whoami', {
		body: { fullname: 'Ada Lovelace', email: 'ada@example.com', roles }
	}).as('whoami');
	cy.intercept('GET', '**/instructor/about*', { body: profile }).as('about');
	cy.intercept('GET', '**/instructor/submissions*', { body: {} }).as('submissions');
	cy.intercept('GET', '**/instructor/logged_hours*', {
		body: {
			logs: [
				{
					timestamp: '2025-01-03T10:00:00',
					class_name: 'Metalworking 101',
					class_date: '2025-01-03',
					hours: '4',
					clearances: '',
					tools: 'Metal Chopsaw',
					students_passed: 'student@example.com',
					volunteer: 'Yes'
				}
			]
		}
	}).as('loggedHours');
	cy.intercept('GET', '**/instructor/class_details*', {
		body: { schedule: [] }
	}).as('classDetails');
	cy.intercept('GET', '**/instructor/wiki_docs*', { body: wikiDocs }).as('wikiDocs');
	cy.intercept('GET', '**/instructor/log_form?*', {
		body: {
			instructor: { name: 'Ada Lovelace', email: 'ada@example.com' },
			fallback_url: 'https://docs.google.com/forms/d/e/abc/viewform',
			hours: ['1', '2'],
			session_types: ['Nope, just a single session class'],
			session_type_defaults: { single: 'Nope, just a single session class' },
			tool_areas: [],
			feedback: [],
			classes: []
		}
	}).as('logForm');
	cy.intercept('GET', '**/instructor/private_instruction*', {
		body: {
			options: [
				{ id: 'cc1', code: 'WOD', name: 'Woodshop' },
				{ id: 'cc2', code: 'MET', name: 'Metal Shop' }
			],
			selected: ['cc1'],
			airtable_id: 'cap1',
			neon_id: '123'
		}
	}).as('privateInstruction');
	cy.window().then((win) => {
		win.location.hash = '#classes';
	});
	cy.mount(Page);
}

describe('instructor dashboard', () => {
	it('shows an Admin Console button for education leads', () => {
		mountInstructorPage({}, ['Education Lead']);

		cy.contains('a', 'Admin Console').should('be.visible').and('have.attr', 'href', '/edu_lead');
	});

	it('shows an Admin Console button for shop tech leads', () => {
		mountInstructorPage({}, ['Shop Tech Lead']);

		cy.contains('a', 'Admin Console').should('be.visible').and('have.attr', 'href', '/edu_lead');
	});

	it('does not show an Admin Console button for non-admin instructors', () => {
		mountInstructorPage({}, []);

		cy.wait('@whoami');
		cy.contains('Admin Console').should('not.exist');
	});

	it('shows a warning icon on the profile tab when onboarding is incomplete', () => {
		mountInstructorPage({
			active_membership: 'OK',
			capabilities_listed: 'OK',
			paperwork: 'missing',
			discord_user: 'OK'
		});

		cy.get('i.bi-exclamation-triangle').should('be.visible');
		cy.get('i.bi-check-all').should('not.exist');
	});

	it('shows a check-all icon on the profile tab when onboarding is complete', () => {
		mountInstructorPage({
			active_membership: 'OK',
			capabilities_listed: 'OK',
			paperwork: 'OK',
			discord_user: 'OK'
		});

		cy.get('i.bi-check-all').should('be.visible');
		cy.get('i.bi-exclamation-triangle').should('not.exist');
	});

	it('shows private instruction preferences', () => {
		mountInstructorPage({
			active_membership: 'OK',
			capabilities_listed: 'OK',
			paperwork: 'OK',
			discord_user: 'OK'
		});

		cy.get('a[href="#private_instruction"]').click();
		cy.wait('@privateInstruction');

		cy.contains(
			'Select the tools you are able and willing to provide private instruction on.'
		).should('be.visible');
		cy.get('input[aria-label="Search private instruction tools"]').should('be.visible');
		cy.contains('.badge', 'Woodshop').should('be.visible');
		cy.contains('.badge', 'Metal Shop').should('not.exist');
	});

	it('shows read-only logged hours with a submission callout', () => {
		mountInstructorPage({
			email: 'ada@example.com',
			active_membership: 'OK',
			capabilities_listed: 'OK',
			paperwork: 'OK',
			discord_user: 'OK'
		});

		cy.contains('a', 'Logged Hours').click();
		cy.wait('@loggedHours');

		cy.contains('Only logs matching your instructor email,').should('be.visible');
		cy.contains('ada@example.com').should('be.visible');
		cy.contains('Metalworking 101').should('be.visible');
		cy.contains('Metal Chopsaw').should('be.visible');
		cy.contains('student@example.com').should('be.visible');
		cy.contains('span.badge.bg-success', 'Volunteered').should('be.visible');
	});

	it('shows wiki documentation reminders linking to wiki approvals', () => {
		mountInstructorPage({ email: 'ada@example.com' }, [], {
			clearances: ['LS'],
			issues: [
				{
					code: 'LS',
					name: 'LS: Laser',
					kind: 'tool_tutorial',
					label: 'Tool tutorial',
					category: 'needs_approval',
					message: 'not yet approved (1 of 2 approvals given)',
					url: 'https://wiki.protohaven.org/books/tool-guides/page/laser'
				}
			],
			counts: { missing: 0, duplicate: 0, needs_approval: 1 },
			total_issues: 1,
			approvals_url: 'https://wiki.protohaven.org/approvals'
		});

		cy.wait('@wikiDocs');
		cy.get('.wiki-docs-callout').should('be.visible').and('contain', '1 doc needs approval');
		cy.get('.wiki-docs-link')
			.should('be.visible')
			.and('have.attr', 'href', 'https://wiki.protohaven.org/approvals');

		// The reminder follows the instructor across dashboard tabs
		cy.contains('a', 'Logged Hours').click();
		cy.get('.wiki-docs-callout').should('be.visible');
	});

	it('hides the wiki documentation reminder when nothing needs attention', () => {
		mountInstructorPage({ email: 'ada@example.com' }, []);
		cy.wait('@wikiDocs');
		cy.get('.wiki-docs-callout').should('not.exist');
	});

	it('shows the instructor log form tab', () => {
		mountInstructorPage({ email: 'ada@example.com' }, []);

		cy.contains('a', 'Submit Log').click();
		cy.wait('@logForm');
		cy.contains('Submit Class Log').should('be.visible');
		// The instructor's own details come from the page header, not the form
		cy.contains('Logging as').should('not.exist');
		cy.contains('a', 'open the old Google Form instead')
			.should('be.visible')
			.and('have.attr', 'href')
			.and('contain', 'docs.google.com/forms');
	});

	it('no longer links to the Google Forms from the navbar', () => {
		mountInstructorPage({
			active_membership: 'OK',
			capabilities_listed: 'OK',
			paperwork: 'OK',
			discord_user: 'OK'
		});

		// Both are covered by the Submit Log tab now
		cy.contains('a', 'Log Form (Blank)').should('not.exist');
		cy.contains('a', 'Private Instruction Log').should('not.exist');
		cy.get('.navbar').should('not.contain', 'docs.google.com');
		// The wiki link and login remain
		cy.contains('a', 'Wiki/Help').should('be.visible');
	});
});
