import Page from '../../routes/edu_lead/+page.svelte';

function mountEduLeadPage(roles: string[] = ['Education Lead']) {
	cy.clearLocalStorage();
	cy.intercept('GET', '**/whoami', {
		body: { fullname: 'Ada Lovelace', email: 'ada@example.com', roles }
	}).as('whoami');
	cy.intercept('GET', '**/instructor/list', {
		body: {
			enrollment_map: {},
			capabilities: [
				{
					id: 'cap1',
					neon_id: '123',
					name: 'Test Instructor',
					email: 'inst@example.com',
					active: true,
					classes: {}
				}
			],
			classes: []
		}
	}).as('instructorList');
	cy.intercept('GET', '**/edu_lead/schedule', {
		body: []
	}).as('eduLeadSchedule');
	cy.intercept('GET', '**/edu_lead/custom_event_options', {
		body: {
			areas: [
				{ id: 'area1', name: 'Woodshop' },
				{ id: 'area2', name: 'Metal Shop' }
			],
			clearance_codes: [
				{ id: 'cc1', code: 'WOD', name: 'Woodshop' },
				{ id: 'cc2', code: 'MET', name: 'Metal Shop' }
			],
			levels: ['Beginner Skills', 'Beginner Project', 'Intermediate']
		}
	}).as('customEventOptions');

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

	it('shows the custom event tab with area and clearance chip selectors', () => {
		mountEduLeadPage();

		cy.wait('@instructorList');
		cy.contains('a', 'Custom Event').click();
		cy.wait('@customEventOptions');
		cy.contains('Create a one-off event directly on the Schedule table.').should('be.visible');
		cy.contains('button', 'Use /techs event defaults').should('be.visible');
		cy.contains('button', 'Create Custom Event').should('be.visible');

		cy.get('#custom_event_age_requirement').should('have.value', '16+');
		cy.get('#custom_event_price')
			.closest('.input-group')
			.find('.input-group-text')
			.should('have.text', '$');
		cy.get('#custom_event_supply_cost')
			.closest('.input-group')
			.find('.input-group-text')
			.should('have.text', '$');
		cy.get('#custom_event_published')
			.closest('.form-check')
			.find('label.form-check-label')
			.should('have.text', 'Public / listed')
			.and('have.attr', 'for', 'custom_event_published');
		cy.contains('Prepopulates the instructor log form with tool clearance codes.').should(
			'be.visible'
		);
		cy.contains('Text shown in the class description.').should('be.visible');
		cy.get('#custom_event_category_info').should(
			'have.attr',
			'title',
			'Text shown over the class image on protohaven.org/events'
		);
		cy.get('#custom_event_level').select('Intermediate').should('have.value', 'Intermediate');

		cy.get('input[aria-label="Search areas"]').click().type('Wood');
		cy.contains('button.dropdown-item', 'Woodshop').click();
		cy.contains('.badge', 'Woodshop').should('be.visible');

		cy.get('input[aria-label="Search clearances"]').click().type('MET');
		cy.contains('button.dropdown-item', 'Metal Shop').click();
		cy.contains('.badge', 'Metal Shop').should('be.visible');

		cy.intercept('POST', '**/edu_lead/custom_event', {
			body: { valid: true, errors: [], success: true }
		}).as('createCustomEvent');
		cy.get('#custom_event_name').type('Custom Lathe Demo');
		cy.get('#custom_event_instructor').select('123');
		cy.get('#custom_event_start').type('2099-01-01T18:00');
		cy.contains('button', 'Create Custom Event').click();

		cy.wait('@createCustomEvent').its('request.body').should((body) => {
			expect(body.areas).to.deep.equal(['Woodshop']);
			expect(body.clearances).to.deep.equal(['Metal Shop']);
			expect(body.age_requirement).to.equal('16+');
			expect(body.level).to.equal('Intermediate');
		});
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
