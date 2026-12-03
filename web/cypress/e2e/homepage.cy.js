// @req REQ-WEB-003 REQ-WEB-004
// Homepage voice guides: switching guides swaps the widget without starting a conversation.
const CREW = ['holly', 'rimmer', 'kryten'];

describe('Homepage voice guides', () => {
    it('requires consent, then loads and switches the selected guide', () => {
        cy.intercept('GET', 'https://unpkg.com/@elevenlabs/convai-widget-embed@0.28.0*').as('widgetScript');
        cy.visit('/');
        cy.get('#crew-widget elevenlabs-convai').should('not.exist');
        cy.get('script[src*="unpkg.com/@elevenlabs/convai-widget-embed"]').should('not.exist');

        // Selecting a guide without consent must not contact the third party.
        cy.get('.crew-card[data-crew="holly"]').click();
        cy.get('#crew-widget').should('contain.text', 'Nejdřív potvrď souhlas');
        cy.get('@widgetScript.all').should('have.length', 0);

        cy.get('#crew-consent').check();
        const seen = new Set();
        CREW.forEach((name) => {
            cy.get(`.crew-card[data-crew="${name}"]`).click();
            cy.get(`#crew-widget elevenlabs-convai[agent-id]`).should('have.length', 1)
                .invoke('attr', 'agent-id').then((id) => {
                    expect(id).to.match(/^agent_[a-z0-9]+$/);
                    seen.add(id);
                });
            cy.get(`.crew-card[data-crew="${name}"]`).should('have.attr', 'aria-pressed', 'true');
            cy.get('.crew-card[aria-pressed="true"]').should('have.length', 1);
        });
        cy.wrap(seen).its('size').should('eq', CREW.length);
        cy.get('@widgetScript.all').should('have.length', 1);

        // Consent can be withdrawn after loading; remove the widget and reset the selection.
        cy.get('#crew-consent').uncheck();
        cy.get('#crew-widget elevenlabs-convai').should('not.exist');
        cy.get('.crew-card[aria-pressed="true"]').should('have.length', 0);
    });

    it('says that the guides run in the ElevenLabs cloud', () => {
        cy.visit('/');
        cy.get('.crew-note').should('contain.text', 'ElevenLabs');
        cy.get('#crew-consent').should('exist').and('not.be.checked');
    });

    it('lazy-loads every image below the hero', () => {
        cy.visit('/');
        cy.get('img').not('.hero-bg-img').each(($img) => {
            expect($img.attr('loading'), $img.attr('src')).to.eq('lazy');
        });
    });
});
