import AreaLeads from './area_leads.svelte';

const areaLeads = {
	area_leads: {
		Woodshop: [
			{ neon_id: 1, name: 'Ada Lovelace', email: 'ada@example.com', shift: ['Sun', 'AM'] }
		],
		'Metal Shop': []
	},
	other_leads: {
		'Extra Area': [
			{ neon_id: 2, name: 'Grace Hopper', email: 'grace@example.com', shift: ['Mon', 'PM'] }
		]
	}
};

const lead = { roles: ['Shop Tech Lead'] };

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

	it('hides the remove link from non-leads', () => {
		cy.intercept('GET', '**/techs/area_leads', { body: areaLeads }).as('areaLeads');

		cy.mount(AreaLeads, {
			props: { visible: true, user: { roles: ['Shop Tech'] } }
		});
		cy.wait('@areaLeads');

		cy.contains('Ada Lovelace').should('be.visible');
		cy.contains('button', 'Remove').should('not.exist');
	});

	it('removes an area lead for leads', () => {
		cy.intercept('GET', '**/techs/area_leads', { body: areaLeads }).as('areaLeads');
		cy.intercept('POST', '**/techs/area_leads/remove', { body: { status: 'ok' } }).as('remove');

		cy.mount(AreaLeads, { props: { visible: true, user: lead } });
		cy.wait('@areaLeads');

		// One link per person; areas without a lead have none
		cy.get('table').first().contains('button', 'Remove').should('have.length', 1);
		cy.get('button[aria-label="Remove Ada Lovelace as area lead for Woodshop"]').click();

		cy.wait('@remove').then((interception) => {
			expect(interception.request.body).to.deep.equal({ neon_id: 1, area: 'Woodshop' });
		});
		// A toast confirms the removal, and the table reloads
		cy.get('.toast')
			.should('be.visible')
			.and('contain', 'Area lead removed')
			.and('contain', 'Ada Lovelace removed as area lead for Woodshop');
		cy.wait('@areaLeads');
	});

	it('surfaces an error when a removal fails', () => {
		cy.intercept('GET', '**/techs/area_leads', { body: areaLeads }).as('areaLeads');
		cy.intercept('POST', '**/techs/area_leads/remove', {
			statusCode: 400,
			body: 'Neon account 1 is not an area lead for Woodshop'
		}).as('remove');

		cy.mount(AreaLeads, { props: { visible: true, user: lead } });
		cy.wait('@areaLeads');

		cy.contains('Additional Contacts').should('be.visible');
		cy.get('button[aria-label="Remove Grace Hopper as area lead for Extra Area"]').click();
		cy.wait('@remove');

		cy.get('.toast')
			.should('be.visible')
			.and('contain', 'Error')
			.and('contain', 'Failed to remove Grace Hopper from Extra Area');
	});
});
