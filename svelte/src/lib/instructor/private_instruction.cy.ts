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

describe('private instruction preferences', () => {
	it('loads clearance code options and current selections', () => {
		mountPrivateInstruction({
			options: [
				{ id: 'cc1', code: 'WOD', name: 'Woodshop' },
				{ id: 'cc2', code: 'MET', name: 'Metal Shop' }
			],
			selected: ['cc1'],
			airtable_id: 'cap1',
			neon_id: '123'
		});

		cy.get('input[type="checkbox"]').should('have.length', 2);
		cy.get('#private-instruction-cc1').should('be.checked');
		cy.get('#private-instruction-cc2').should('not.be.checked');
		cy.contains('Woodshop').should('be.visible');
		cy.contains('Metal Shop').should('be.visible');
	});

	it('saves the selected clearance code record IDs', () => {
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

		cy.get('#private-instruction-cc2').check();
		cy.contains('button', 'Save').click();
		cy.wait('@save').then((interception) => {
			expect(interception.request.body).to.deep.equal({
				private_instruction: ['cc1', 'cc2']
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
