import MembershipExpired from './membership_expired.svelte';

describe('MembershipExpired', () => {
	it('offers a renewal link for expired memberships', () => {
		cy.mount(MembershipExpired, {
			props: {
				on_close: cy.stub().as('on_close'),
				name: 'Ada Lovelace',
				reason: 'membership_inactive'
			}
		});

		cy.contains('Ada Lovelace, please see a tech on duty.').should('be.visible');
		cy.contains('a', 'renew it online').should(
			'have.attr',
			'href',
			'https://protohaven.app.neoncrm.com/constituent/memberships'
		);
		cy.contains('membership@protohaven.org').should('not.exist');

		cy.contains('button', 'Done').click();
		cy.get('@on_close').should('have.been.calledOnce');
	});

	it('directs unconfirmed AMP members to the membership coordinator', () => {
		cy.mount(MembershipExpired, {
			props: {
				on_close: cy.stub().as('on_close'),
				name: 'Ada Lovelace',
				reason: 'amp_unverified'
			}
		});

		cy.contains('Ada Lovelace, your membership needs confirmation.').should('be.visible');
		cy.contains('AMP').should('be.visible');
		cy.contains('a', 'membership@protohaven.org').should(
			'have.attr',
			'href',
			'mailto:membership@protohaven.org'
		);
		cy.contains('a', 'office hours').should('have.attr', 'href', 'https://protohaven.org/contact/');
		cy.contains('a', 'renew it online').should('not.exist');

		cy.contains('button', 'Done').click();
		cy.get('@on_close').should('have.been.calledOnce');
	});
});
