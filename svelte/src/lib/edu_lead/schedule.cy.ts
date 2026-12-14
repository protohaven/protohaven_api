import Schedule from './schedule.svelte';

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

describe('education lead schedule', () => {
	it('links the posted Eventbrite class in the success banner', () => {
		mountSchedule();

		cy.contains('button', 'Force schedule').click();
		cy.wait('@forceSchedule');

		cy.contains('a', '2006023772103')
			.should('have.attr', 'href', 'https://www.eventbrite.com/e/2006023772103/')
			.and('have.attr', 'target', '_blank');
		cy.contains('was posted to Eventbrite.').should('be.visible');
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
