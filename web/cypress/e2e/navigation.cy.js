// @req REQ-WEB-001 REQ-WEB-002
// Language switch, audience links and the mobile menu.
import { PAGES } from '../support/e2e';

const SEGMENTS = PAGES.filter((page) => page !== 'press');

describe('Navigation', () => {
    PAGES.forEach((page) => {
        it(`${page}: the language switch goes Czech -> English -> Czech`, () => {
            cy.visit(`/${page}/`);
            cy.get('.lang-link[hreflang="en"]').click();
            cy.location('pathname').should('eq', `/${page}/en/`);
            cy.get('html').should('have.attr', 'lang', 'en');
            cy.get('.lang-link[hreflang="cs"]').click();
            cy.location('pathname').should('eq', `/${page}/`);
            cy.get('html').should('have.attr', 'lang', 'cs');
        });

        it(`${page}: the footer links to every audience in the same language`, () => {
            cy.visit(`/${page}/en/`);
            SEGMENTS.concat('press').forEach((target) => {
                cy.get(`#site-footer a[href$="${target}/en/"]`).should('exist');
            });
            ['developers', 'mechanics', 'testers'].forEach((role) => {
                cy.get(`#site-footer a[href*="docs/for/${role}/"]`).should('exist');
            });
        });
    });

    it('the homepage EN link opens the English homepage, and CS leads back', () => {
        cy.visit('/');
        cy.get('a[hreflang="en"]').first().click();
        cy.location('pathname').should('eq', '/en/');
        cy.get('html').should('have.attr', 'lang', 'en');
        cy.get('#crew-widget elevenlabs-convai').should('not.exist');
        cy.get('#crew-consent').should('exist').and('not.be.checked');
        cy.get('a[hreflang="cs"]').first().click();
        cy.location('pathname').should('eq', '/');
        cy.get('html').should('have.attr', 'lang', 'cs');
    });

    it('the English pages lead to the English homepage', () => {
        cy.visit('/business/en/');
        cy.get('.nav-brand a').click();
        cy.location('pathname').should('eq', '/en/');
        cy.visit('/en/');
        cy.get('a.weapon-card[href="../business/en/"]').click();
        cy.location('pathname').should('eq', '/business/en/');
    });

    it('the mobile menu opens and closes on a segment page', () => {
        cy.viewport(390, 844);
        cy.visit('/business/');
        cy.get('.mobile-menu-toggle').should('be.visible').and('have.attr', 'aria-expanded', 'false');
        cy.get('.mobile-menu-toggle').click();
        cy.get('.mobile-menu-toggle').should('have.attr', 'aria-expanded', 'true');
        cy.get('.nav-menu').should('have.class', 'mobile-open');
        cy.get('.nav-menu a[href="#today"]').click();
        cy.get('.mobile-menu-toggle').should('have.attr', 'aria-expanded', 'false');
    });

    it('old flat URLs and role aliases redirect', () => {
        cy.visit('/customers/family.html');
        cy.location('pathname').should('eq', '/family/');
        cy.request('/developers/').its('body').should('include', 'url=../docs/for/developers/');
    });
});
