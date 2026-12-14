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
	cy.get('table.tool-state-table tbody tr').should('have.length.greaterThan', 0);
}

function toolHeaders() {
	return cy
		.get('table.tool-state-table tbody tr .tool-name-cell')
		.then((els) => [...els].map((el) => (el.textContent || '').trim()));
}

describe('techs tool state', () => {
	it('shows stacked completion charts for tools and docs with explanatory hovertext', () => {
		mountToolState();

		cy.get('.tool-state-charts').should('be.visible');
		cy.contains('Completion levels').should('not.exist');
		cy.contains('Click a segment or legend item to filter the tools below.').should('be.visible');
		cy.get('[aria-label="Tool states stacked bar chart"] [title^="Red: 1"]')
			.should('exist')
			.and('have.attr', 'title')
			.and('include', 'non-functional or unsafe');
		cy.get('[aria-label="Tool states stacked bar chart"] [title^="Green: 1"]')
			.should('exist')
			.and('have.attr', 'title')
			.and('include', 'fully operational');
		cy.get('[aria-label="Tool documentation states stacked bar chart"] [title^="Missing: 2"]')
			.should('exist')
			.and('have.attr', 'title')
			.and('include', 'Clearance Codes')
			.and('include', 'reservable');
		cy.get('[aria-label="Tool documentation states stacked bar chart"] [title^="No approval: 1"]')
			.should('exist')
			.and('have.attr', 'title')
			.and('include', 'approvals');
		cy.get('[aria-label="Tool documentation states stacked bar chart"] [title^="Duplicate: 0"]')
			.should('exist')
			.and('have.attr', 'title')
			.and('include', 'expecting exactly 1 page');
		cy.get('[aria-label="Tool documentation states stacked bar chart"] [title^="Approved: 1"]')
			.should('exist')
			.and('have.attr', 'title')
			.and('include', 'non-reservable');
		cy.get('[aria-label="Tool documentation states stacked bar chart"] [title^="Unexpected: 0"]')
			.should('exist')
			.and('have.attr', 'title')
			.and('include', 'no matching code in the Airtable Clearance Codes table');
	});

	it('loads tool state in a table and shows a history link for each tool', () => {
		cy.viewport(1280, 720);
		mountToolState();

		cy.get('table.tool-state-table thead th').should('be.visible');
		cy.contains('table.tool-state-table tbody tr', 'Band Saw').within(() => {
			cy.contains('Green (fully operational)').should('be.visible');
			cy.contains('Running well').should('be.visible');
			cy.contains('BS').should('be.visible');
			cy.contains('Woodshop').should('be.visible');
		});
		cy.contains('table.tool-state-table tbody tr', 'Drill Press').within(() => {
			cy.contains('Red (non-functional or unsafe)').should('be.visible');
			cy.contains('Down for repairs').should('be.visible');
		});
		cy.get('a[href*="filter_Tool Name=Band Saw"]')
			.should('have.length', 1)
			.and('contain', 'history');
		cy.get('a[href*="filter_Tool Name=Drill Press"]')
			.should('have.length', 1)
			.and('contain', 'history');
	});

	it('keeps tool name and status clearly visible on mobile viewports without horizontal overflow', () => {
		cy.viewport(375, 667);
		mountToolState();

		cy.contains('table.tool-state-table tbody tr', 'Band Saw').within(() => {
			cy.get('.tool-name-cell').should('be.visible').and('contain', 'Band Saw');
			cy.get('.tool-status-cell')
				.should('be.visible')
				.and('contain', 'Green (fully operational)')
				.and('contain', 'Running well');
		});
		cy.contains('table.tool-state-table tbody tr', 'Drill Press').within(() => {
			cy.get('.tool-name-cell').should('be.visible').and('contain', 'Drill Press');
			cy.get('.tool-status-cell')
				.should('be.visible')
				.and('contain', 'Red (non-functional or unsafe)')
				.and('contain', 'Down for repairs');
		});
		cy.get('table.tool-state-table').then(($table) => {
			const el = $table[0];
			expect(el.scrollWidth).to.be.at.most(el.clientWidth + 1);
		});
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
		cy.contains('table.tool-state-table tbody tr', 'Bench Grinder').within(() => {
			cy.contains('Clearance doc').should('not.exist');
			cy.contains('Tutorial doc').should('not.exist');
			cy.contains('missing').should('not.exist');
		});

		// Belt Sander: clearance is missing, tutorial is not required so not missing
		cy.contains('table.tool-state-table tbody tr', 'Belt Sander').within(() => {
			cy.contains('Clearance doc').should('be.visible');
			cy.contains('a', 'missing').should(
				'have.attr',
				'href',
				'https://wiki.example.com/sd-clearance'
			);
			cy.contains('Tutorial doc').should('not.exist');
		});

		// Conference Table: tutorial is missing, clearance is not required so not missing
		cy.contains('table.tool-state-table tbody tr', 'Conference Table').within(() => {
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
			'[aria-label="Tool documentation states stacked bar chart"] [title^="Missing: 2"]'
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

		cy.contains('table.tool-state-table tbody tr', 'Hand Tool Station').within(() => {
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
			'[aria-label="Tool documentation states stacked bar chart"] [title^="Unexpected: 1"].bg-orange'
		).should('exist');
		cy.get(
			'[aria-label="Tool documentation states stacked bar chart"] [title^="Approved: 1"]'
		).should('exist');
		cy.get(
			'[aria-label="Tool documentation states stacked bar chart"] [title^="Missing: 0"]'
		).should('exist');
	});

	it('filters tools by state and doc category via dropdowns', () => {
		mountToolState();

		cy.contains('button', 'Show All States').click();
		cy.contains('.dropdown-item', 'Green').click();
		cy.contains('button', 'State: Green').should('be.visible');
		cy.contains('Band Saw').should('be.visible');
		cy.contains('Drill Press').should('not.exist');

		cy.contains('button', 'State: Green').click();
		cy.contains('.dropdown-item', 'All States').click();
		cy.contains('Drill Press').should('be.visible');

		cy.contains('button', 'Show All Doc Categories').click();
		cy.contains('.dropdown-item', 'Missing').click();
		cy.contains('button', 'Docs: Missing').should('be.visible');
		cy.contains('Drill Press').should('be.visible');
		cy.contains('Band Saw').should('not.exist');

		cy.contains('button', 'Clear filters').click();
		cy.contains('Band Saw').should('be.visible');
		cy.contains('Drill Press').should('be.visible');
	});

	it('applies and toggles filters when clicking bar chart segments', () => {
		mountToolState();

		// Click Green segment on Tools bar chart
		cy.get('[aria-label="Tool states stacked bar chart"] [title^="Green: 1"]').click();
		cy.contains('button', 'State: Green').should('be.visible');
		cy.contains('Band Saw').should('be.visible');
		cy.contains('Drill Press').should('not.exist');

		// Clicking the active segment again clears the state filter
		cy.get('[aria-label="Tool states stacked bar chart"] [title^="Green: 1"]').click();
		cy.contains('button', 'Show All States').should('be.visible');
		cy.contains('Drill Press').should('be.visible');

		// Click Missing segment on Tool docs bar chart
		cy.get(
			'[aria-label="Tool documentation states stacked bar chart"] [title^="Missing: 2"]'
		).click();
		cy.contains('button', 'Docs: Missing').should('be.visible');
		cy.contains('Drill Press').should('be.visible');
		cy.contains('Band Saw').should('not.exist');
	});

	it('tracks and filters duplicate documentation pages separately from unapproved docs', () => {
		const tools = [
			...toolState,
			{
				name: 'Laser Cutter',
				code: 'LC',
				clearance_code: 'LC',
				reservable: true,
				status: 'Yellow (usable with caution)',
				message: 'Lens needs cleaning',
				date: '2025-01-03',
				modified: 5,
				area: ['Laser Bay']
			}
		];
		const docs = {
			by_code: {
				...docsState.by_code,
				LC: {
					clearance: [
						{
							url: 'https://wiki.example.com/lc-clearance-1',
							approved_revision: true,
							thresh: 1,
							approvals: { one: {} }
						},
						{
							url: 'https://wiki.example.com/lc-clearance-2',
							approved_revision: true,
							thresh: 1,
							approvals: { one: {} }
						}
					],
					tool_tutorial: [
						{
							url: 'https://wiki.example.com/lc-tutorial',
							approved_revision: true,
							thresh: 1,
							approvals: { one: {} }
						}
					]
				}
			}
		};

		mountToolState(tools, docs);

		cy.contains('table.tool-state-table tbody tr', 'Laser Cutter').within(() => {
			cy.contains('Clearance doc')
				.find('a.badge.text-bg-purple')
				.should('contain', 'expecting exactly 1 page, got 2');
		});

		cy.get(
			'[aria-label="Tool documentation states stacked bar chart"] [title^="Duplicate: 1"].bg-purple'
		).click();
		cy.contains('button', 'Docs: Duplicate').should('be.visible');
		cy.contains('Laser Cutter').should('be.visible');
		cy.contains('Band Saw').should('not.exist');
		cy.contains('Drill Press').should('not.exist');

		cy.contains('button', 'Clear filters').click();
		cy.contains('button', 'Show All Doc Categories').click();
		cy.contains('.dropdown-item', 'Duplicate').click();
		cy.contains('button', 'Docs: Duplicate').should('be.visible');
		cy.contains('Laser Cutter').should('be.visible');
		cy.contains('Band Saw').should('not.exist');
	});
});
