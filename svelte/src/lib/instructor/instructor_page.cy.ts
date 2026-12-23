import Page from '../../routes/instructor/+page.svelte';

const LOG_FORM_CLASS = {
	schedule_id: 'rec1',
	name: 'Woodworking Basics',
	sessions: [{ start: '2025-01-08T10:00:00-05:00', end: '2025-01-08T13:00:00-05:00', hours: 3 }],
	tools: [],
	volunteer: false,
	logged: [],
	prefill: 'https://docs.google.com/forms/d/e/abc/viewform'
};

function mountInstructorPage(
	profile: Record<string, unknown>,
	roles: string[] = [],
	wikiDocs: Record<string, unknown> = {
		issues: [],
		counts: { missing: 0, duplicate: 0, needs_approval: 0 },
		total_issues: 0,
		approvals_url: 'https://wiki.protohaven.org/approvals'
	},
	schedule: Record<string, unknown>[] = []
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
		body: { schedule }
	}).as('classDetails');
	cy.intercept('GET', '**/instructor/class/attendees*', { body: [] }).as('attendees');
	cy.intercept('GET', '**/instructor/class/neon_state*', {
		body: { publishEvent: true, archived: false }
	}).as('eventState');
	cy.intercept('GET', '**/instructor/wiki_docs*', { body: wikiDocs }).as('wikiDocs');
	cy.intercept('GET', '**/instructor/log_form?*', (req) => {
		// Like the real endpoint, echo back the class asked for by schedule_id
		const wanted = new URL(req.url).searchParams.get('schedule_id');
		req.reply({
			body: {
				instructor: { name: 'Ada Lovelace', email: 'ada@example.com' },
				fallback_url: 'https://docs.google.com/forms/d/e/abc/viewform',
				hours: ['1', '2', '3'],
				session_types: ['Nope, just a single session class'],
				session_type_defaults: { single: 'Nope, just a single session class' },
				tool_areas: [],
				feedback: [],
				classes: wanted === 'rec1' ? [LOG_FORM_CLASS] : []
			}
		});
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

	it("opens the Submit Log tab from a class' Actions menu, prefilled", () => {
		cy.window().then((win) => {
			cy.stub(win, 'open').as('windowOpen');
		});
		mountInstructorPage({ email: 'ada@example.com' }, [], undefined, [
			{
				schedule_id: 'rec1',
				name: 'Woodworking Basics',
				sessions: [['2025-01-08T10:00:00-05:00', '2025-01-08T13:00:00-05:00']],
				clearances: ['LS'],
				event_id: 'EVT1',
				capacity: 6,
				supply_state: 'Supplies Confirmed',
				volunteer: false,
				confirmed: '2025-01-01T00:00:00-05:00'
			}
		]);
		cy.wait('@classDetails');

		cy.contains('button', 'Actions').click();
		// The dropdown item, not the navbar's Submit Log tab link
		cy.contains('.dropdown-item', 'Submit Log').click();

		// The dashboard's own Submit Log tab replaces the Google Form
		cy.get('@windowOpen').should('not.have.been.called');
		cy.wait('@logForm').its('request.url').should('include', 'schedule_id=rec1');
		cy.wait('@attendees');
		cy.contains('Submit Class Log').should('be.visible');
		cy.get('select#log-class').should('have.value', 'rec1');
		// ...prefilled for that class
		cy.get('input#log-name').should('have.value', 'Woodworking Basics');
		cy.get('input#log-date').should('have.value', '2025-01-08');
		cy.get('select#log-hours').should('have.value', '3');
	});

	it('starts from a blank log when the tab is opened from the nav', () => {
		mountInstructorPage({ email: 'ada@example.com' }, []);

		cy.contains('a', 'Submit Log').click();
		cy.wait('@logForm');
		cy.get('select#log-class').should('have.value', '');
		cy.get('input#log-name').should('have.value', '');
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
