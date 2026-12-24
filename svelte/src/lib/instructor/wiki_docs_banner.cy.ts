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

function rgb_parts(color: string): [number, number, number] {
	const parts = color.match(/\d+(\.\d+)?/g) || [];
	return [Number(parts[0]), Number(parts[1]), Number(parts[2])];
}

function luminance(color: string): number {
	const [r, g, b] = rgb_parts(color).map((v) => {
		const c = v / 255;
		return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
	});
	return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

// Transparent elements (e.g. outline buttons) borrow their parent's backdrop.
function effective_background(el: HTMLElement): string {
	for (let node: HTMLElement | null = el; node; node = node.parentElement) {
		const bg = getComputedStyle(node).backgroundColor;
		if (bg && !bg.startsWith('rgba(0, 0, 0, 0)') && bg !== 'transparent') {
			return bg;
		}
	}
	return 'rgb(255, 255, 255)';
}

// Contrast of an element's text color against its effective background.
function contrast_ratio(el: HTMLElement): number {
	const fg = luminance(getComputedStyle(el).color);
	const bg = luminance(effective_background(el));
	const [light, dark] = fg > bg ? [fg, bg] : [bg, fg];
	return (light + 0.05) / (dark + 0.05);
}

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

	it('adds a follow-up call to action under the summary', () => {
		mountBanner({
			issues: [issue],
			counts: { missing: 1, duplicate: 0, needs_approval: 0 },
			total_issues: 1,
			approvals_url: 'https://wiki.protohaven.org/approvals'
		});

		cy.get('.wiki-docs-cta')
			.should('be.visible')
			.and('contain', '#instructors channel of Discord')
			.and('contain', 'reviewing unapproved pages')
			.and('contain', "marking approvals when they're sufficient for members to use");
	});

	it('keeps the callout text and links legible', () => {
		mountBanner({
			issues: [issue],
			counts: { missing: 0, duplicate: 0, needs_approval: 1 },
			total_issues: 1,
			approvals_url: 'https://wiki.protohaven.org/approvals'
		});

		// Links are light cyan, so the callout must not paint the matching
		// primary-subtle tint behind them - that made them nearly invisible.
		cy.get('.wiki-docs-callout').should('have.css', 'background-color', 'rgb(255, 255, 255)');
		cy.contains('summary', 'Show 1 wiki doc').click();
		cy.get('.wiki-docs-details a').then(($link) => {
			const contrast = contrast_ratio($link[0] as HTMLElement);
			expect(contrast, `link contrast ratio ${contrast.toFixed(2)}`).to.be.at.least(4.5);
		});
		cy.get('.wiki-docs-link').then(($link) => {
			const contrast = contrast_ratio($link[0] as HTMLElement);
			expect(contrast, `approvals button contrast ${contrast.toFixed(2)}`).to.be.at.least(4.5);
		});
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
