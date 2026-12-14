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
			levels: ['Workshop', 'Beginner Project', 'Beginner Skills', 'Intermediate']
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
		cy.get('#custom_event_level').should('have.value', 'Workshop');
		cy.get('#custom_event_level option')
			.then(($opts) => Array.from($opts, (o) => o.textContent?.trim()))
			.should('deep.equal', [
				'Select level...',
				'Workshop',
				'Beginner Project',
				'Beginner Skills',
				'Intermediate'
			]);
		cy.get('#custom_event_level').select('Intermediate').should('have.value', 'Intermediate');

		cy.get('input[aria-label="Search areas"]').click().type('Wood');
		cy.contains('button.dropdown-item', 'Woodshop').click();
		cy.contains('.badge', 'Woodshop').should('be.visible');
		cy.get('input[aria-label="Search areas"]').should('not.be.focused');

		cy.get('input[aria-label="Search areas"]').click();
		cy.contains('button.dropdown-item', 'Metal Shop').should('be.visible').click();
		cy.contains('.badge', 'Metal Shop').should('be.visible');

		cy.get('input[aria-label="Search clearances"]').click().type('MET');
		cy.contains('button.dropdown-item', 'Metal Shop').click();
		cy.contains('.badge', 'Metal Shop').should('be.visible');
		cy.get('input[aria-label="Search clearances"]').should('not.be.focused');

		cy.get('input[aria-label="Search clearances"]').click();
		cy.contains('button.dropdown-item', 'Woodshop').should('be.visible');

		cy.intercept('POST', '**/edu_lead/custom_event', {
			body: { valid: true, errors: [], success: true }
		}).as('createCustomEvent');
		cy.get('#custom_event_name').type('Custom Lathe Demo');
		cy.get('#custom_event_instructor').select('123');
		cy.get('#custom_event_start').type('2099-01-01T18:00');
		cy.contains('button', 'Create Custom Event').click();

		cy.wait('@createCustomEvent')
			.its('request.body')
			.should((body) => {
				expect(body.areas).to.deep.equal(['Woodshop', 'Metal Shop']);
				expect(body.clearances).to.deep.equal(['Metal Shop']);
				expect(body.age_requirement).to.equal('16+');
				expect(body.level).to.equal('Intermediate');
			});
	});

	it('shows fillable custom event fields and separate spinners while async data loads', () => {
		let resolveInstructorList!: () => void;
		let resolveOptions!: () => void;

		cy.clearLocalStorage();
		cy.intercept('GET', '**/whoami', {
			body: { fullname: 'Ada Lovelace', email: 'ada@example.com', roles: ['Education Lead'] }
		}).as('whoami');
		cy.intercept('GET', '**/instructor/list', (req) => {
			return new Promise<void>((resolve) => {
				resolveInstructorList = () => {
					req.reply({
						body: {
							enrollment_map: {},
							capabilities: [{ neon_id: '123', name: 'Grace Hopper', email: 'grace@example.com' }],
							classes: []
						}
					});
					resolve();
				};
			});
		}).as('delayedInstructorList');
		cy.intercept('GET', '**/edu_lead/custom_event_options', (req) => {
			return new Promise<void>((resolve) => {
				resolveOptions = () => {
					req.reply({
						body: {
							areas: [{ id: 'area1', name: 'Woodshop' }],
							clearance_codes: [{ id: 'cc1', code: 'WOD', name: 'Woodshop' }],
							levels: ['Workshop', 'Beginner Project', 'Beginner Skills', 'Intermediate']
						}
					});
					resolve();
				};
			});
		}).as('delayedCustomEventOptions');

		cy.window().then((win) => {
			win.location.hash = '#custom_event';
		});
		cy.mount(Page);
		cy.wait('@whoami');

		cy.contains('Loading custom event form...').should('not.exist');
		cy.get('#custom_event_name').should('be.visible').type('Open Shop Night');
		cy.get('select#custom_event_level')
			.should('have.value', 'Workshop')
			.select('Intermediate')
			.should('have.value', 'Intermediate');

		cy.get('[aria-label="Loading instructors..."]').should('be.visible');
		cy.get('[aria-label="Loading areas..."]').should('be.visible');
		cy.get('[aria-label="Loading clearances..."]').should('be.visible');

		cy.then(() => resolveOptions());
		cy.wait('@delayedCustomEventOptions');
		cy.get('[aria-label="Loading areas..."]').should('not.exist');
		cy.get('[aria-label="Loading clearances..."]').should('not.exist');
		cy.get('input[aria-label="Search areas"]').should('be.visible');
		cy.get('input[aria-label="Search clearances"]').should('be.visible');
		cy.get('[aria-label="Loading instructors..."]').should('be.visible');

		cy.then(() => resolveInstructorList());
		cy.wait('@delayedInstructorList');
		cy.get('[aria-label="Loading instructors..."]').should('not.exist');
		cy.get('select#custom_event_instructor')
			.should('be.visible')
			.select('123')
			.should('have.value', '123');
		cy.get('#custom_event_name').should('have.value', 'Open Shop Night');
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
