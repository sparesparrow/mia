// Generates the audience landing pages and the press kit for the published site.
//
// Every page is rendered once per language: Czech at <page>/index.html and English
// at <page>/en/index.html, so the language switch is a plain link and the pages
// need no runtime i18n. Old flat URLs (customers/<segment>.html) and the short
// professional aliases (developers/, mechanics/, testers/) become redirect stubs.
//
// Output goes to dist/, which .github/workflows/publish-pages.yml copies to the
// site root. See web/README.md for the full site map.

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const yaml = require('js-yaml');

const WEB_ROOT = path.join(__dirname, '..');
const distDir = path.join(WEB_ROOT, 'dist');
// Primary address (ADR-0027). GitHub Pages (https://sparesparrow.github.io/mia/) serves the same files as a mirror.
const SITE_URL = 'https://mia-suzmatra.vercel.app/';
const LANGUAGES = ['cs', 'en'];
const DEFAULT_LANGUAGE = 'cs';
const PILOT_URL = 'https://github.com/sparesparrow/mia/issues/new?title=';

fs.mkdirSync(distDir, { recursive: true });

const pageTemplate = fs.readFileSync(path.join(WEB_ROOT, 'template.html'), 'utf8');
const pressTemplate = fs.readFileSync(path.join(WEB_ROOT, 'press-template.html'), 'utf8');

function loadYaml(file) {
    return yaml.load(fs.readFileSync(path.join(WEB_ROOT, 'i18n', file), 'utf8'));
}

const site = loadYaml('site.yaml').site;

// A segment may override parts of site.yaml with its own `site:` block (for example the
// journalists page rewrites "what works today" in its own voice). Objects merge key by
// key; arrays and strings replace the shared value.
function mergeSite(base, override) {
    if (!override || typeof override !== 'object' || Array.isArray(override)) {
        return override === undefined ? base : override;
    }
    const merged = Object.assign({}, base);
    for (const [key, value] of Object.entries(override)) {
        merged[key] = mergeSite(base ? base[key] : undefined, value);
    }
    return merged;
}

// Segment pages. Text paths point into the segment's YAML namespace; each scenario
// has a title, an optional Font Awesome `icon` and either bullet `items` or a `text` paragraph.
const segments = [
    {
        name: 'business',
        yamlFile: 'business.yaml',
        stylesheet: 'customers/business/styles.css',
        heroImage: 'business.jpg',
        tagline: 'navigation.business_intelligence_on_wheels',
        heroTitle: 'hero.aipowered_business_vehicle_intelligence',
        heroSubtitle: 'page.description',
        scenariosTitle: 'solutions.business_solutions',
        scenarios: [
            {
                title: 'solutions.sales_teams', icon: 'fas fa-handshake',
                items: ['solutions.handsfree_crm_access', 'solutions.voicetotext_meeting_notes',
                    'solutions.lead_tracking_and_routing', 'solutions.territory_optimization']
            },
            {
                title: 'solutions.field_service_professionals', icon: 'fas fa-screwdriver-wrench',
                items: ['solutions.job_dispatch_integration', 'solutions.voiceactivated_checklists',
                    'solutions.realtime_eta_updates', 'solutions.service_report_generation']
            },
            {
                title: 'solutions.executive_transportation', icon: 'fas fa-user-tie',
                items: ['solutions.secure_voice_encryption', 'solutions.executive_calendar_sync',
                    'solutions.document_voice_review', 'solutions.privacyfirst_design']
            }
        ],
        pilotTitle: 'cta.ready_to_transform_your_business_fleet'
    },
    {
        name: 'family',
        yamlFile: 'family.yaml',
        stylesheet: 'customers/family/styles.css',
        heroImage: 'family.jpg',
        tagline: 'navigation.family_protection_first',
        heroTitle: 'hero.comprehensive_family_safety',
        heroSubtitle: 'page.description',
        scenariosTitle: 'content.protection_scenarios',
        scenarios: [
            {
                title: 'scenarios.parent_child_safety', icon: 'fas fa-child',
                items: ['scenarios.teen_driver_monitoring', 'scenarios.family_arrival_notifications',
                    'scenarios.safe_driving_alerts', 'scenarios.emergency_contact_system']
            },
            {
                title: 'scenarios.partner_safety', icon: 'fas fa-heart',
                items: ['scenarios.coupled_location_sharing', 'scenarios.mutual_safety_alerts',
                    'scenarios.trusted_partner_network', 'scenarios.privacy_controls']
            },
            {
                title: 'scenarios.senior_family_care', icon: 'fas fa-hand-holding-heart',
                items: ['scenarios.independence_monitoring', 'scenarios.health_safety_alerts',
                    'scenarios.battery_system_monitoring', 'scenarios.trusted_caregiver_network']
            }
        ],
        pilotTitle: 'cta.give_your_family_the_protection_they_deserve'
    },
    {
        name: 'musicians',
        yamlFile: 'musicians.yaml',
        stylesheet: 'customers/musicians/styles.css',
        heroImage: 'mobile-dj.jpg',
        bodyClass: 'theme-dark',
        tagline: 'navigation.mobile_music_revolution',
        heroTitle: 'hero.studiograde_features',
        heroSubtitle: 'page.description',
        scenariosTitle: 'navigation.performances',
        scenarios: [
            {
                title: 'features.mobile_dj_revolution', icon: 'fas fa-headphones',
                items: ['features.remote_deck_synchronization', 'features.live_streaming_capabilities',
                    'features.multicar_collaboration', 'features.emergency_backup_systems']
            },
            {
                title: 'features.band_collaboration', icon: 'fas fa-users',
                items: ['features.realtime_audio_sync', 'features.distributed_recording',
                    'features.cloud_collaboration', 'features.mobile_mixing_desk']
            },
            {
                title: 'features.solo_artist_freedom', icon: 'fas fa-guitar',
                items: ['features.creative_access_247', 'features.instant_recording_setup',
                    'features.mobile_performance_rig', 'features.creative_freedom']
            }
        ],
        pilotTitle: 'cta.ready_to_make_music_everywhere'
    },
    {
        name: 'journalists',
        yamlFile: 'gonzo.yaml',
        namespace: 'journalists',
        stylesheet: 'customers/journalists/styles.css',
        heroImage: 'investigator.jpg',
        bodyClass: 'theme-dark',
        tagline: 'navigation.gonzo_journalism',
        heroTitle: 'hero.main_title',
        heroSubtitle: 'hero.description',
        scenariosTitle: 'weaponry.title',
        scenarios: [
            { title: 'weaponry.anti_stalker_protocol.title', icon: 'fas fa-eye', text: 'weaponry.anti_stalker_protocol.description' },
            { title: 'weaponry.covert_ops_interface.title', icon: 'fas fa-book', text: 'weaponry.covert_ops_interface.description' },
            { title: 'weaponry.gonzo_command_center.title', icon: 'fas fa-user-secret', text: 'weaponry.gonzo_command_center.description' },
            { title: 'weaponry.matrix_tracking_map.title', icon: 'fas fa-microphone', text: 'weaponry.matrix_tracking_map.description' },
            { title: 'weaponry.obd_whisperer.title', icon: 'fas fa-car', text: 'weaponry.obd_whisperer.description' },
            { title: 'weaponry.dashcam.title', icon: 'fas fa-video', text: 'weaponry.dashcam.description' },
            { title: 'stories.gonzo_investigator.title', icon: 'fas fa-hand-pointer', text: 'stories.gonzo_investigator.description' },
            { title: 'stories.mobile_dj_revolution.title', icon: 'fas fa-volume-high', text: 'stories.mobile_dj_revolution.description' }
        ],
        pilotTitle: 'cta.ready_to_investigate'
    }
];

// Short aliases for the professional audiences; their content lives in MkDocs.
const roleRedirects = {
    developers: 'docs/for/developers/',
    mechanics: 'docs/for/mechanics/',
    testers: 'docs/for/testers/'
};

// Press kit images and their descriptions (web/i18n/site.yaml press.images); the first is the og:image.
const pressImages = site.press.images.map((image) => image.file);

// Link previews use a 1200x630 copy of an image (<name>-og.jpg next to it in assets/site), the size
// X, LinkedIn and Facebook show uncropped.
const ogImage = (file) => `${SITE_URL}assets/site/${file.replace(/\.jpg$/, '-og.jpg')}`;

function escapeHtml(value) {
    return String(value)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
}

function getPath(obj, dotted) {
    return dotted.split('.').reduce((node, key) => (node == null ? undefined : node[key]), obj);
}

// Resolve a {cs, en} entry. A missing key or language fails the build rather than
// shipping a raw key or the wrong language.
function tr(entry, lang, where) {
    if (!entry || typeof entry !== 'object' || typeof entry[lang] !== 'string') {
        throw new Error(`Missing ${lang} text for ${where}`);
    }
    return entry[lang];
}

function textAt(data, dotted, lang, where) {
    return tr(getPath(data, dotted), lang, `${where}.${dotted}`);
}

// {{name}} placeholders only; values are inserted as-is, so callers escape text
// and pass ready-made HTML for the repeated blocks.
function renderTemplate(template, values) {
    return template.replace(/\{\{([a-z_]+)\}\}/g, (match, key) => {
        if (!(key in values)) {
            throw new Error(`Template placeholder {{${key}}} has no value`);
        }
        return values[key];
    });
}

function langSuffix(lang) {
    return lang === DEFAULT_LANGUAGE ? '' : `${lang}/`;
}

function otherLanguage(lang) {
    return lang === 'cs' ? 'en' : 'cs';
}

// Path from a page in <dir>/<lang suffix> back to the site root.
function rootFor(lang) {
    return lang === DEFAULT_LANGUAGE ? '../' : '../../';
}

function writeFile(relPath, content) {
    const target = path.join(distDir, relPath);
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, content);
    console.log(`✓ Wrote ${relPath}`);
}

function copyFile(srcRel, destRel) {
    const target = path.join(distDir, destRel);
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.copyFileSync(path.join(WEB_ROOT, srcRel), target);
}

function redirectPage(target) {
    const href = escapeHtml(target);
    return `<!DOCTYPE html>
<html lang="cs">
<head>
    <meta charset="UTF-8">
    <meta name="robots" content="noindex">
    <meta http-equiv="refresh" content="0; url=${href}">
    <link rel="canonical" href="${href}">
    <title>MIA</title>
</head>
<body>
    <p><a href="${href}">MIA</a></p>
</body>
</html>
`;
}

function sharedValues(lang, pageDir, s = site) {
    const root = rootFor(lang);
    const other = otherLanguage(lang);
    const t = (entry, where) => escapeHtml(tr(entry, lang, `site.${where}`));
    const audience = (name) => t(s.audiences[name], `audiences.${name}`);
    const suffix = langSuffix(lang);

    const customerLinks = segments
        .map((seg) => `<li><a href="${root}${seg.name}/${suffix}">${audience(seg.name)}</a></li>`)
        .join('');
    const professionalLinks = Object.keys(roleRedirects)
        .map((role) => `<li><a href="${root}${roleRedirects[role]}">${audience(role)}</a></li>`)
        .concat(`<li><a href="${root}press/${suffix}">${audience('press')}</a></li>`)
        .join('');
    const projectLinks = [
        `<li><a href="${root}${suffix}">${t(s.footer.manifesto, 'footer.manifesto')}</a></li>`,
        `<li><a href="${root}docs/">${t(s.footer.documentation, 'footer.documentation')}</a></li>`,
        `<li><a href="https://github.com/sparesparrow/mia">${t(s.footer.source, 'footer.source')}</a></li>`
    ].join('');

    const column = (title, links) =>
        `<div class="footer-column"><h4>${title}</h4><ul>${links}</ul></div>`;

    return {
        lang,
        root,
        lang_suffix: suffix,
        other_lang: other,
        other_lang_href: lang === DEFAULT_LANGUAGE ? `${other}/` : '../',
        canonical: `${SITE_URL}${pageDir}/${suffix}`,
        url_cs: `${SITE_URL}${pageDir}/`,
        url_en: `${SITE_URL}${pageDir}/en/`,
        language_switch: t(s.language_switch, 'language_switch'),
        skip_link: t(s.skip_link, 'skip_link'),
        og_locale: lang === 'cs' ? 'cs_CZ' : 'en_GB',
        site_tagline: t(s.tagline, 'tagline'),
        nav_all_pages: t(s.nav.all_pages, 'nav.all_pages'),
        docs_button: t(s.pilot.docs, 'pilot.docs'),
        today_title: t(s.today.title, 'today.title'),
        today_link: t(s.today.link, 'today.link'),
        copyright: t(s.footer.copyright, 'footer.copyright'),
        footer_html: [
            column(t(s.footer.customers, 'footer.customers'), customerLinks),
            column(t(s.footer.professionals, 'footer.professionals'), professionalLinks),
            column(t(s.footer.project, 'footer.project'), projectLinks)
        ].join('\n                    ')
    };
}

function renderSegment(segment, lang) {
    const data = loadYaml(segment.yamlFile)[segment.namespace || segment.name];
    const s = mergeSite(site, data.site);
    const where = segment.name;
    const text = (dotted) => escapeHtml(textAt(data, dotted, lang, where));
    const t = (entry, name) => escapeHtml(tr(entry, lang, `site.${name}`));

    const card = (icon, title, body) =>
        `<div class="feature-card"><div class="feature-icon"><i class="${icon}" aria-hidden="true"></i></div>` +
        `<h3>${title}</h3>${body}</div>`;
    const todayIcons = ['fas fa-gauge-high', 'fas fa-car', 'fas fa-id-card', 'fas fa-microphone',
        'fas fa-mobile-screen', 'fas fa-microchip'];

    const values = Object.assign(sharedValues(lang, segment.name, s), {
        segment: segment.name,
        body_class: segment.bodyClass || '',
        segment_base: lang === DEFAULT_LANGUAGE ? '' : '../',
        title: `${text('page.title')}`,
        description: text('page.description'),
        tagline: text(segment.tagline),
        hero_image: segment.heroImage,
        og_image: ogImage(segment.heroImage),
        hero_title: text(segment.heroTitle),
        hero_subtitle: text(segment.heroSubtitle),
        facts_html: s.facts
            .map((fact, i) => `<li>${t(fact, `facts.${i}`)}</li>`)
            .join('\n                    '),
        nav_today: t(s.nav.today, 'nav.today'),
        nav_scenarios: t(s.nav.scenarios, 'nav.scenarios'),
        nav_technology: t(s.nav.technology, 'nav.technology'),
        nav_pilot: t(s.nav.pilot, 'nav.pilot'),
        today_intro: t(s.today.intro, 'today.intro'),
        today_html: s.today.items
            .map((item, i) => card(todayIcons[i % todayIcons.length],
                t(item.title, `today.items.${i}.title`),
                `<p>${t(item.text, `today.items.${i}.text`)}</p>`))
            .join('\n                '),
        scenarios_label: t(s.scenarios.label, 'scenarios.label'),
        scenarios_title: text(segment.scenariosTitle),
        scenarios_note: t(s.scenarios.note, 'scenarios.note'),
        scenarios_html: segment.scenarios
            .map((scenario) => {
                const body = scenario.items
                    ? `<ul>${scenario.items.map((item) => `<li>${text(item)}</li>`).join('')}</ul>`
                    : `<p>${text(scenario.text)}</p>`;
                return card(scenario.icon || 'fas fa-route', text(scenario.title), body);
            })
            .join('\n                '),
        technology_title: t(s.technology.title, 'technology.title'),
        technology_html: s.technology.items
            .map((item, i) =>
                `<div class="tech-card"><h3>${t(item.title, `technology.items.${i}.title`)}</h3>` +
                `<p>${t(item.text, `technology.items.${i}.text`)}</p></div>`)
            .join('\n                '),
        pilot_title: text(segment.pilotTitle),
        pilot_text: t(s.pilot.text, 'pilot.text'),
        pilot_button: t(s.pilot.button, 'pilot.button'),
        pilot_href: escapeHtml(PILOT_URL + encodeURIComponent(`Pilot: ${segment.name}`))
    });

    return renderTemplate(pageTemplate, values);
}

function renderPress(lang) {
    const press = site.press;
    const t = (entry, name) => escapeHtml(tr(entry, lang, `site.press.${name}`));
    const root = rootFor(lang);

    const values = Object.assign(sharedValues(lang, 'press'), {
        title: t(press.title, 'title'),
        description: t(press.description, 'description'),
        og_image: ogImage(pressImages[0]),
        lead: t(press.lead, 'lead'),
        facts_title: t(press.facts_title, 'facts_title'),
        facts_html: press.facts
            .map((fact, i) => `<tr><th scope="row">${t(fact.label, `facts.${i}.label`)}</th>` +
                `<td>${t(fact.value, `facts.${i}.value`)}</td></tr>`)
            .join('\n                    '),
        today_html: site.today.items
            .map((item, i) => `<li><strong>${escapeHtml(tr(item.title, lang, `today.${i}`))}.</strong> ` +
                `${escapeHtml(tr(item.text, lang, `today.${i}`))}</li>`)
            .join('\n                '),
        tone_title: t(press.tone_title, 'tone_title'),
        tone_text: t(press.tone_text, 'tone_text'),
        privacy_title: t(press.privacy_title, 'privacy_title'),
        privacy_text: t(press.privacy_text, 'privacy_text'),
        privacy_link: t(press.privacy_link, 'privacy_link'),
        images_title: t(press.images_title, 'images_title'),
        images_note: t(press.images_note, 'images_note'),
        images_html: press.images
            .map((image, i) => {
                const alt = t(image, `images.${i}`);
                return `<a href="${root}assets/site/${image.file}" download ` +
                    `aria-label="${t(press.download_label, 'download_label')} ${alt}">` +
                    `<img src="${root}assets/site/${image.file}" alt="${alt}" loading="lazy"></a>`;
            })
            .join('\n                '),
        contact_title: t(press.contact_title, 'contact_title'),
        contact_text: t(press.contact_text, 'contact_text'),
        contact_button: t(press.contact_button, 'contact_button'),
        contact_href: escapeHtml(PILOT_URL + encodeURIComponent('Press enquiry'))
    });

    return renderTemplate(pressTemplate, values);
}

for (const segment of segments) {
    console.log(`Generating ${segment.name}...`);
    for (const lang of LANGUAGES) {
        writeFile(path.join(segment.name, langSuffix(lang), 'index.html'), renderSegment(segment, lang));
    }
    copyFile(segment.stylesheet, path.join(segment.name, 'styles.css'));
    // Keep the old flat URLs working.
    writeFile(path.join('customers', `${segment.name}.html`), redirectPage(`../${segment.name}/`));
}

console.log('Generating press kit...');
for (const lang of LANGUAGES) {
    writeFile(path.join('press', langSuffix(lang), 'index.html'), renderPress(lang));
}

for (const [role, target] of Object.entries(roleRedirects)) {
    writeFile(path.join(role, 'index.html'), redirectPage(`../${target}`));
}

// Shared stylesheet and the images the pages reference, so dist/ previews on its own.
copyFile('site.css', 'site.css');
const siteAssets = path.join(WEB_ROOT, 'assets', 'site');
for (const file of fs.readdirSync(siteAssets)) {
    copyFile(path.join('assets', 'site', file), path.join('assets', 'site', file));
}

// The English homepage is a hand-maintained translation of web/index.html (web/en/index.html). Copying it into
// dist/ publishes it with the generated pages and puts its inline scripts into the CSP hashes below.
copyFile(path.join('en', 'index.html'), path.join('en', 'index.html'));

// robots.txt and sitemap.xml for the published site. URLs use the canonical host (SITE_URL).
const sitemapPaths = [
    '',
    'en/',
    'docs/',
    ...segments.map((seg) => seg.name).concat('press')
        .flatMap((page) => LANGUAGES.map((lang) => `${page}/${langSuffix(lang)}`)),
    ...Object.values(roleRedirects)
];
writeFile('sitemap.xml', [
    '<?xml version="1.0" encoding="UTF-8"?>',
    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ...sitemapPaths.map((rel) => `  <url><loc>${escapeHtml(SITE_URL + rel)}</loc></url>`),
    '</urlset>',
    ''
].join('\n'));
writeFile('robots.txt', `User-agent: *\nAllow: /\n\nSitemap: ${SITE_URL}sitemap.xml\n`);

// Security headers for the Vercel mirror (REQ-WEB-005). Vercel deploys the gh-pages branch, whose root is
// web/dist/ plus the homepage, so dist/vercel.json lands at the deployment root. GitHub Pages ignores it.
// The full Content-Security-Policy is report-only: it lists every host the pages and the ElevenLabs widget
// load from, and the sha256 of every inline script, so violations show in the browser console without
// breaking the voice guides. Only the directives that cannot break the pages are enforced.
function inlineScriptHashes(html) {
    return [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)]
        .map((m) => `'sha256-${crypto.createHash('sha256').update(m[1], 'utf8').digest('base64')}'`);
}

function listHtml(dir) {
    return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
        const full = path.join(dir, entry.name);
        if (entry.isDirectory()) {
            return listHtml(full);
        }
        return entry.name.endsWith('.html') ? [full] : [];
    });
}

const scriptHashes = [...new Set(
    listHtml(distDir)
        .concat(['index.html', '404.html'].map((file) => path.join(WEB_ROOT, file)))
        .flatMap((file) => inlineScriptHashes(fs.readFileSync(file, 'utf8')))
)].sort();

const ELEVENLABS = ['https://api.elevenlabs.io', 'https://api.us.elevenlabs.io', 'https://*.elevenlabs.io',
    'wss://api.elevenlabs.io', 'wss://api.us.elevenlabs.io', 'wss://*.elevenlabs.io',
    'https://*.livekit.cloud', 'wss://*.livekit.cloud'];
const reportOnlyPolicy = [
    "default-src 'self'",
    `script-src 'self' ${scriptHashes.join(' ')} https://unpkg.com`,
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdnjs.cloudflare.com",
    "font-src 'self' data: https://fonts.gstatic.com https://cdnjs.cloudflare.com",
    "img-src 'self' data: blob: https://storage.googleapis.com",
    `connect-src 'self' https://unpkg.com ${ELEVENLABS.join(' ')}`,
    "media-src 'self' blob: data:",
    "worker-src 'self' blob:",
    "frame-ancestors 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'"
].join('; ');

// GitHub Pages serves the site under /mia/, Vercel at the host root. 404.html is shared: its links use
// absolute /mia/ paths, and an inline script rewrites them to the right base at runtime. On Vercel, a visitor
// without JavaScript (or a crawler), or anyone arriving on a GitHub-Pages-style /mia/... URL, would still
// get only dead links, so Vercel redirects /mia/... to the root (REQ-WEB-002).
const vercelRedirects = [
    { source: '/mia', destination: '/', permanent: false },
    // `:path*` does not match a trailing slash on Vercel (/mia/business/ stayed a 404), and every page URL
    // ends in one, so take the whole rest of the path with a regex parameter instead.
    { source: '/mia/:path(.*)', destination: '/:path', permanent: false }
];

writeFile('vercel.json', JSON.stringify({
    redirects: vercelRedirects,
    headers: [
        {
            source: '/(.*)',
            headers: [
                { key: 'X-Content-Type-Options', value: 'nosniff' },
                { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
                { key: 'X-Frame-Options', value: 'SAMEORIGIN' },
                { key: 'Permissions-Policy', value: 'camera=(), geolocation=(), microphone=(self), payment=(), usb=()' },
                { key: 'Content-Security-Policy', value: "frame-ancestors 'self'; object-src 'none'; base-uri 'self'" }
            ]
        },
        {
            // MkDocs pages under docs/ have their own inline scripts; the report-only policy covers the site pages.
            source: '/((?!docs/).*)',
            headers: [
                { key: 'Content-Security-Policy-Report-Only', value: reportOnlyPolicy }
            ]
        }
    ]
}, null, 2) + '\n');

console.log('🎉 All pages generated successfully!');
