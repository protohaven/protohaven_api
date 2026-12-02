import AreaLeads from './area_leads.svelte';

const areaLeads = {
	area_leads: {
		Woodshop: [{ name: 'Ada Lovelace', email: 'ada@example.com', shift: ['Sun', 'AM'] }],
		'Metal Shop': []
	},
	other_leads: {
		'Extra Area': [{ name: 'Grace Hopper', email: 'grace@example.com', shift: ['Mon', 'PM'] }]
	}
};

describe('techs area leads', () => {
	it('is hidden when not visible', () => {
		cy.mount(AreaLeads, { props: { visible: false } });
		cy.contains('Areas & Leads').should('not.exist');
	});

	it('shows assigned leads and additional contacts', () => {
		cy.intercept('GET', '**/techs/area_leads', { body: areaLeads }).as('areaLeads');

		cy.mount(AreaLeads, { props: { visible: true } });
		cy.wait('@areaLeads');

		cy.contains('th', 'Area').should('be.visible');
		cy.contains('th', 'Person').should('be.visible');
		cy.contains('th', 'Contact').should('be.visible');
		cy.contains('th', 'Shift').should('be.visible');

		cy.get('table').should('have.length', 2);

		cy.get('table')
			.first()
			.within(() => {
				cy.contains('Woodshop').should('be.visible');
				cy.contains('Ada Lovelace').should('be.visible');
				cy.contains('ada@example.com').should('be.visible');
				cy.contains('Sun AM').should('be.visible');
			});

		cy.contains('Additional Contacts').should('be.visible');
		cy.get('table')
			.eq(1)
			.within(() => {
				cy.contains('Extra Area').should('be.visible');
				cy.contains('Grace Hopper').should('be.visible');
				cy.contains('grace@example.com').should('be.visible');
				cy.contains('Mon PM').should('be.visible');
			});
	});

	it('shows an empty additional contacts table', () => {
		cy.intercept('GET', '**/techs/area_leads', {
			body: {
				area_leads: {
					Woodshop: [{ name: 'Ada Lovelace', email: 'ada@example.com', shift: ['Sun', 'AM'] }]
				},
				other_leads: {}
			}
		}).as('areaLeads');

		cy.mount(AreaLeads, { props: { visible: true } });
		cy.wait('@areaLeads');

		cy.get('table').eq(1).contains('No additional contacts found.').should('be.visible');
	});
});
