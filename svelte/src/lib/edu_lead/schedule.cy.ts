import Schedule from './schedule.svelte';
import type { InstructorListData } from '$lib/instructor/types';

const pending = [
	{
		schedule_id: 'sched-1',
		class_id: 'cls-1',
		name: 'Woodworking 101',
		instructor_name: 'Ada Lovelace',
		instructor_email: 'ada@example.com',
		instructor_id: '123',
		sessions: [['2030-01-05T18:00:00-05:00', '2030-01-05T21:00:00-05:00']] as [string, string][],
		confirmed: null,
		supply_state: 'OK',
		capacity: 4,
		price: 50
	}
];

function mountSchedule() {
	cy.intercept('GET', '**/edu_lead/schedule', { body: pending }).as('schedule');
	cy.intercept('POST', '**/edu_lead/force_schedule', {
		body: { event_id: '2006023772103' }
	}).as('forceSchedule');

	cy.mount(Schedule, {
		props: {
			visible: true
		}
	});
	cy.wait('@schedule');
}

function mountScheduleWithData() {
	cy.intercept('GET', '**/edu_lead/schedule', { body: pending }).as('schedule');
	cy.mount(Schedule, {
		props: {
			visible: true,
			data: {
				classes: [
					{
						class_id: 'cls-1',
						name: 'Woodworking 101',
						hours: [3],
						capacity: 4,
						price: 50,
						period: 14,
						areas: [],
						clearances: [],
						approved: true,
						schedulable: true
					}
				],
				capabilities: [{ neon_id: '123', name: 'Ada Lovelace', email: 'ada@example.com' }]
			} as unknown as InstructorListData
		}
	});
	cy.wait('@schedule');
}

describe('education lead schedule', () => {
	it('shows session times in Eastern time', () => {
		mountSchedule();

		// Sessions always render in America/New_York, not the browser time zone.
		cy.contains('1/5/2030, 6:00:00 PM - 9:00:00 PM').should('be.visible');
	});

	it('links the posted Eventbrite class in the success banner', () => {
		mountSchedule();

		cy.contains('button', 'Force schedule').click();
		cy.wait('@forceSchedule');

		cy.contains('a', '2006023772103')
			.should('have.attr', 'href', 'https://www.eventbrite.com/e/2006023772103/')
			.and('have.attr', 'target', '_blank');
		cy.contains('was posted to Eventbrite.').should('be.visible');
	});

	it('opens the class scheduler prefilled when Edit is clicked', () => {
		cy.intercept('POST', '**/edu_lead/validate*', {
			body: { valid: true, errors: [] }
		}).as('validate');
		cy.intercept('POST', '**/edu_lead/update_class', {
			body: { valid: true, errors: [], success: true }
		}).as('updateClass');
		mountScheduleWithData();

		cy.contains('button', 'Edit').click();
		cy.wait('@validate').its('request.body').should('include', { schedule_id: 'sched-1' });
		cy.contains('Education Lead Class Scheduler').should('be.visible');
		cy.contains('button', 'Save').click();
		cy.wait('@updateClass').its('request.body').should('include', { schedule_id: 'sched-1' });
	});

	it('cancels a pending class after confirmation', () => {
		cy.intercept('POST', '**/edu_lead/cancel_class', {
			body: { success: true }
		}).as('cancelClass');
		cy.stub(window, 'confirm').returns(true);
		mountScheduleWithData();

		cy.contains('button', 'Cancel').click();
		cy.wait('@cancelClass').its('request.body').should('deep.equal', { schedule_id: 'sched-1' });
		cy.contains('Woodworking 101 was cancelled.').should('be.visible');
	});

	it('links the Cronicle job when post_classes is started', () => {
		cy.intercept('POST', '**/edu_lead/post_classes', {
			body: {
				success: true,
				job_ids: ['jmxby3yuoad'],
				job_links: ['https://cron.protohaven.org/#JobDetails?id=jmxby3yuoad']
			}
		}).as('postClasses');
		mountSchedule();

		cy.contains('button', 'Run post_classes via Cronicle').click();
		cy.wait('@postClasses');

		cy.contains('a', 'jmxby3yuoad')
			.should('have.attr', 'href', 'https://cron.protohaven.org/#JobDetails?id=jmxby3yuoad')
			.and('have.attr', 'target', '_blank');
		cy.contains('post_classes started via Cronicle').should('be.visible');
	});
});
