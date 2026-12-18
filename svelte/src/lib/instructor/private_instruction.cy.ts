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
				{ id: 'cc1', code: 'WOD', name: 'Woodshop', area: 'Woodshop' },
				{ id: 'cc2', code: 'MET', name: 'Metal Shop', area: 'Metal Shop' }
			],
			selected: ['cc1'],
			airtable_id: 'cap1',
			neon_id: '123'
		});

		cy.get('input[type="checkbox"]').should('not.exist');
		searchInput().should('be.visible');
		cy.contains('.badge', 'Woodshop').should('be.visible');
		cy.contains('.badge', 'Metal Shop').should('not.exist');

		searchInput().focus();
		cy.contains('.dropdown-item', 'Metal Shop').should('be.visible');
		cy.contains('.dropdown-item', 'Woodshop').should('not.exist');
	});

	it('adds an option from the searchable dropdown and saves it', () => {
		cy.intercept('POST', '**/instructor/private_instruction*', {
			body: { success: true }
		}).as('save');
		mountPrivateInstruction({
			options: [
				{ id: 'cc1', code: 'WOD', name: 'Woodshop', area: 'Woodshop' },
				{ id: 'cc2', code: 'MET', name: 'Metal Shop', area: 'Metal Shop' }
			],
			selected: ['cc1'],
			airtable_id: 'cap1',
			neon_id: '123'
		});

		searchInput().type('Metal');
		// A slow click (mousedown, pause, then click) used to close the dropdown before the
		// click event reached the option, so the chip was never added.
		cy.contains('button', 'Metal Shop').trigger('mousedown').wait(150).click();
		cy.contains('.badge', 'Metal Shop').should('be.visible');
		cy.contains('button', 'Save').click();
		cy.wait('@save').then((interception) => {
			expect(interception.request.body).to.deep.equal({
				private_instruction: ['cc1', 'cc2']
			});
		});
		cy.contains('Private instruction preferences saved.').should('be.visible');
	});

	it('groups selected chips by area and sorts areas and chips alphabetically', () => {
		mountPrivateInstruction({
			options: [
				{ id: 'cc1', code: 'WOD', name: 'Woodshop', area: 'Woodshop' },
				{ id: 'cc2', code: 'MET', name: 'Metal Shop', area: 'Metal Shop' },
				{ id: 'cc3', code: 'LS1', name: 'Laser 1', area: 'Digital Fabrication' },
				{ id: 'cc4', code: 'LS2', name: 'Laser 2', area: 'Digital Fabrication' }
			],
			selected: ['cc4', 'cc1', 'cc3', 'cc2'],
			airtable_id: 'cap1',
			neon_id: '123'
		});

		cy.get('.private-instruction-areas > div').should('have.length', 3);
		cy.get('.private-instruction-areas h4').then((headers) => {
			expect([...headers].map((h) => h.textContent?.trim())).to.deep.equal([
				'Digital Fabrication',
				'Metal Shop',
				'Woodshop'
			]);
		});
		cy.get('.private-instruction-areas > div')
			.eq(0)
			.within(() => {
				cy.get('.badge').then((chips) => {
					expect(
						[...chips].map((chip) => chip.textContent?.replace(/\s+/g, ' ').trim())
					).to.deep.equal(['Laser 1 (LS1)', 'Laser 2 (LS2)']);
				});
			});
	});

	it('removes a selected chip and saves the remaining IDs', () => {
		cy.intercept('POST', '**/instructor/private_instruction*', {
			body: { success: true }
		}).as('save');
		mountPrivateInstruction({
			options: [
				{ id: 'cc1', code: 'WOD', name: 'Woodshop', area: 'Woodshop' },
				{ id: 'cc2', code: 'MET', name: 'Metal Shop', area: 'Metal Shop' }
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
			options: [{ id: 'cc1', code: 'WOD', name: 'Woodshop', area: 'Woodshop' }],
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
