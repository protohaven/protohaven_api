import TechsList from './techs_list.svelte';

const ada = {
	neon_id: '1',
	name: 'Ada Lovelace',
	email: 'ada@example.com',
	clearances: ['Woodshop'],
	shop_tech_shift: ['Sunday', 'AM'],
	shop_tech_first_day: '2024-01-01',
	shop_tech_last_day: '2025-01-01',
	area_lead: ['Woodshop'],
	interest: 'CNC',
	expertise: 'Welding',
	volunteer_bio: 'Mathematician and proto-shop-tech.',
	volunteer_picture: 'https://example.com/ada.jpg'
};

const grace = {
	neon_id: '2',
	name: 'Grace Hopper',
	email: 'grace@example.com',
	clearances: ['Woodshop', 'Metal Shop', 'Lathe'],
	shop_tech_shift: ['Monday', 'PM'],
	shop_tech_first_day: '2024-02-01',
	shop_tech_last_day: '2025-02-01',
	area_lead: ['Metal Shop'],
	interest: 'CNC',
	expertise: 'Programming'
};

// Ada leads Woodshop; Grace leads Laser Shop
const areaLeads = {
	area_leads: {
		Woodshop: [{ name: 'Ada Lovelace', email: 'ada@example.com', shift: ['Sunday', 'AM'] }],
		'Metal Shop': [],
		'Laser Shop': [{ name: 'Grace Hopper', email: 'grace@example.com', shift: ['Monday', 'PM'] }]
	},
	other_leads: {}
};

function mountTechsList(overrides: Record<string, unknown> = {}) {
	cy.intercept('GET', '**/techs/list', {
		body: { techs: [ada, grace], tech_lead: false, ...overrides }
	}).as('techs');
	cy.intercept('GET', '**/techs/area_leads', { body: areaLeads }).as('areaLeads');

	cy.mount(TechsList, {
		props: {
			visible: true,
			user: null
		}
	});
	cy.wait('@techs');
}

function cardTitles() {
	return cy
		.get('.card .card-title')
		.then((els) => [...els].map((el) => el.textContent || '').filter((t) => t !== 'Tech Roster'));
}

describe('techs roster', () => {
	it('is not shown when the tab is not active', () => {
		cy.mount(TechsList, {
			props: {
				visible: false,
				user: null
			}
		});

		cy.contains('Tech Roster').should('not.exist');
	});

	it('shows clearances and sorts by name and clearances', () => {
		mountTechsList();

		cardTitles().should((titles) => {
			expect(titles[0]).to.include('Ada Lovelace');
			expect(titles[1]).to.include('Grace Hopper');
		});
		cy.contains('button', '1 Clearance(s)').should('be.visible');
		cy.contains('button', '3 Clearance(s)').should('be.visible');

		cy.contains('button', 'Sort').click();
		cy.contains('Most Clearances').click();
		cardTitles().should((titles) => {
			expect(titles[0]).to.include('Grace Hopper');
			expect(titles[1]).to.include('Ada Lovelace');
		});

		cy.contains('button', 'Sort').click();
		cy.contains('Least Clearances').click();
		cardTitles().should((titles) => {
			expect(titles[0]).to.include('Ada Lovelace');
			expect(titles[1]).to.include('Grace Hopper');
		});
	});

	it('shows tech photos and bios', () => {
		mountTechsList();

		cy.get('img[alt="Profile picture of Ada Lovelace"]').should(
			'have.attr',
			'src',
			'https://example.com/ada.jpg'
		);
		cy.contains('Mathematician and proto-shop-tech.').should('be.visible');
	});

	it('disenrolls a tech after confirmation', () => {
		cy.intercept('POST', '**/techs/enroll', { body: { status: 'ok' } }).as('enroll');
		cy.stub(window, 'confirm').returns(true);
		mountTechsList({ tech_lead: true });

		cy.contains('button', 'Disenroll').first().click();
		cy.wait('@enroll').then((interception) => {
			expect(interception.request.body).to.deep.include({
				neon_id: '1',
				enroll: false
			});
		});
	});

	it('edits all roster fields for a tech and saves them together', () => {
		cy.intercept('POST', '**/techs/update', { body: { status: 'ok' } }).as('update');
		mountTechsList({ tech_lead: true });

		cy.contains('.card', 'Ada Lovelace').within(() => {
			cy.get('button[aria-label="Edit Ada Lovelace"]').click();
			cy.get('select[aria-label="Shift Day"]').select('Tuesday');
			cy.get('select[aria-label="Shift AM/PM"]').select('PM');
			cy.get('input[aria-label="First Day"]').type('2024-06-01');
			cy.get('input[aria-label="Last Day"]').type('2025-06-01');
			cy.get('select[aria-label="Area Lead"]').select('Metal Shop');
			cy.get('input[aria-label="Interest"]').clear().type('Lathe');
			cy.get('input[aria-label="Expertise"]').clear().type('Painting');
			cy.get('button[aria-label="Save Ada Lovelace"]').click();
		});

		cy.wait('@update').then((interception) => {
			expect(interception.request.body).to.deep.include({
				neon_id: '1',
				name: 'Ada Lovelace',
				email: 'ada@example.com',
				shop_tech_shift: ['Tuesday', 'PM'],
				shop_tech_first_day: '2024-06-01',
				shop_tech_last_day: '2025-06-01',
				area_lead: 'Metal Shop',
				interest: 'Lathe',
				expertise: 'Painting'
			});
		});
	});

	it('uses dropdowns for the shift and shows AM/PM only with a day selected', () => {
		mountTechsList({ tech_lead: true });

		cy.contains('.card', 'Ada Lovelace').within(() => {
			cy.get('button[aria-label="Edit Ada Lovelace"]').click();
			cy.get('select[aria-label="Shift Day"]').should('have.value', 'Sunday');
			cy.get('select[aria-label="Shift AM/PM"]').should('have.value', 'AM');

			cy.get('select[aria-label="Shift Day"]').select('');
			cy.get('select[aria-label="Shift AM/PM"]').should('not.exist');

			cy.get('select[aria-label="Shift Day"]').select('Friday');
			cy.get('select[aria-label="Shift AM/PM"]').should('have.value', 'AM');
		});
	});

	it('clears the shift when None is selected', () => {
		cy.intercept('POST', '**/techs/update', { body: { status: 'ok' } }).as('update');
		mountTechsList({ tech_lead: true });

		cy.contains('.card', 'Ada Lovelace').within(() => {
			cy.get('button[aria-label="Edit Ada Lovelace"]').click();
			cy.get('select[aria-label="Shift Day"]').select('');
			cy.get('button[aria-label="Save Ada Lovelace"]').click();
		});

		cy.wait('@update').then((interception) => {
			expect(interception.request.body.shop_tech_shift).to.deep.equal([]);
		});
	});

	it('uses date pickers for the first and last day', () => {
		mountTechsList({ tech_lead: true });

		cy.contains('.card', 'Ada Lovelace').within(() => {
			cy.get('button[aria-label="Edit Ada Lovelace"]').click();
			cy.get('input[aria-label="First Day"]')
				.should('have.attr', 'type', 'date')
				.and('have.value', '2024-01-01');
			cy.get('input[aria-label="Last Day"]')
				.should('have.attr', 'type', 'date')
				.and('have.value', '2025-01-01');
		});
	});

	it('lists Airtable areas, disabling those with an existing lead', () => {
		mountTechsList({ tech_lead: true });

		cy.contains('.card', 'Ada Lovelace').within(() => {
			cy.get('button[aria-label="Edit Ada Lovelace"]').click();
			cy.get('select[aria-label="Area Lead"]')
				.find('option')
				.should((options) => {
					const labels = [...options].map((o) => o.textContent);
					expect(labels).to.deep.equal([
						'None',
						'Laser Shop (Grace Hopper)',
						'Metal Shop',
						'Woodshop (Ada Lovelace)',
						'Custom'
					]);
				});
			// Grace leads Laser Shop, so Ada can't take it over
			cy.get('select[aria-label="Area Lead"] option[value="Laser Shop"]').should('be.disabled');
			// Ada already leads Woodshop, and Metal Shop is unclaimed
			cy.get('select[aria-label="Area Lead"] option[value="Woodshop"]').should('not.be.disabled');
			cy.get('select[aria-label="Area Lead"] option[value="Metal Shop"]').should('not.be.disabled');
			cy.get('select[aria-label="Area Lead"]').should('have.value', 'Woodshop');
		});
	});

	it('supports a custom area lead and requires text for it', () => {
		cy.intercept('POST', '**/techs/update', { body: { status: 'ok' } }).as('update');
		mountTechsList({ tech_lead: true });

		cy.contains('.card', 'Ada Lovelace').within(() => {
			cy.get('button[aria-label="Edit Ada Lovelace"]').click();
			cy.get('select[aria-label="Area Lead"]').select('Custom');
			// Custom without text can't be saved
			cy.get('button[aria-label="Save Ada Lovelace"]').should('be.disabled');
			cy.get('input[aria-label="Custom Area Lead"]').type('Bike Shop');
			cy.get('button[aria-label="Save Ada Lovelace"]').should('not.be.disabled');
			cy.get('button[aria-label="Save Ada Lovelace"]').click();
		});

		cy.wait('@update').then((interception) => {
			expect(interception.request.body.area_lead).to.equal('Bike Shop');
		});
	});

	it('shows areas not in the Airtable list as a custom area lead', () => {
		mountTechsList({ tech_lead: true, techs: [{ ...ada, area_lead: ['Bike Shop'] }] });

		cy.contains('.card', 'Ada Lovelace').within(() => {
			cy.get('button[aria-label="Edit Ada Lovelace"]').click();
			cy.get('select[aria-label="Area Lead"]').should('have.value', '__custom__');
			cy.get('input[aria-label="Custom Area Lead"]').should('have.value', 'Bike Shop');
		});
	});

	it('enrolls a tech found via Neon search', () => {
		cy.intercept('POST', '**/neon_lookup*', {
			body: [{ neon_id: '99', name: 'Alan Turing', email: 'alan@example.com' }]
		}).as('lookup');
		cy.intercept('POST', '**/techs/enroll', { body: { status: 'ok' } }).as('enroll');
		mountTechsList({ tech_lead: true });

		cy.get('input[aria-label="Search Neon accounts by name or email"]').type('Alan');
		cy.wait('@lookup');
		cy.contains('Alan Turing (alan@example.com)').click();
		cy.contains('button', 'Enroll').click();
		cy.wait('@enroll').then((interception) => {
			expect(interception.request.body).to.deep.include({
				neon_id: '99',
				name: 'Alan Turing',
				email: 'alan@example.com',
				enroll: true
			});
		});
	});

	it('enrolls and creates a new member', () => {
		cy.intercept('POST', '**/neon_lookup*', {
			body: [{ neon_id: '88', name: 'Katherine Johnson', email: 'katherine@example.com' }]
		}).as('lookup');
		cy.intercept('POST', '**/techs/enroll', { body: { status: 'ok' } }).as('enroll');
		mountTechsList({ tech_lead: true });

		cy.get('input[aria-label="Search Neon accounts by name or email"]').type('Katherine');
		cy.wait('@lookup');
		cy.contains('+ Create New (Neon CRM)').click();

		cy.get('input[aria-label="Full name for new account"]').type('Katherine Johnson');
		cy.get('input[aria-label="Email address for new account"]').type('katherine@example.com');
		cy.contains('button', 'Create & Enroll').click();
		cy.wait('@enroll').then((interception) => {
			expect(interception.request.body).to.deep.include({
				neon_id: null,
				name: 'Katherine Johnson',
				email: 'katherine@example.com',
				enroll: true,
				create_account: true
			});
		});
	});
});
