import ToolState from './tool_state.svelte';

const toolState = [
	{
		name: 'Band Saw',
		code: 'BS',
		clearance_code: 'BS',
		reservable: true,
		status: 'Green (fully operational)',
		message: 'Running well',
		date: '2025-01-01',
		modified: 2,
		area: ['Woodshop']
	},
	{
		name: 'Drill Press',
		code: 'DP',
		clearance_code: 'DP',
		reservable: true,
		status: 'Red (non-functional or unsafe)',
		message: 'Down for repairs',
		date: '2025-01-02',
		modified: 10,
		area: ['Metal Shop']
	}
];

const docsState = {
	by_code: {
		BS: {
			clearance: [
				{
					url: 'https://wiki.example.com/bandsaw-clearance',
					approved_revision: false,
					thresh: 2,
					approvals: { one: {} }
				}
			],
			tool_tutorial: [
				{
					url: 'https://wiki.example.com/bandsaw-tutorial',
					approved_revision: true,
					thresh: 0,
					approvals: {}
				}
			]
		},
		DP: {
			clearance_not_found_url: 'https://wiki.example.com/dp-clearance',
			tool_tutorial_not_found_url: 'https://wiki.example.com/dp-tutorial'
		}
	}
};

function mountToolState(
	tools: Record<string, unknown>[] = toolState,
	docs: Record<string, unknown> = docsState
) {
	cy.intercept('GET', '**/techs/tool_state', { body: tools }).as('toolState');
	cy.intercept('GET', '**/techs/docs_state', { body: docs }).as('docsState');

	cy.mount(ToolState, {
		props: {
			visible: true
		}
	});
	cy.wait('@toolState');
	cy.wait('@docsState');
}

function toolHeaders() {
	return cy
		.get('.card .card-header')
		.then((els) =>
			[...els]
				.map((el) => el.textContent || '')
				.filter((t) => !t.includes('Tool Maintenance State'))
		);
}

describe('techs tool state', () => {
	it('shows stacked completion charts for tools and docs', () => {
		mountToolState();

		cy.get('.tool-state-charts').should('be.visible');
		cy.get('[aria-label="Tool states stacked bar chart"] [title="Red: 1"]').should('exist');
		cy.get('[aria-label="Tool states stacked bar chart"] [title="Green: 1"]').should('exist');
		cy.get(
			'[aria-label="Tool documentation states stacked bar chart"] [title="Missing: 2"]'
		).should('exist');
		cy.get(
			'[aria-label="Tool documentation states stacked bar chart"] [title="No approval: 1"]'
		).should('exist');
		cy.get(
			'[aria-label="Tool documentation states stacked bar chart"] [title="Approved: 1"]'
		).should('exist');
		cy.get(
			'[aria-label="Tool documentation states stacked bar chart"] [title="Unexpected clearance: 0"]'
		).should('exist');
	});

	it('loads tool state and shows a history link for each tool', () => {
		mountToolState();

		cy.contains('Band Saw').should('be.visible');
		cy.contains('Drill Press').should('be.visible');
		cy.get('a[href*="filter_Tool Name=Band Saw"]')
			.should('have.length', 1)
			.and('contain', 'history');
		cy.get('a[href*="filter_Tool Name=Drill Press"]')
			.should('have.length', 1)
			.and('contain', 'history');
	});

	it('shows guide and clearance documentation status with wiki links', () => {
		mountToolState();

		cy.contains('a', 'page missing 1 approval(s)')
			.should('be.visible')
			.and('have.attr', 'href', 'https://wiki.example.com/bandsaw-clearance');
		cy.contains('a', 'approved')
			.should('be.visible')
			.and('have.attr', 'href', 'https://wiki.example.com/bandsaw-tutorial');
		cy.contains('a', 'missing')
			.should('be.visible')
			.and('have.attr', 'href', 'https://wiki.example.com/dp-clearance');
	});

	it('sorts tools by name and urgency', () => {
		mountToolState();

		// Default urgency sort puts the red tool first.
		toolHeaders().should((headers) => {
			expect(headers[0]).to.include('Drill Press');
			expect(headers[1]).to.include('Band Saw');
		});

		cy.contains('button', 'Sort by Urgency (red/yellow/blue/green)').click();
		cy.contains('By Name').click();
		toolHeaders().should((headers) => {
			expect(headers[0]).to.include('Band Saw');
			expect(headers[1]).to.include('Drill Press');
		});
	});

	it('sorts tools by time in state', () => {
		mountToolState();

		cy.contains('button', 'Sort by Urgency (red/yellow/blue/green)').click();
		cy.contains('Longest time in State').click();
		toolHeaders().should((headers) => {
			expect(headers[0]).to.include('Drill Press');
			expect(headers[1]).to.include('Band Saw');
		});

		cy.contains('button', 'Sort by Longest time in State').click();
		cy.contains('Shortest time in State').click();
		toolHeaders().should((headers) => {
			expect(headers[0]).to.include('Band Saw');
			expect(headers[1]).to.include('Drill Press');
		});
	});

	it('filters tools by area', () => {
		mountToolState();

		cy.contains('button', 'Show All Areas').click();
		cy.contains('Metal Shop').click();
		cy.contains('Drill Press').should('be.visible');
		cy.contains('Band Saw').should('not.exist');
	});

	it('omits missing doc indicators when clearance or reservation is not required', () => {
		const tools = [
			{
				name: 'Bench Grinder',
				code: 'BG',
				clearance_code: null,
				reservable: false,
				status: 'Green (fully operational)',
				message: 'Running well',
				date: '2025-01-01',
				modified: 1,
				area: ['Metal Shop']
			},
			{
				name: 'Belt Sander',
				code: 'SD',
				clearance_code: 'SD',
				reservable: false,
				status: 'Green (fully operational)',
				message: 'Running well',
				date: '2025-01-01',
				modified: 1,
				area: ['Woodshop']
			},
			{
				name: 'Conference Table',
				code: 'CT',
				clearance_code: null,
				reservable: true,
				status: 'Green (fully operational)',
				message: 'Available',
				date: '2025-01-01',
				modified: 1,
				area: ['Woodshop']
			}
		];
		const docs = {
			by_code: {
				BG: {
					clearance_not_found_url: 'https://wiki.example.com/bg-clearance',
					tool_tutorial_not_found_url: 'https://wiki.example.com/bg-tutorial'
				},
				SD: {
					clearance_not_found_url: 'https://wiki.example.com/sd-clearance',
					tool_tutorial_not_found_url: 'https://wiki.example.com/sd-tutorial'
				},
				CT: {
					clearance_not_found_url: 'https://wiki.example.com/ct-clearance',
					tool_tutorial_not_found_url: 'https://wiki.example.com/ct-tutorial'
				}
			}
		};

		mountToolState(tools, docs);

		// Bench Grinder: neither clearance nor tutorial should be indicated as missing
		cy.contains('.card', 'Bench Grinder').within(() => {
			cy.contains('Clearance doc').should('not.exist');
			cy.contains('Tutorial doc').should('not.exist');
			cy.contains('missing').should('not.exist');
		});

		// Belt Sander: clearance is missing, tutorial is not required so not missing
		cy.contains('.card', 'Belt Sander').within(() => {
			cy.contains('Clearance doc').should('be.visible');
			cy.contains('a', 'missing').should(
				'have.attr',
				'href',
				'https://wiki.example.com/sd-clearance'
			);
			cy.contains('Tutorial doc').should('not.exist');
		});

		// Conference Table: tutorial is missing, clearance is not required so not missing
		cy.contains('.card', 'Conference Table').within(() => {
			cy.contains('Clearance doc').should('not.exist');
			cy.contains('Tutorial doc').should('be.visible');
			cy.contains('a', 'missing').should(
				'have.attr',
				'href',
				'https://wiki.example.com/ct-tutorial'
			);
		});

		cy.contains('.tool-state-chart', 'Tool docs').should('contain', '2 total');
		cy.get(
			'[aria-label="Tool documentation states stacked bar chart"] [title="Missing: 2"]'
		).should('exist');
	});

	it('calls out non-clearance tools with clearance docs in orange and allows tutorials on non-reservable tools', () => {
		const tools = [
			{
				name: 'Hand Tool Station',
				code: 'HT1',
				clearance_code: null,
				reservable: false,
				status: 'Green (fully operational)',
				message: 'Good',
				date: '2025-01-01',
				modified: 1,
				area: ['Woodshop']
			}
		];
		const docs = {
			by_code: {
				HT1: {
					clearance: [
						{
							url: 'https://wiki.example.com/ht1-clearance',
							approved_revision: true,
							thresh: 1,
							approvals: { one: {} }
						}
					],
					tool_tutorial: [
						{
							url: 'https://wiki.example.com/ht1-tutorial',
							approved_revision: true,
							thresh: 1,
							approvals: { one: {} }
						}
					]
				}
			}
		};

		mountToolState(tools, docs);

		cy.contains('.card', 'Hand Tool Station').within(() => {
			cy.contains('Clearance doc')
				.find('a.badge.text-bg-orange')
				.should('contain', 'unexpected (no clearance code)')
				.and('have.attr', 'href', 'https://wiki.example.com/ht1-clearance');
			cy.contains('Tutorial doc')
				.find('a.badge.text-bg-success')
				.should('contain', 'approved')
				.and('have.attr', 'href', 'https://wiki.example.com/ht1-tutorial');
		});

		cy.contains('.tool-state-chart', 'Tool docs').should('contain', '2 total');
		cy.get(
			'[aria-label="Tool documentation states stacked bar chart"] [title="Unexpected clearance: 1"].bg-orange'
		).should('exist');
		cy.get(
			'[aria-label="Tool documentation states stacked bar chart"] [title="Approved: 1"]'
		).should('exist');
		cy.get(
			'[aria-label="Tool documentation states stacked bar chart"] [title="Missing: 0"]'
		).should('exist');
	});
});
