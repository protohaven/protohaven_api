import ClassScheduler from './class_scheduler.svelte';

const templates = {
	'rec-laser': {
		class_id: 'rec-laser',
		name: 'Laser 101',
		hours: [3],
		capacity: 4,
		price: 50,
		period: 14,
		areas: ['Laser'],
		clearances: [],
		approved: true,
		schedulable: true
	},
	'rec-wood': {
		class_id: 'rec-wood',
		name: 'Woodshop 101',
		hours: [2],
		capacity: 6,
		price: 60,
		period: 7,
		areas: ['Woodshop'],
		clearances: [],
		approved: false,
		schedulable: false
	}
};

const instructors = [
	{ neon_id: 'n2', name: 'Zed Zulu', email: 'zed@example.com' },
	{ neon_id: 'n1', name: 'Ada Lovelace', email: 'ada@example.com' }
];

function mountClassScheduler() {
	cy.intercept('POST', '**/edu_lead/validate*', {
		body: { valid: true, errors: [] }
	}).as('validate');

	cy.mount(ClassScheduler, {
		props: {
			open: true,
			templates,
			instructors
		}
	});
}

describe('education lead class scheduler', () => {
	it('shows class names in the toggle instead of Airtable record IDs', () => {
		mountClassScheduler();

		cy.contains('button', '2 instructor(s)').click();
		cy.contains('Ada Lovelace').click();
		cy.contains('button', '2 option(s)').click();
		cy.contains('button', 'Laser 101').click();
		cy.get('.dropdown-toggle').should('contain', 'Laser 101');
		cy.get('.dropdown-toggle').should('not.contain', 'rec-laser');
	});

	it('sorts instructor and class dropdown entries alphabetically', () => {
		mountClassScheduler();

		cy.contains('button', '2 instructor(s)').click();
		cy.get('.dropdown-menu.show .dropdown-item').then((items) => {
			expect(items.eq(0)).to.contain('Ada Lovelace');
			expect(items.eq(1)).to.contain('Zed Zulu');
		});
		cy.contains('Ada Lovelace').click();

		cy.contains('button', '2 option(s)').click();
		cy.get('.dropdown-menu.show .dropdown-item').then((items) => {
			expect(items.eq(0)).to.contain('Laser 101');
			expect(items.eq(1)).to.contain('Woodshop 101');
		});
	});

	it('shows Airtable-derived hover hints on class status badges', () => {
		mountClassScheduler();

		cy.contains('button', '2 instructor(s)').click();
		cy.contains('Ada Lovelace').click();
		cy.contains('button', '2 option(s)').click();
		cy.contains('.badge', 'Not schedulable by instructors').should(
			'have.attr',
			'title',
			"This badge is shown when the Airtable Class Templates 'Schedulable' checkbox is unchecked."
		);
		cy.contains('.badge', 'Not approved').should(
			'have.attr',
			'title',
			"This badge is shown when the Airtable Class Templates 'Approved' checkbox is unchecked."
		);
	});
});
