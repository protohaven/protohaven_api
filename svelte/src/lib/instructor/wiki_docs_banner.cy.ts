import WikiDocsBanner from './wiki_docs_banner.svelte';

function mountBanner(data: unknown) {
	cy.intercept('GET', '**/instructor/wiki_docs*', { body: data }).as('docs');
	cy.mount(WikiDocsBanner, { props: { email: 'ada@example.com' } });
	cy.wait('@docs');
}

const issue = {
	code: 'LS',
	name: 'LS: Laser',
	kind: 'tool_tutorial',
	label: 'Tool tutorial',
	category: 'needs_approval',
	message: 'not yet approved (1 of 2 approvals given)',
	url: 'https://wiki.protohaven.org/books/tool-guides/page/laser'
};

describe('wiki docs banner', () => {
	it('summarizes outstanding wiki docs and links to approvals', () => {
		mountBanner({
			clearances: ['LS'],
			issues: [issue],
			counts: { missing: 1, duplicate: 0, needs_approval: 1 },
			total_issues: 2,
			approvals_url: 'https://wiki.protohaven.org/approvals'
		});

		cy.get('.wiki-docs-callout').should('be.visible');
		cy.contains('Wiki docs FYI:').should('be.visible');
		cy.contains('1 doc is missing and 1 doc needs approval').should('be.visible');
		cy.get('.wiki-docs-link')
			.should('have.attr', 'href', 'https://wiki.protohaven.org/approvals')
			.and('contain', 'Review approvals');
	});

	it('lists each doc with a link to its wiki page', () => {
		mountBanner({
			issues: [issue],
			counts: { missing: 0, duplicate: 0, needs_approval: 1 },
			total_issues: 1,
			approvals_url: 'https://wiki.protohaven.org/approvals'
		});

		cy.contains('summary', 'Show 1 wiki doc').click();
		cy.contains('li', 'LS: Laser')
			.find('a')
			.should('have.attr', 'href', issue.url)
			.and('contain', 'not yet approved (1 of 2 approvals given)');
	});

	it('shows nothing when all documentation is approved', () => {
		mountBanner({
			issues: [],
			counts: { missing: 0, duplicate: 0, needs_approval: 0 },
			total_issues: 0,
			approvals_url: 'https://wiki.protohaven.org/approvals'
		});

		cy.get('.wiki-docs-callout').should('not.exist');
	});

	it('stays hidden when the wiki state cannot be fetched', () => {
		cy.intercept('GET', '**/instructor/wiki_docs*', {
			statusCode: 500,
			body: 'wiki is down'
		}).as('docs');
		cy.mount(WikiDocsBanner, { props: { email: 'ada@example.com' } });
		cy.wait('@docs');

		cy.get('.wiki-docs-callout').should('not.exist');
	});

	it('falls back to the public wiki approvals URL', () => {
		mountBanner({
			issues: [],
			counts: { missing: 2, duplicate: 0, needs_approval: 0 },
			total_issues: 2
		});

		cy.get('.wiki-docs-callout').should('be.visible');
		cy.get('.wiki-docs-link').should('have.attr', 'href', 'https://wiki.protohaven.org/approvals');
	});
});
