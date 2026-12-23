import LogForm from './log_form.svelte';

const logFormData = {
	instructor: { name: 'Ada Lovelace', email: 'ada@example.com' },
	fallback_url: 'https://docs.google.com/forms/d/e/abc/viewform',
	hours: ['0', '0.5', '1', '2', '3'],
	session_types: [
		'Nope, just a single session class',
		"No, we're not done yet",
		'Yes, this was the wrap-up session'
	],
	session_type_defaults: {
		single: 'Nope, just a single session class',
		continue: "No, we're not done yet",
		wrapup: 'Yes, this was the wrap-up session'
	},
	tool_areas: [
		{
			area: 'Welding',
			options: [
				{ value: 'Welding - TWD: TIG Welder', code: 'TWD', name: 'TIG Welder' },
				{ value: 'Welding - MWD: MIG Welder', code: 'MWD', name: 'MIG Welder' }
			]
		},
		{
			area: 'Laser',
			options: [{ value: 'Laser - LS: Laser', code: 'LS', name: 'Laser' }]
		}
	],
	feedback: [
		{
			key: 'confidence',
			prompt:
				'At the end of the class, how confident do you think participants were with the tool(s) or techniques taught?',
			options: ['1', '2', '3', '4', '5'],
			min_label: 'Not Confident',
			max_label: 'Very Confident'
		},
		{
			key: 'overall',
			prompt: 'Overall, how would you rate the class as a teaching experience?',
			options: ['1', '2', '3', '4', '5'],
			min_label: 'Poor',
			max_label: 'Excellent'
		}
	],
	classes: [
		{
			schedule_id: 'rec1',
			name: 'Woodworking Basics',
			sessions: [
				{ start: '2025-01-01T10:00:00-05:00', end: '2025-01-01T13:00:00-05:00', hours: 3 },
				{ start: '2025-01-08T10:00:00-05:00', end: '2025-01-08T13:00:00-05:00', hours: 3 }
			],
			clearances: ['LS'],
			volunteer: true,
			logged: []
		}
	]
};

const attendees = [
	{
		name: 'Stu Dent',
		email: 'stu@example.com',
		registration_status: 'SUCCEEDED',
		membership_status: 'active'
	}
];

type LookupBody = Record<string, unknown>;

function mountLogForm(
	data: Record<string, unknown> = logFormData,
	studentLookup: LookupBody | ((email: string) => LookupBody) | null = null
) {
	cy.intercept('GET', '**/instructor/log_form?*', { body: data }).as('logForm');
	cy.intercept('GET', '**/instructor/log_form/attendees*', { body: attendees }).as('attendees');
	cy.intercept('GET', '**/instructor/log_form/student*', (req) => {
		if (typeof studentLookup === 'function') {
			const email = new URL(req.url).searchParams.get('email') || '';
			req.reply(studentLookup(email));
			return;
		}
		req.reply(studentLookup || { email: 'new@example.com', found: false });
	}).as('lookup');
	cy.mount(LogForm, { props: { email: 'ada@example.com' } });
}

describe('instructor log form', () => {
	it('lists classes and prefills the log from the selected class', () => {
		mountLogForm();
		cy.wait('@logForm');

		cy.contains('Logging as').should('contain', 'Ada Lovelace');
		// The internal Neon event ID must never be shown
		cy.contains('EVT').should('not.exist');

		cy.get('select#log-class').select('rec1');
		cy.wait('@attendees');

		cy.get('input#log-name').should('have.value', 'Woodworking Basics');
		cy.get('input#log-date').should('have.value', '2025-01-08');
		cy.get('select#log-hours').should('have.value', '3');
		// Last session of a multi-session class defaults to the wrap-up option
		cy.get('input#st-Yes-this-was-the-wrap-up-session').should('be.checked');
		// Clearances are preselected from the class, and attendees default to pass
		cy.get('input#tool-LS').should('be.checked');
		cy.get('input#tool-TWD').should('not.be.checked');
		cy.contains('td', 'stu@example.com').should('be.visible');
		cy.contains('.badge', 'active').should('be.visible');
	});

	it('selects and clears all clearances for an area', () => {
		mountLogForm();
		cy.wait('@logForm');

		cy.get('[data-testid="tool-area-Welding"]').within(() => {
			cy.get('input[type=checkbox]').should('have.length', 2);
			cy.contains('button', 'Select all').click();
			cy.get('input[type=checkbox]').each(($el) => {
				expect($el).to.be.checked;
			});
			cy.contains('button', 'Clear').click();
			cy.get('input[type=checkbox]').each(($el) => {
				expect($el).to.not.be.checked;
			});
		});
		cy.contains('clearances selected').should('be.visible');
	});

	it('vets manually added student emails against Neon', () => {
		mountLogForm();
		cy.wait('@logForm');

		cy.get('input#log-student-email').type('new@example.com').blur();
		cy.wait('@lookup');
		cy.contains('No Neon account found for new@example.com').should('be.visible');
		cy.contains('button', 'Add').click();
		cy.contains('td', 'new@example.com').should('be.visible');
	});

	it('suggests close Neon email matches when no account is found', () => {
		mountLogForm(logFormData, (email) =>
			email === 'jane.doe@exmple.com'
				? {
						email,
						found: false,
						suggestions: [{ email: 'jane.doe@example.com', name: 'Jane Doe', score: 96 }]
					}
				: { email, found: true, name: 'Jane Doe', membership_status: 'active' }
		);
		cy.wait('@logForm');

		cy.get('input#log-student-email').type('jane.doe@exmple.com').blur();
		cy.wait('@lookup');
		cy.contains('Guests are fine, but clearances').should('be.visible');
		cy.get('[data-testid="student-suggestions"]')
			.should('contain', 'jane.doe@example.com')
			.and('contain', '(Jane Doe)');

		// Picking a suggestion replaces the typed address and re-vets it
		cy.contains('button', 'jane.doe@example.com').click();
		cy.contains('Neon account: Jane Doe (active)').should('be.visible');
		cy.get('input#log-student-email').should('have.value', 'jane.doe@example.com');
		cy.contains('button', 'Add').click();
		cy.contains('td', 'jane.doe@example.com').should('be.visible');
		cy.contains('.badge', 'active').should('be.visible');
	});

	it('explains that guests without a Neon account are okay', () => {
		mountLogForm();
		cy.wait('@logForm');
		cy.contains('Guests without a Neon account are fine').should('be.visible');
	});

	it('requires confirming that all students passed', () => {
		cy.intercept('POST', '**/instructor/log_form*', {
			body: { success: true, warnings: [] }
		}).as('submit');
		mountLogForm();
		cy.wait('@logForm');

		cy.get('select#log-class').select('rec1');
		cy.wait('@attendees');

		// Everyone is marked as having passed, so the form can't be submitted
		// until the instructor confirms it
		cy.contains('label', 'Confirm all students passed').should('be.visible');
		cy.contains('button', 'Submit Log').should('be.disabled');

		cy.get('input#log-all-passed').check();
		cy.contains('button', 'Submit Log').should('not.be.disabled');
		cy.contains('button', 'Submit Log').click();
		cy.wait('@submit')
			.its('request.body')
			.then((body) => {
				expect(body.pass_emails).to.deep.equal(['stu@example.com']);
				expect(body.fail_emails).to.deep.equal([]);
				expect(body.all_passed_confirmed).to.equal(true);
			});
	});

	it('does not require the all-passed confirmation when someone failed', () => {
		mountLogForm();
		cy.wait('@logForm');

		cy.get('select#log-class').select('rec1');
		cy.wait('@attendees');
		cy.contains('label', 'Confirm all students passed').should('be.visible');

		cy.contains('button', 'Did not pass').click();
		cy.contains('label', 'Confirm all students passed').should('not.exist');
		cy.contains('button', 'Submit Log').should('not.be.disabled');
	});

	it('submits the log with pass/fail marks and feedback', () => {
		cy.intercept('POST', '**/instructor/log_form*', {
			body: { success: true, warnings: ['new@example.com has no Neon account'] }
		}).as('submit');
		mountLogForm();
		cy.wait('@logForm');

		cy.get('select#log-class').select('rec1');
		cy.wait('@attendees');
		cy.contains('button', 'Did not pass').click();
		cy.get('input#fb-confidence-4').click();
		cy.get('textarea#log-comments').type('Great class');

		cy.contains('button', 'Submit Log').click();
		cy.wait('@submit')
			.its('request.body')
			.then((body) => {
				expect(body.schedule_id).to.equal('rec1');
				expect(body.class_name).to.equal('Woodworking Basics');
				expect(body.hours).to.equal(3);
				expect(body.pass_emails).to.deep.equal([]);
				expect(body.fail_emails).to.deep.equal(['stu@example.com']);
				expect(body.tools).to.deep.equal(['Laser - LS: Laser']);
				expect(body.volunteer).to.equal(true);
				expect(body.feedback.confidence).to.equal('4');
				expect(body.feedback.comments).to.equal('Great class');
				expect(body.feedback.overall).to.equal(undefined);
			});
		cy.contains('new@example.com has no Neon account').should('be.visible');
	});

	it('offers the old Google Form when the log form fails to load', () => {
		cy.intercept('GET', '**/instructor/log_form?*', { statusCode: 500, body: 'boom' });
		cy.mount(LogForm, { props: { email: 'ada@example.com' } });
		cy.contains('a', 'old Google Form')
			.should('have.attr', 'href')
			.and('include', 'docs.google.com/forms');
	});

	it('links to the old Google Form from the working form too', () => {
		mountLogForm();
		cy.wait('@logForm');
		cy.contains('a', 'open the old Google Form instead')
			.should('be.visible')
			.and('have.attr', 'href')
			.and('include', 'docs.google.com/forms');
	});
});
