import LoggedHours from './logged_hours.svelte';

function mountLoggedHours(logs: Record<string, unknown>[]) {
	cy.intercept('GET', '**/instructor/logged_hours*', { body: { logs } }).as('fetch');
	cy.mount(LoggedHours, {
		props: {
			email: 'ada@example.com'
		}
	});
	cy.wait('@fetch');
}

describe('logged hours', () => {
	it('classifies an entry with no volunteer response as Paid', () => {
		mountLoggedHours([
			{
				timestamp: '2025-01-03T10:00:00',
				class_name: 'Woodworking 101',
				volunteer: ''
			}
		]);

		cy.contains('Woodworking 101').should('be.visible');
		cy.contains('span.badge.bg-info', 'Paid').should('be.visible');
		cy.contains('span.badge.bg-secondary', 'Unknown').should('not.exist');
	});

	it('classifies donated time as Volunteered', () => {
		mountLoggedHours([
			{
				timestamp: '2025-01-03T10:00:00',
				class_name: 'Metalworking 101',
				volunteer: 'Yes, please donate my time.'
			}
		]);

		cy.contains('Metalworking 101').should('be.visible');
		cy.contains('span.badge.bg-success', 'Volunteered').should('be.visible');
	});
});
