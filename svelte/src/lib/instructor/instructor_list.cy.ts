import InstructorList from './instructor_list.svelte';
import type { InstructorListData } from './types';

function mountList(data: InstructorListData) {
	cy.mount(InstructorList, {
		props: {
			visible: true,
			admin: true,
			data,
			onEnrollmentChanged: () => undefined
		}
	});
}

const data: InstructorListData = {
	enrollment_map: {
		'neon-bob': 'Bob Incomplete',
		'neon-carol': 'Carol Complete',
		ghost: 'Ghost Enrolled'
	},
	capabilities: [
		{
			id: 'cap-carol',
			name: 'Carol Complete',
			email: 'carol@example.com',
			neon_id: 'neon-carol',
			active: true,
			w9: 'w9-file',
			direct_deposit: 'dd-file',
			bio: 'A bio',
			profile_pic: 'pic-url',
			classes: {},
			private_instruction_names: ['Woodshop', 'Metal Shop']
		},
		{
			id: 'cap-alice',
			name: 'Alice Missing Neon',
			email: 'alice@example.com',
			neon_id: null,
			active: true,
			classes: {}
		},
		{
			id: 'cap-bob',
			name: 'Bob Incomplete',
			email: 'bob@example.com',
			neon_id: 'neon-bob',
			active: true,
			w9: '',
			direct_deposit: '',
			bio: '',
			profile_pic: '',
			classes: {},
			private_instruction_names: ['Metal Shop']
		}
	]
};

describe('instructor roster', () => {
	it('sorts instructors alphabetically by default', () => {
		mountList(data);

		cy.get('tbody tr').eq(0).should('contain', 'Alice Missing Neon');
		cy.get('tbody tr').eq(1).should('contain', 'Bob Incomplete');
		cy.get('tbody tr').eq(2).should('contain', 'Carol Complete');
	});

	it('stacks roster rows on mobile instead of requiring horizontal scroll', () => {
		cy.viewport(390, 844);
		mountList(data);

		cy.get('.instructor-roster-table tbody td').first().should('have.css', 'display', 'block');
		cy.get('.instructor-roster-table').then(($table) => {
			expect($table[0].scrollWidth).to.be.at.most($table[0].clientWidth);
		});
	});

	it('highlights instructors missing a Neon account or enrollment', () => {
		mountList(data);

		cy.contains('.alert-danger', 'Alice Missing Neon').should('be.visible');
		cy.contains('.alert-warning', 'Ghost Enrolled').should('be.visible');
		cy.contains('tr', 'Alice Missing Neon').should('have.class', 'table-warning');
	});

	it('shows missing paperwork badges and roster links', () => {
		mountList(data);

		cy.contains('tr', 'Bob Incomplete').within(() => {
			cy.contains('No W9').should('be.visible');
			cy.contains('No DD').should('be.visible');
			cy.contains('No pic/bio').should('be.visible');
		});

		cy.contains('tr', 'Carol Complete').within(() => {
			cy.contains('No W9').should('not.exist');
			cy.contains('No DD').should('not.exist');
			cy.contains('No pic/bio').should('not.exist');
			cy.contains('Woodshop').should('be.visible');
			cy.contains('Metal Shop').should('be.visible');
			cy.contains('View Page').should('have.attr', 'href', '/instructor?email=carol%40example.com');
			cy.contains('Neon CRM').should(
				'have.attr',
				'href',
				'https://protohaven.app.neoncrm.com/admin/accounts/neon-carol'
			);
		});
	});

	it('filters the roster by instructor name', () => {
		mountList(data);

		cy.get('input[aria-label="Filter by instructor name"]').type('carol');
		cy.contains('tr', 'Carol Complete').should('be.visible');
		cy.contains('tr', 'Alice Missing Neon').should('not.exist');
		cy.contains('tr', 'Bob Incomplete').should('not.exist');
	});

	it('filters the roster by private instruction clearance', () => {
		mountList(data);

		cy.get('select[aria-label="Filter by private instruction clearance"]').select('Woodshop');
		cy.contains('tr', 'Carol Complete').should('be.visible');
		cy.contains('tr', 'Bob Incomplete').should('not.exist');

		cy.get('select[aria-label="Filter by private instruction clearance"]').select('Metal Shop');
		cy.contains('tr', 'Bob Incomplete').should('be.visible');
		cy.contains('tr', 'Carol Complete').should('be.visible');
	});
});
