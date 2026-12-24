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
			labels: {
				'1': 'Not Confident',
				'2': 'Slightly not confident',
				'3': 'Neither confident nor unconfident',
				'4': 'Confident',
				'5': 'Very Confident'
			}
		},
		{
			key: 'overall',
			prompt: 'Overall, how would you rate the class as a teaching experience?',
			options: ['1', '2', '3', '4', '5'],
			labels: {
				'1': 'Poor',
				'2': 'Below average',
				'3': 'Average',
				'4': 'Good',
				'5': 'Excellent'
			}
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
			tools: ['Laser - LS: Laser', 'Welding - TWD: TIG Welder'],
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
	studentLookup: LookupBody | ((email: string) => LookupBody) | null = null,
	props: Record<string, unknown> = {}
) {
	cy.intercept('GET', '**/instructor/log_form?*', { body: data }).as('logForm');
	cy.intercept('GET', '**/instructor/log_form/attendees*', { body: attendees }).as('attendees');
	cy.intercept('GET', '**/instructor/log_form/student*', (req) => {
		const q = new URL(req.url).searchParams.get('q') || '';
		if (typeof studentLookup === 'function') {
			req.reply(studentLookup(q));
			return;
		}
		req.reply(
			studentLookup || {
				query: q,
				is_email: q.includes('@'),
				email: q.includes('@') ? q : null,
				found: false
			}
		);
	}).as('lookup');
	cy.mount(LogForm, { props: { email: 'ada@example.com', ...props } });
}

describe('instructor log form', () => {
	it('lists classes and prefills the log from the selected class', () => {
		mountLogForm();
		cy.wait('@logForm');

		// The internal Neon event ID must never be shown
		cy.contains('EVT').should('not.exist');
		// The instructor's name/email are already in the page header, not the form
		cy.contains('Logging as').should('not.exist');

		cy.get('select#log-class').select('rec1');
		cy.wait('@attendees');

		cy.get('input#log-name').should('have.value', 'Woodworking Basics');
		cy.get('input#log-date').should('have.value', '2025-01-08');
		cy.get('select#log-hours').should('have.value', '3');
		// Last session of a multi-session class defaults to the wrap-up option
		cy.get('input#st-Yes-this-was-the-wrap-up-session').should('be.checked');
		cy.contains('legend', 'Which session is this?').should('be.visible');
		// Clearances are preselected from the class (matched by code, "CODE: Name"
		// or tool name), and attendees default to pass
		cy.get('input#tool-LS').should('be.checked');
		cy.get('input#tool-TWD').should('be.checked');
		cy.get('input#tool-MWD').should('not.be.checked');
		cy.contains('td', 'stu@example.com').should('be.visible');
		cy.contains('.badge', 'active').should('be.visible');
	});

	it('preselects a class the tab was opened for', () => {
		mountLogForm(logFormData, null, { schedule_id: 'rec1' });
		// The class is asked for by ID, so the server can include it even when
		// it's outside the usual log window
		cy.wait('@logForm').its('request.url').should('include', 'schedule_id=rec1');
		cy.wait('@attendees');

		cy.get('select#log-class').should('have.value', 'rec1');
		cy.get('input#log-name').should('have.value', 'Woodworking Basics');
		cy.get('input#log-date').should('have.value', '2025-01-08');
		cy.get('select#log-hours').should('have.value', '3');
		cy.get('input#tool-LS').should('be.checked');
		cy.contains('td', 'stu@example.com').should('be.visible');
	});

	it('starts from a blank log when the class to preselect is gone', () => {
		mountLogForm(logFormData, null, { schedule_id: 'deleted' });
		cy.wait('@logForm');

		cy.get('select#log-class').should('have.value', '');
		cy.get('input#log-name').should('have.value', '');
		cy.get('input#log-date').should('not.have.value', '');
		cy.get('input#tool-LS').should('not.be.checked');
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
		// Per-area selected counts are not shown, and tool codes are hidden
		cy.contains('0/2').should('not.exist');
		cy.get('[data-testid="tool-area-Welding"]').should('not.contain', 'TWD');
	});

	it('vets manually added student emails against Neon', () => {
		mountLogForm();
		cy.wait('@logForm');

		cy.get('input#log-student-search').type('new@example.com');
		cy.wait('@lookup');
		cy.contains('No Neon account found for new@example.com').should('be.visible');
		cy.contains('button', 'Add').click();
		cy.contains('td', 'new@example.com').should('be.visible');
	});

	it('adds the typed student when Enter is pressed', () => {
		mountLogForm(logFormData, (q) => ({
			query: q,
			is_email: q.includes('@'),
			email: q,
			found: true,
			name: 'New Student',
			membership_status: 'active'
		}));
		cy.wait('@logForm');

		// Enter in the student box does the same as clicking Add
		cy.get('input#log-student-search').type('new@example.com{enter}');
		cy.contains('td', 'new@example.com').should('be.visible');
		cy.contains('td', 'new@example.com').parent().should('contain', 'New Student');
		cy.get('input#log-student-search').should('have.value', '');

		// A name search isn't an address, so Enter leaves it in the box
		cy.get('input#log-student-search').type('Nia{enter}');
		cy.wait('@lookup');
		cy.get('input#log-student-search').should('have.value', 'Nia');
		cy.get('[data-testid="log-students"] tbody tr')
			.filter(':has(button:contains("Passed"))')
			.should('have.length', 1);
	});

	it('does not add the same student twice by pressing Enter', () => {
		mountLogForm();
		cy.wait('@logForm');

		cy.get('input#log-student-search').type('new@example.com{enter}');
		cy.contains('td', 'new@example.com').should('be.visible');
		cy.get('input#log-student-search').type('new@example.com{enter}');
		cy.get('[data-testid="student-error"]').should(
			'contain',
			'new@example.com is already in the list.'
		);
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

		cy.get('input#log-student-search').type('jane.doe@exmple.com');
		cy.wait('@lookup');
		cy.contains('Guests are fine, but clearances').should('be.visible');
		cy.get('[data-testid="student-suggestions"]')
			.should('contain', 'jane.doe@example.com')
			.and('contain', '(Jane Doe)');

		// Picking a suggestion replaces the typed address and re-vets it
		cy.contains('button', 'jane.doe@example.com').click();
		cy.contains('Neon account: Jane Doe (active)').should('be.visible');
		cy.get('input#log-student-search').should('have.value', 'jane.doe@example.com');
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

		// Everyone is marked as having passed, so submitting without confirming
		// it is refused rather than silently accepted
		cy.contains('label', 'Confirm all students passed').should('be.visible');
		// Not highlighted until the instructor tries to submit without it
		cy.get('[data-testid="all-passed-wrap"]').should('not.have.class', 'all-passed-missing');

		cy.contains('button', 'Submit Log').click();
		cy.contains('Please confirm that all students passed before submitting.').should('be.visible');
		cy.get('@submit.all').should('have.length', 0);

		// The checkbox is highlighted in warning yellow so it's obvious which
		// control the error refers to
		cy.get('[data-testid="all-passed-wrap"]')
			.should('have.class', 'all-passed-missing')
			.and(($el) => {
				expect(window.getComputedStyle($el[0]).backgroundColor).to.not.equal('rgba(0, 0, 0, 0)');
			});

		// Ticking it clears the highlight
		cy.get('input#log-all-passed').check();
		cy.get('[data-testid="all-passed-wrap"]').should('not.have.class', 'all-passed-missing');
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

		// The fail button is red rather than yellow so it stands out on white
		const fail = cy.contains('button', 'Did not pass');
		fail.should('have.class', 'btn-outline-danger').and('not.have.class', 'btn-outline-warning');
		fail.click();
		fail.should('have.class', 'btn-danger').and('have.attr', 'aria-pressed', 'true');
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
				// Clearances come preselected from the class, as their Google Form labels
				expect(body.tools).to.deep.equal(['Laser - LS: Laser', 'Welding - TWD: TIG Welder']);
				expect(body.volunteer).to.equal(true);
				expect(body.feedback.confidence).to.equal('4');
				expect(body.feedback.comments).to.equal('Great class');
				expect(body.feedback.overall).to.equal(undefined);
			});
		cy.contains('new@example.com has no Neon account').should('be.visible');
		// The warning toast stays up twice as long as the usual 5 second toast
		cy.wait(6000);
		cy.contains('new@example.com has no Neon account').should('be.visible');
	});

	it('hides a plain "log submitted" toast after the usual 5 seconds', () => {
		cy.intercept('POST', '**/instructor/log_form*', {
			body: { success: true, warnings: [] }
		}).as('submit');
		mountLogForm();
		cy.wait('@logForm');

		cy.get('select#log-class').select('rec1');
		cy.wait('@attendees');
		cy.get('input#log-all-passed').check();
		cy.contains('button', 'Submit Log').click();
		cy.wait('@submit');
		cy.contains('Thanks! Your class log has been submitted.').should('be.visible');
		cy.wait(6000);
		cy.contains('Thanks! Your class log has been submitted.').should('not.exist');
	});

	it('vetting is debounced and matched by name while typing', () => {
		let lookups = 0;
		mountLogForm(logFormData, (q) => {
			lookups += 1;
			return {
				query: q,
				is_email: false,
				email: null,
				found: false,
				suggestions: [{ email: 'jane.doe@example.com', name: 'Jane Doe', score: 88 }]
			};
		});
		cy.wait('@logForm');

		// Typing quickly only looks up once the instructor pauses
		cy.get('input#log-student-search').type('Jane D', { delay: 20 });
		cy.wait('@lookup');
		cy.then(() => expect(lookups).to.equal(1));
		cy.contains('Matching Neon accounts').should('be.visible');
		cy.contains('Searching Neon accounts by name').should('be.visible');
		// Add is disabled until an email is picked
		cy.contains('button', 'Add').should('be.disabled');

		cy.contains('button', 'Jane Doe').click();
		cy.get('input#log-student-search').should('have.value', 'jane.doe@example.com');
		cy.contains('button', 'Add').should('not.be.disabled');
	});

	it('marks students with no Neon account as guests', () => {
		mountLogForm();
		cy.intercept('GET', '**/instructor/log_form/attendees*', {
			body: [{ name: 'Gu Est', email: 'guest@example.com', membership_status: 'guest' }]
		}).as('guests');
		cy.wait('@logForm');
		cy.get('select#log-class').select('rec1');
		cy.wait('@guests');

		// Roster attendees with no Neon membership show a guest badge, with
		// hover text explaining what that means for their clearances
		cy.contains('td', 'guest@example.com')
			.find('.badge')
			.should('contain', 'guest')
			.and('have.attr', 'title')
			.and('contain', 'No Neon account');
		cy.contains('td', 'guest@example.com').should('not.contain', 'No Neon account');

		// So do students typed in by hand
		cy.get('input#log-student-search').type('new@example.com');
		cy.wait('@lookup');
		cy.contains('button', 'Add').click();
		cy.contains('td', 'new@example.com')
			.should('not.contain', 'No Neon account')
			.find('.badge')
			.should('contain', 'guest');

		// Members get their own badge and explanation
		cy.intercept('GET', '**/instructor/log_form/attendees*', {
			body: [
				{ name: 'Ada Member', email: 'ada@example.com', membership_status: 'active' },
				{ name: 'Ian Active', email: 'ian@example.com', membership_status: 'inactive' }
			]
		}).as('members');
		cy.get('select#log-class').select('other');
		cy.get('select#log-class').select('rec1');
		cy.wait('@members');
		cy.contains('td', 'ada@example.com')
			.find('.badge')
			.should('contain', 'active')
			.and('have.attr', 'title')
			.and('contain', 'Clearances earned in this class will be applied');
		cy.contains('td', 'ian@example.com')
			.find('.badge')
			.should('contain', 'inactive')
			.and('have.attr', 'title')
			.and('contain', 'not active');
	});

	it('only asks which session a multi-session class is on', () => {
		const singleSession = structuredClone(logFormData);
		singleSession.classes[0].sessions = [singleSession.classes[0].sessions[0]];
		mountLogForm(singleSession);
		cy.wait('@logForm');

		cy.get('select#log-class').select('rec1');
		cy.wait('@attendees');
		cy.contains('legend', 'Which session is this?').should('not.exist');
	});

	it('shows the selected feedback scale value next to the radios', () => {
		mountLogForm();
		cy.wait('@logForm');

		cy.get('[data-testid="fb-label-confidence"]').should('have.text', '');
		// The ends of the scale use the Google Form's wording ...
		cy.get('input#fb-confidence-5').click();
		cy.get('[data-testid="fb-label-confidence"]').should('have.text', 'Very Confident');
		cy.get('input#fb-confidence-1').click();
		cy.get('[data-testid="fb-label-confidence"]').should('have.text', 'Not Confident');
		// ... and the ratings in between get qualitative wording of their own
		cy.get('input#fb-confidence-4').click();
		cy.get('[data-testid="fb-label-confidence"]').should('have.text', 'Confident');
		cy.get('input#fb-confidence-3').click();
		cy.get('[data-testid="fb-label-confidence"]').should(
			'have.text',
			'Neither confident nor unconfident'
		);
		cy.get('input#fb-confidence-2').click();
		cy.get('[data-testid="fb-label-confidence"]').should('have.text', 'Slightly not confident');
		// The static min/max legend is gone
		cy.get('legend').should('not.contain', 'Not Confident');
	});

	it('groups clearances in a scrollbox with plain tool names', () => {
		mountLogForm();
		cy.wait('@logForm');

		cy.get('[data-testid="tool-groups"]').should(($el) => {
			const style = window.getComputedStyle($el[0]);
			expect(style.overflowY).to.equal('auto');
			expect(parseInt(style.maxHeight, 10)).to.be.lessThan(window.innerHeight);
		});
		cy.get('[data-testid="tool-area-Welding"]')
			// Each clearance is on its own row, without the tool code
			.should('not.contain', 'TWD')
			.find('.form-check')
			.should('have.length', 2)
			.and(($checks) => {
				const [first, second] = $checks.toArray();
				expect(first.getBoundingClientRect().top).to.be.lessThan(
					second.getBoundingClientRect().top
				);
			});
	});

	it('searches clearance area names as well as tools and codes', () => {
		mountLogForm();
		cy.wait('@logForm');

		// "Weld" matches the area name, so every clearance in it shows
		cy.get('input[type="search"]').type('Weld');
		cy.get('[data-testid="tool-area-Welding"]').find('.form-check').should('have.length', 2);
		cy.get('[data-testid="tool-area-Laser"]').should('not.exist');

		// Tool names and codes still match within an area
		cy.get('input[type="search"]').clear().type('mig');
		cy.get('[data-testid="tool-area-Welding"]')
			.find('.form-check')
			.should('have.length', 1)
			.and('contain', 'MIG Welder');
		cy.get('[data-testid="tool-area-Laser"]').should('not.exist');

		cy.get('input[type="search"]').clear().type('ls');
		cy.get('[data-testid="tool-area-Laser"]').find('.form-check').should('have.length', 1);
		cy.get('[data-testid="tool-area-Welding"]').should('not.exist');

		cy.get('input[type="search"]').clear().type('nonsense');
		cy.contains('No tool clearances match your search.').should('be.visible');
	});

	it('highlights the clearances the selected class grants', () => {
		mountLogForm();
		cy.wait('@logForm');

		// Nothing is highlighted until a class is chosen
		cy.get('[data-testid="tool-TWD"]').should('not.have.class', 'class-tool');

		cy.get('select#log-class').select('rec1');
		cy.wait('@attendees');

		// The class grants "LS: Laser" and "TIG Welder"
		cy.get('[data-testid="tool-TWD"]')
			.should('have.class', 'class-tool')
			.and('contain', 'class')
			.find('input[type="checkbox"]')
			.should('be.checked');
		cy.get('[data-testid="tool-LS"]').should('have.class', 'class-tool');
		cy.get('[data-testid="tool-MWD"]').should('not.have.class', 'class-tool');
		cy.get('.class-tool-marker')
			.should('have.length', 2)
			.and('have.attr', 'title', 'This class is scheduled to grant this clearance');

		// Un-checking a class-granted clearance leaves the highlight in place, so
		// the instructor can still see what the class was supposed to teach
		cy.get('[data-testid="tool-TWD"] input[type="checkbox"]').uncheck({ force: true });
		cy.get('[data-testid="tool-TWD"]')
			.should('have.class', 'class-tool')
			.find('input[type="checkbox"]')
			.should('not.be.checked');
		cy.get('[data-testid="tool-LS"]').should('have.class', 'class-tool');
	});

	it('keeps class-granted clearances aligned with the rest of the list', () => {
		mountLogForm();
		cy.wait('@logForm');

		cy.get('select#log-class').select('rec1');
		cy.wait('@attendees');

		// TWD is granted by the class (highlighted), MWD is not; their checkbox
		// and label must sit at the same horizontal offsets.
		cy.get('[data-testid="tool-TWD"]').should('have.class', 'class-tool');
		cy.get('[data-testid="tool-MWD"]').should('not.have.class', 'class-tool');

		const offsets = (row: Element) => {
			const checkbox = row.querySelector('input[type="checkbox"]') as Element;
			const label = row.querySelector('.form-check-label') as Element;
			return {
				checkbox: Math.round(checkbox.getBoundingClientRect().left),
				label: Math.round(label.getBoundingClientRect().left)
			};
		};

		cy.get('[data-testid="tool-TWD"]').then(($class_row) => {
			cy.get('[data-testid="tool-MWD"]').then(($plain_row) => {
				expect(offsets($class_row[0])).to.deep.equal(offsets($plain_row[0]));
			});
		});
	});

	it('separates the form into visually distinct sections', () => {
		mountLogForm();
		cy.wait('@logForm');

		for (const id of ['section-students', 'section-clearances', 'section-feedback']) {
			cy.get(`[data-testid="${id}"]`).should(($el) => {
				const style = window.getComputedStyle($el[0]);
				expect(style.borderTopWidth).to.not.equal('0px');
				expect(style.marginTop).to.not.equal('0px');
			});
		}
		// Each section is headed by its own title
		cy.get('[data-testid="section-students"] h3').should('have.text', 'Students');
		cy.get('[data-testid="section-clearances"] h3').should('have.text', 'Tool clearances earned');
		cy.get('[data-testid="section-feedback"] h3').should('have.text', 'Instructor feedback');
	});

	it('points at the Discord channel when submitting fails', () => {
		mountLogForm();
		cy.wait('@logForm');
		cy.contains('button', 'Submit Log').click();
		cy.get('.alert').within(() => {
			cy.contains('a', 'reach out on the #software-bugs-and-feature-requests channel on Discord')
				.should('have.attr', 'href')
				.and('equal', 'https://discord.com/channels/791673872529358869/1329811588068282430');
			cy.contains('Education Lead').should('not.exist');
		});
		// The error itself stands out; the bug-report hint is secondary to it
		cy.get('.alert .fw-semibold').should('have.text', 'Please select the class you taught.');
		cy.get('.alert [data-testid="bug-report-hint"]').should('have.class', 'small');
		cy.get('.alert [data-testid="bug-report-hint"]').should(($hint) => {
			const hint = $hint[0];
			const err = hint.parentElement?.querySelector('.fw-semibold') as Element;
			expect(err).to.not.be.null;
			expect(parseFloat(window.getComputedStyle(hint).fontSize)).to.be.lessThan(
				parseFloat(window.getComputedStyle(err).fontSize)
			);
			expect(parseFloat(window.getComputedStyle(hint).opacity)).to.be.lessThan(1);
		});
	});

	it('marks the required fields and explains the asterisk', () => {
		mountLogForm();
		cy.wait('@logForm');

		cy.get('label[for="log-class"]').find('.text-danger').should('have.text', '*');
		for (const id of ['log-name', 'log-date', 'log-hours']) {
			cy.get(`label[for="${id}"]`).find('.text-danger').should('have.text', '*');
			cy.get(`#${id}`).should('have.attr', 'aria-required', 'true');
		}
		// Optional fields are not marked
		cy.get('label[for="log-comments"]').find('.text-danger').should('not.exist');

		cy.get('[data-testid="required-note"]').should('have.text', '* required field');
		cy.contains('button', 'Submit Log').parent().should('contain', '* required field');

		// "Confirm all students passed" is required too, while it applies
		cy.get('select#log-class').select('rec1');
		cy.wait('@attendees');
		cy.get('label[for="log-all-passed"]')
			.find('.text-danger')
			.should('have.text', '*')
			.and('have.attr', 'aria-hidden', 'true');
		cy.get('input#log-all-passed').should('have.attr', 'aria-required', 'true');
	});

	it('offers the old Google Form when the log form fails to load', () => {
		cy.intercept('GET', '**/instructor/log_form?*', { statusCode: 500, body: 'boom' });
		cy.mount(LogForm, { props: { email: 'ada@example.com' } });
		cy.contains('a', 'old Google Form')
			.should('have.attr', 'href')
			.and('include', 'docs.google.com/forms');
	});

	it('links to the old Google Form from the card header', () => {
		mountLogForm();
		cy.wait('@logForm');
		cy.get('.card-header')
			.contains('a', 'open the old Google Form instead')
			.should('be.visible')
			.and('have.attr', 'href')
			.and('include', 'docs.google.com/forms');
		// Not repeated in the body of the card
		cy.get('.card-body').contains('a', 'open the old Google Form instead').should('not.exist');
	});

	it('requires a class to be selected before submitting', () => {
		mountLogForm();
		cy.wait('@logForm');

		// The class list starts on a placeholder rather than "Other", so an
		// instructor can't submit without saying what they taught
		cy.get('select#log-class').should('have.value', '');
		cy.get('select#log-class option:selected').should('contain', 'Select the class you taught');
		cy.contains('button', 'Submit Log').click();
		cy.contains('Please select the class you taught.').should('be.visible');

		// Picking a class clears the complaint
		cy.get('select#log-class').select('rec1');
		cy.wait('@attendees');
		cy.get('input#log-all-passed').check();
		cy.contains('button', 'Submit Log').click();
		cy.contains('Please select the class you taught.').should('not.exist');
	});

	it('allows logging a class that is not in the list', () => {
		cy.intercept('POST', '**/instructor/log_form*', {
			body: { success: true }
		}).as('submit');
		mountLogForm();
		cy.wait('@logForm');

		// A date is filled in for the instructor by default
		cy.get('input#log-date').should('not.have.value', '');
		cy.get('select#log-class').select('other');
		cy.get('input#log-name').should('have.value', '');
		cy.get('input#log-date').should('not.have.value', '');
		cy.get('input#log-name').type('Private Instruction');
		cy.get('textarea#log-comments').should('exist');

		// Students are added by hand for private instruction
		cy.get('input#log-student-search').type('new@example.com');
		cy.wait('@lookup');
		cy.contains('button', 'Add').click();
		cy.get('input#log-all-passed').check();
		cy.contains('button', 'Submit Log').click();
		cy.wait('@submit').its('request.body').should('include', { schedule_id: null });
	});

	it('offers a one-click fix for mistyped student emails', () => {
		mountLogForm(logFormData, (q) =>
			q === 'stuu@example.com'
				? {
						query: q,
						is_email: true,
						email: q,
						found: false,
						// Two characters off: a plausible typo
						suggestions: [{ email: 'stu@example.com', name: 'Stu Dent', score: 95 }]
					}
				: {
						query: q,
						is_email: true,
						email: q,
						found: true,
						name: 'Stu Dent',
						membership_status: 'active',
						suggestions: []
					}
		);
		// A roster address that is one character off from a Neon account
		cy.intercept('GET', '**/instructor/log_form/attendees*', {
			body: [
				{
					name: 'Stu Dent',
					email: 'stuu@example.com',
					registration_status: 'SUCCEEDED',
					membership_status: 'guest'
				}
			]
		}).as('attendees');
		cy.wait('@logForm');
		cy.get('select#log-class').select('rec1');
		cy.wait('@attendees');

		// The mistyped address is spell-checked without the instructor asking
		cy.get('[data-testid="email-fix"]').within(() => {
			cy.contains('button', 'stu@example.com').should('be.visible');
		});
		cy.contains('td', 'stuu@example.com').should('contain', 'guest');

		cy.get('[data-testid="email-fix"]').contains('button', 'stu@example.com').click();

		// The fix swaps in the real address and vets it against Neon
		cy.contains('td', 'stu@example.com').should('contain', 'active');
		cy.contains('td', 'stuu@example.com').should('not.exist');
		cy.get('[data-testid="email-fix"]').should('not.exist');
	});

	it('does not suggest unrelated Neon accounts for guest emails', () => {
		mountLogForm(logFormData, (q) => ({
			query: q,
			is_email: true,
			email: q,
			found: false,
			// Same domain is not enough: the local part is entirely different
			suggestions: [{ email: 'totally.different@example.com', name: 'Other', score: 72 }]
		}));
		cy.intercept('GET', '**/instructor/log_form/attendees*', {
			body: [
				{
					name: 'Guest Person',
					email: 'someone.else@example.com',
					registration_status: 'SUCCEEDED',
					membership_status: 'guest'
				}
			]
		}).as('attendees');
		cy.wait('@logForm');
		cy.get('select#log-class').select('rec1');
		cy.wait('@attendees');
		cy.wait('@lookup');

		cy.contains('td', 'someone.else@example.com').should('contain', 'guest');
		cy.get('[data-testid="email-fix"]').should('not.exist');
	});

	it('refuses to list the same student twice', () => {
		mountLogForm();
		cy.wait('@logForm');
		cy.get('select#log-class').select('rec1');
		cy.wait('@attendees');

		// The roster already has stu@example.com: typing it in again (in any
		// capitalization) is refused rather than adding a duplicate row
		cy.get('input#log-student-search').type('STU@Example.com');
		cy.wait('@lookup');
		cy.contains('button', 'Add').click();
		cy.get('[data-testid="student-error"]').should(
			'contain',
			'STU@Example.com is already in the list.'
		);
		// Only the roster's own row is listed
		cy.get('[data-testid="log-students"] tbody tr')
			.filter(':has(button:contains("Passed"))')
			.should('have.length', 1);

		// Typing again clears the complaint
		cy.get('input#log-student-search').type('n');
		cy.get('[data-testid="student-error"]').should('not.exist');

		// So is adding a hand-entered guest a second time
		cy.get('input#log-student-search').clear().type('new@example.com');
		cy.wait('@lookup');
		cy.contains('button', 'Add').click();
		cy.contains('td', 'new@example.com').should('be.visible');
		cy.get('input#log-student-search').type('new@example.com');
		cy.wait('@lookup');
		cy.contains('button', 'Add').click();
		cy.get('[data-testid="student-error"]').should(
			'contain',
			'new@example.com is already in the list.'
		);
		// The roster student and the guest, plus the add row and the complaint
		cy.get('[data-testid="log-students"] tbody tr').should('have.length', 4);
	});

	it('collapses a roster that lists the same email twice', () => {
		mountLogForm();
		cy.intercept('GET', '**/instructor/log_form/attendees*', {
			body: [
				{ name: 'Stu Dent', email: 'stu@example.com', membership_status: 'active' },
				{ name: 'Stu Dent', email: 'STU@Example.com', membership_status: 'active' }
			]
		}).as('dupAttendees');
		cy.wait('@logForm');
		cy.get('select#log-class').select('rec1');
		cy.wait('@dupAttendees');

		// One student, plus the row for adding another
		cy.get('[data-testid="log-students"] tbody tr').should('have.length', 2);
		cy.contains('td', 'stu@example.com').should('be.visible');
	});

	it('does not offer a typo fix that is already in the list', () => {
		mountLogForm(logFormData, (q) => ({
			query: q,
			is_email: true,
			email: q,
			found: false,
			suggestions: [{ email: 'stu@example.com', name: 'Stu Dent', score: 96 }]
		}));
		cy.intercept('GET', '**/instructor/log_form/attendees*', {
			body: [
				{ name: 'Stu Dent', email: 'stu@example.com', membership_status: 'active' },
				{ name: 'Stu Dent', email: 'stuu@example.com', membership_status: 'guest' }
			]
		}).as('attendees');
		cy.wait('@logForm');
		cy.get('select#log-class').select('rec1');
		cy.wait('@attendees');
		cy.wait('@lookup');

		// Fixing "stuu@example.com" would duplicate stu@example.com, so it isn't
		// offered - the guest is just a guest
		cy.contains('td', 'stuu@example.com').should('contain', 'guest');
		cy.get('[data-testid="email-fix"]').should('not.exist');
	});

	it('requires at least one student before submitting', () => {
		cy.intercept('POST', '**/instructor/log_form*', {
			body: { success: true }
		}).as('submit');
		mountLogForm();
		cy.wait('@logForm');

		// A class with no attendees yet: nothing to submit
		cy.intercept('GET', '**/instructor/log_form/attendees*', { body: [] });
		cy.get('select#log-class').select('rec1');
		cy.get('input#log-name').should('have.value', 'Woodworking Basics');
		cy.contains('button', 'Submit Log').click();
		cy.contains('Please add at least one student.').should('be.visible');
		cy.get('@submit.all').should('have.length', 0);

		// Typing an address but not adding it explains what's missing
		cy.get('input#log-student-search').type('new@example.com');
		cy.wait('@lookup');
		cy.contains('button', 'Submit Log').click();
		cy.contains('Please add at least one student.').should('be.visible');
		cy.contains('"new@example.com" is still in the student box').should('be.visible');
		cy.contains('click the "Add" button').should('be.visible');
		cy.get('@submit.all').should('have.length', 0);

		cy.contains('button', 'Add').click();
		cy.get('input#log-all-passed').check();
		cy.contains('button', 'Submit Log').click();
		cy.wait('@submit');
		cy.contains('Please add at least one student.').should('not.exist');
	});
	it('keeps entered edits in the browser until the log is submitted', () => {
		mountLogForm();
		cy.wait('@logForm');
		cy.get('select#log-class').select('rec1');
		cy.wait('@attendees');
		cy.get('input#tool-MWD').check();
		cy.get('input#fb-confidence-4').click().should('be.checked');
		cy.get('#log-comments').type('Great class, bring more clamps');
		cy.contains('button', 'Did not pass').click();

		// Reload: the page comes back with the half-finished log on it
		mountLogForm();
		cy.wait('@logForm');
		cy.get('select#log-class').should('have.value', 'rec1');
		cy.get('input#tool-MWD').should('be.checked');
		cy.get('input#fb-confidence-4').should('be.checked');
		cy.get('#log-comments').should('have.value', 'Great class, bring more clamps');
		cy.contains('td', 'stu@example.com').should('be.visible');
		cy.contains('button', 'Did not pass').should('have.attr', 'aria-pressed', 'true');
	});

	it('starts from a blank log once the log is submitted', () => {
		cy.intercept('POST', '**/instructor/log_form*', {
			body: { success: true, warnings: [] }
		}).as('submit');
		mountLogForm();
		cy.wait('@logForm');
		cy.get('select#log-class').select('rec1');
		cy.wait('@attendees');
		cy.get('#log-comments').type('All good');
		cy.get('input#log-all-passed').check();
		cy.contains('button', 'Submit Log').click();
		cy.wait('@submit');

		cy.get('select#log-class').should('have.value', '');
		cy.get('#log-comments').should('have.value', '');
		cy.contains('td', 'stu@example.com').should('not.exist');

		// Nothing left over to restore on the next visit
		cy.window().then((win) => {
			expect(win.localStorage.getItem('log_form_draft:ada@example.com')).to.be.null;
		});
	});

	it('ignores a draft that is too old to be useful', () => {
		cy.window().then((win) => {
			win.localStorage.setItem(
				'log_form_draft:ada@example.com',
				JSON.stringify({
					class_id: 'rec1',
					class_name: 'Woodworking Basics',
					date: '2025-01-08',
					hours: '3',
					session_type: '',
					volunteer: false,
					students: [],
					all_passed_confirmed: false,
					selected_tools: [],
					feedback: {},
					comments: 'stale draft',
					saved: Date.now() - 8 * 24 * 60 * 60 * 1000
				})
			);
		});
		mountLogForm();
		cy.wait('@logForm');
		cy.get('select#log-class').should('have.value', '');
		cy.get('#log-comments').should('have.value', '');
	});

	it("does not show one instructor another's draft", () => {
		cy.window().then((win) => {
			win.localStorage.setItem(
				'log_form_draft:ada@example.com',
				JSON.stringify({
					class_id: 'rec1',
					class_name: 'Woodworking Basics',
					date: '2025-01-08',
					hours: '3',
					session_type: '',
					volunteer: false,
					students: [],
					all_passed_confirmed: false,
					selected_tools: [],
					feedback: {},
					comments: 'ada was here',
					saved: Date.now()
				})
			);
		});
		mountLogForm(logFormData, null, { email: 'grace@example.com' });
		cy.wait('@logForm');
		cy.get('select#log-class').should('have.value', '');
		cy.get('#log-comments').should('have.value', '');
	});
});
