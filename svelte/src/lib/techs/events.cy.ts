import Events from './events.svelte';

const adminEvent = {
	id: '375402919237',
	name: '(SHOP TECH ONLY) Lathe Basics',
	start: '2025-01-15T18:00:00-05:00',
	capacity: 6,
	attendee_count: 1,
	attendees: [123],
	attendee_emails: ['ada@example.com'],
	ticket_id: 'ticket-1',
	attendee_details: [
		{
			name: 'Ada Lovelace',
			email: 'ada@example.com',
			phone: '(412) 555-0100',
			membership_status: 'active',
			roles: ['Shop Tech', 'Instructor']
		}
	]
};

function mountEvents() {
	cy.intercept('GET', '**/techs/events', {
		body: {
			events: [adminEvent],
			can_register: true,
			can_edit: true,
			is_admin: true
		}
	}).as('events');

	cy.mount(Events, {
		props: {
			visible: true,
			user: { neon_id: 999, email: 'lead@example.com', fullname: 'Test Lead' }
		}
	});
	cy.wait('@events');
}

describe('techs events', () => {
	it('shows registrant name, email, phone, and Neon info to admins', () => {
		mountEvents();

		cy.contains('Ada Lovelace').should('be.visible');
		cy.contains('Email: ada@example.com').should('be.visible');
		cy.contains('Phone: (412) 555-0100').should('be.visible');
		cy.contains('Membership:').should('be.visible');
		cy.contains('span.badge.bg-success', 'active')
			.should('be.visible')
			.and('have.attr', 'title', 'Active or future Neon membership on file');
		cy.contains('Roles: Shop Tech, Instructor').should('be.visible');
	});

	it('hides registrant phone details from non-admins', () => {
		cy.intercept('GET', '**/techs/events', {
			body: {
				events: [
					{
						...adminEvent,
						attendee_details: [{ name: 'Ada Lovelace', email: 'ada@example.com' }]
					}
				],
				can_register: true,
				can_edit: false,
				is_admin: false
			}
		}).as('events');

		cy.mount(Events, {
			props: {
				visible: true,
				user: { neon_id: 123, email: 'tech@example.com', fullname: 'Shop Tech' }
			}
		});
		cy.wait('@events');

		cy.contains('Ada Lovelace').should('be.visible');
		cy.contains('Email: ada@example.com').should('be.visible');
		cy.contains('Phone:').should('not.exist');
	});

	it('does not show register controls when a generic shop tech cannot register', () => {
		cy.intercept('GET', '**/techs/events', {
			body: {
				events: [{ ...adminEvent, attendee_details: [] }],
				can_register: false,
				can_edit: false,
				is_admin: false
			}
		}).as('events');

		cy.mount(Events, {
			props: {
				visible: true,
				user: { neon_id: 123, email: 'shop@example.com', fullname: 'Generic Shop Tech' }
			}
		});
		cy.wait('@events');

		cy.contains('button', 'Register').should('not.exist');
		cy.contains('button', 'Unregister').should('not.exist');
	});

	it('shows the Eventbrite attendee management link to admins', () => {
		mountEvents();

		cy.contains('a', 'Manage Eventbrite attendees')
			.should('be.visible')
			.and('have.attr', 'href', 'https://www.eventbrite.com/myevent?eid=375402919237');
	});

	it('shows a highlighted link to the education lead custom event tab for admins', () => {
		mountEvents();

		cy.contains('a', 'Open Custom Event')
			.should('be.visible')
			.and('have.attr', 'href', '/edu_leads#custom_event');
	});

	it('does not show the legacy tech event creation form', () => {
		mountEvents();

		cy.get('#class_name').should('not.exist');
		cy.get('#start').should('not.exist');
		cy.contains('button', 'Submit').should('not.exist');
	});
});
