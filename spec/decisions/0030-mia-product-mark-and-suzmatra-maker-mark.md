# 0030. MIA is the product mark; SUZMATRA is the maker's mark

- Status: Accepted
- Date: 2026-11-29
- Requirements: REQ-WEB-009

## Context

The homepage header showed only the SUZMATRA emblem, a chrome S in red and silver arcs, and the generated audience
pages showed only the word MIA. Visitors to the homepage did not see the product name, and the emblem's gradients
and outlines blur below 64 px, so it cannot serve as a favicon or an app icon. The homepage speaks to the anarchist
and ancap audience (the disobedience section and its quotes), whose colours are black and gold, while the page was
red, cyan and yellow.

## Decision

- MIA, the product, has its own mark: a flat monogram (direction C of the logo brainstorm) whose I is a bar with a
  dot in the page's accent colour. It is inline SVG, so each audience page colours it with its own theme.
- SUZMATRA, the company, appears in the header only as the line "by SUZMATRA" and as its emblem once, beside the
  copyright in the footer.
- The homepage (Czech and English) uses a black-and-gold theme (`body.theme-ancap`) and a gold copy of the
  SUZMATRA emblem. The gonzo stylesheet keeps red as its default, with every colour a custom property.

## Consequences

- A different MIA mark replaces the same inline SVG in `web/template.html`, `web/press-template.html`,
  `web/index.html` and `web/en/index.html`, and keeps the `mia-logo` class the smoke test looks for.
- Another audience can get a theme by redefining the gonzo or segment custom properties, without editing the rules.
- The SUZMATRA emblem itself is unchanged; a simplified company mark would be a separate decision.
