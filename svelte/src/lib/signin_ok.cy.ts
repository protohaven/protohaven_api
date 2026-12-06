import SigninOk from './signin_ok.svelte';

const reservations = [
	{
		id: 'r1',
		is_signed_in_member: true,
		area: 'Woodshop',
		resource: 'Table Saw',
		start: '9:00 AM',
		end: '11:00 AM',
		name: 'Ada Lovelace'
	},
	{
		id: 'r2',
		is_signed_in_member: true,
		area: 'Woodshop',
		resource: 'Planer',
		start: '9:00 AM',
		end: '12:00 PM',
		name: 'Ada Lovelace'
	},
	{
		id: 'r3',
		is_signed_in_member: false,
		area: 'Metal Shop',
		resource: 'Mill',
		start: '8:00 AM',
		end: '10:00 AM',
		name: 'Grace Hopper'
	}
];

describe('signin_ok', () => {
	it("displays the day's reservations, including ones from earlier in the day", () => {
		cy.mount(SigninOk, {
			props: {
				on_close: cy.stub().as('on_close'),
				on_enroll: cy.stub().as('on_enroll'),
				name: 'Ada Lovelace',
				reservations
			}
		});

		cy.contains("Today's Reservations:").should('be.visible');
		cy.contains('Your Reservations').should('be.visible');
		cy.contains('Other Reservations').should('be.visible');
		cy.contains('Table Saw (9:00 AM)').should('be.visible');
		cy.contains('Planer (9:00 AM)').should('be.visible');
		cy.contains('Mill (8:00 AM)').should('be.visible');
	});

	it('preserves newlines in announcement messages', () => {
		cy.mount(SigninOk, {
			props: {
				on_close: cy.stub().as('on_close'),
				on_enroll: cy.stub().as('on_enroll'),
				name: 'Ada Lovelace',
				announcements: [
					{
						Title: 'Notice',
						Message: 'First line\nSecond line'
					}
				]
			}
		});

		cy.contains('Notice').should('be.visible');
		cy.get('.announcement-message')
			.should('have.css', 'white-space', 'pre-line')
			.and('contain.text', 'First line\nSecond line');
	});

	const recommendations = [
		{
			id: 'c1',
			name: 'Woodshop Basics',
			description: 'Learn woodshop safety',
			start: '2025-01-15T10:00:00-05:00',
			humanized_start: 'Wed, Jan 15, 10:00AM',
			areas: ['Woodshop'],
			clearances: ['SBL'],
			url: 'https://www.eventbrite.com/e/1/',
			image_url: null,
			price: 50,
			discount_pct: 20,
			discounted_price: 40
		}
	];

	it('displays recommended classes', () => {
		cy.mount(SigninOk, {
			props: {
				on_close: cy.stub().as('on_close'),
				on_enroll: cy.stub().as('on_enroll'),
				name: 'Ada Lovelace',
				recommendations
			}
		});

		cy.contains('Upcoming:').should('be.visible');
		cy.contains('Woodshop Basics').should('be.visible');
		cy.contains('Wed, Jan 15, 10:00AM').should('be.visible');
		cy.contains('Clearances earned: SBL').should('be.visible');
		cy.contains('$50.00').should('be.visible');
		cy.contains('$40.00 for members (20% off)').should('be.visible');
		cy.contains('If you need a clearance fast, we offer').should('be.visible');
		cy.contains('a', 'Private Instruction')
			.should('have.attr', 'href')
			.and('eq', 'https://form.asana.com/?k=YXgO7epJe3brNGLS6sOw7A&d=1199692158232291');
		cy.get('.recommendation a')
			.should('have.attr', 'target', '_blank')
			.and('have.attr', 'rel', 'noreferrer');
		cy.contains('button', 'Opt out from recommendations').should('be.visible');
	});

	it('confirms after opting out of recommendations', () => {
		cy.intercept('POST', '/welcome/recommendations_opt_out', {
			statusCode: 200,
			body: { status: 'OK' }
		}).as('optOut');

		cy.mount(SigninOk, {
			props: {
				on_close: cy.stub().as('on_close'),
				on_enroll: cy.stub().as('on_enroll'),
				name: 'Ada Lovelace',
				recommendations
			}
		});

		cy.contains('button', 'Opt out from recommendations').click();
		cy.wait('@optOut');
		cy.contains("Opt-out recorded. You won't see class recommendations on future sign-ins.").should(
			'be.visible'
		);
		cy.contains('button', 'Undo').should('be.visible');
		cy.contains('button', "You're opted out of recommendations. Click to opt back in.").should(
			'be.visible'
		);
		cy.contains('Upcoming:').should('not.exist');
		cy.contains('If you need a clearance fast, we offer').should('not.exist');
	});

	it('undoes a recommendation opt-out and restores the recommendations card', () => {
		cy.intercept('POST', '/welcome/recommendations_opt_out', {
			statusCode: 200,
			body: { status: 'OK' }
		}).as('optOut');
		cy.intercept('POST', '/welcome/recommendations_opt_in', {
			statusCode: 200,
			body: { status: 'OK' }
		}).as('optIn');

		cy.mount(SigninOk, {
			props: {
				on_close: cy.stub().as('on_close'),
				on_enroll: cy.stub().as('on_enroll'),
				name: 'Ada Lovelace',
				recommendations
			}
		});

		cy.contains('button', 'Opt out from recommendations').click();
		cy.wait('@optOut');
		cy.contains('button', 'Undo').click();
		cy.wait('@optIn');

		cy.contains("Opt-out recorded. You won't see class recommendations on future sign-ins.").should(
			'not.exist'
		);
		cy.contains('Upcoming:').should('be.visible');
		cy.contains('Woodshop Basics').should('be.visible');
		cy.contains('If you need a clearance fast, we offer').should('be.visible');
	});

	it('does not show the private instruction prompt when no recommendations are shown', () => {
		cy.mount(SigninOk, {
			props: {
				on_close: cy.stub().as('on_close'),
				on_enroll: cy.stub().as('on_enroll'),
				name: 'Ada Lovelace',
				recommendations: []
			}
		});

		cy.contains('Upcoming:').should('not.exist');
		cy.contains('If you need a clearance fast, we offer').should('not.exist');
	});
});
