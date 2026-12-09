import Page from '../../routes/edu_lead/+page.svelte';

function mountEduLeadPage(roles: string[] = ['Education Lead']) {
	cy.clearLocalStorage();
	cy.intercept('GET', '**/whoami', {
		body: { fullname: 'Ada Lovelace', email: 'ada@example.com', roles }
	}).as('whoami');
	cy.intercept('GET', '**/instructor/list', {
		body: {
			enrollment_map: {},
			capabilities: [],
			classes: []
		}
	}).as('instructorList');
	cy.intercept('GET', '**/edu_lead/schedule', {
		body: []
	}).as('eduLeadSchedule');

	cy.window().then((win) => {
		win.location.hash = '#roster';
	});
	cy.mount(Page);
}

describe('education lead console', () => {
	it('shows the roster tab by default for education leads', () => {
		mountEduLeadPage();

		cy.contains('a', 'Roster').should('be.visible');
		cy.contains('a', 'Class Templates').should('be.visible');
		cy.wait('@instructorList');
		cy.contains('Instructor Roster').should('be.visible');
	});

	it('shows class templates when the class templates tab is selected', () => {
		mountEduLeadPage();

		cy.wait('@instructorList');
		cy.contains('a', 'Class Templates').click();
		cy.contains('This is a list of class').should('be.visible');
	});

	it('shows the schedule tab', () => {
		mountEduLeadPage();

		cy.wait('@instructorList');
		cy.contains('a', 'Schedule').click();
		cy.wait('@eduLeadSchedule');
		cy.contains('Pending classes').should('be.visible');
		cy.contains('Run post_classes via Cronicle').should('be.visible');
	});

	it('shows the custom event tab', () => {
		mountEduLeadPage();

		cy.wait('@instructorList');
		cy.contains('a', 'Custom Event').click();
		cy.contains('Create a one-off event directly on the Schedule table.').should('be.visible');
		cy.contains('button', 'Use /techs event defaults').should('be.visible');
		cy.contains('button', 'Create Custom Event').should('be.visible');
	});

	it('denies access to users without an admin role', () => {
		mountEduLeadPage([]);

		cy.contains('Access denied. You must have an admin role to view this page.').should(
			'be.visible'
		);
		cy.contains('Instructor Roster').should('not.exist');
	});

	it('allows shop tech leads to access education lead tools', () => {
		mountEduLeadPage(['Shop Tech Lead']);

		cy.wait('@instructorList');
		cy.contains('Instructor Roster').should('be.visible');
	});

	it('allows admins to access education lead tools', () => {
		mountEduLeadPage(['Admin']);

		cy.wait('@instructorList');
		cy.contains('Instructor Roster').should('be.visible');
	});
});
