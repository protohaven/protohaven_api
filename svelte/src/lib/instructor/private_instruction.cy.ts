import PrivateInstruction from './private_instruction.svelte';

function mountPrivateInstruction(data: Record<string, unknown>) {
	cy.intercept('GET', '**/instructor/private_instruction*', { body: data }).as('fetch');
	cy.mount(PrivateInstruction, {
		props: {
			email: 'ada@example.com'
		}
	});
	cy.wait('@fetch');
}

function searchInput() {
	return cy.get('input[aria-label="Search private instruction tools"]');
}

describe('private instruction preferences', () => {
	it('loads clearance code options and current selections as chips', () => {
		mountPrivateInstruction({
			options: [
				{ id: 'cc1', code: 'WOD', name: 'Woodshop' },
				{ id: 'cc2', code: 'MET', name: 'Metal Shop' }
			],
			selected: ['cc1'],
			airtable_id: 'cap1',
			neon_id: '123'
		});

		cy.get('input[type="checkbox"]').should('not.exist');
		searchInput().should('be.visible');
		cy.contains('.badge', 'Woodshop').should('be.visible');
		cy.contains('.badge', 'Metal Shop').should('not.exist');
	});

	it('adds an option from the searchable dropdown and saves it', () => {
		cy.intercept('POST', '**/instructor/private_instruction*', {
			body: { success: true }
		}).as('save');
		mountPrivateInstruction({
			options: [
				{ id: 'cc1', code: 'WOD', name: 'Woodshop' },
				{ id: 'cc2', code: 'MET', name: 'Metal Shop' }
			],
			selected: ['cc1'],
			airtable_id: 'cap1',
			neon_id: '123'
		});

		searchInput().type('Metal');
		cy.contains('button', 'Metal Shop').click();
		cy.contains('.badge', 'Metal Shop').should('be.visible');
		cy.contains('button', 'Save').click();
		cy.wait('@save').then((interception) => {
			expect(interception.request.body).to.deep.equal({
				private_instruction: ['cc1', 'cc2']
			});
		});
		cy.contains('Private instruction preferences saved.').should('be.visible');
	});

	it('removes a selected chip and saves the remaining IDs', () => {
		cy.intercept('POST', '**/instructor/private_instruction*', {
			body: { success: true }
		}).as('save');
		mountPrivateInstruction({
			options: [
				{ id: 'cc1', code: 'WOD', name: 'Woodshop' },
				{ id: 'cc2', code: 'MET', name: 'Metal Shop' }
			],
			selected: ['cc1', 'cc2'],
			airtable_id: 'cap1',
			neon_id: '123'
		});

		cy.contains('.badge', 'Woodshop').should('be.visible');
		cy.get('button[aria-label="Remove Woodshop"]').click();
		cy.contains('.badge', 'Woodshop').should('not.exist');
		cy.contains('.badge', 'Metal Shop').should('be.visible');
		cy.contains('button', 'Save').click();
		cy.wait('@save').then((interception) => {
			expect(interception.request.body).to.deep.equal({
				private_instruction: ['cc2']
			});
		});
		cy.contains('Private instruction preferences saved.').should('be.visible');
	});

	it('shows a warning when no capabilities record exists', () => {
		mountPrivateInstruction({
			options: [{ id: 'cc1', code: 'WOD', name: 'Woodshop' }],
			selected: [],
			airtable_id: null,
			neon_id: '123'
		});

		cy.contains('No Instructor Capabilities record was found in Airtable for your account').should(
			'be.visible'
		);
		cy.contains('button', 'Save').should('not.exist');
	});
});
