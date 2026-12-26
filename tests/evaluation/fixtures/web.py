"""Deterministic synthetic HTML and iXBRL fixtures for static web extraction."""

from __future__ import annotations

from collections.abc import Callable


def html_react_streaming_ssr() -> bytes:
    """React Streaming SSR HTML with B:* placeholder and hidden S:* article payload."""
    return (
        b"<!doctype html><html><head><title>RNS Announcement</title></head><body>"
        b'<div hidden="until-found">Ordinary UI modal chrome</div>'
        b'<template id="B:8"><p>Loading...</p></template>'
        b'<div hidden id="S:8"><article><h1>13:1 Share Consolidation</h1>'
        b"<p>Substantive RNS disclosure text confirming 13:1 share consolidation "
        b"and admission of new ordinary shares on AIM.</p></article></div>"
        b"<script>$RC('B:8','S:8')</script>"
        b"</body></html>"
    )


def html_unhydrated_ssr_shell() -> bytes:
    """Unhydrated Streaming SSR shell with Loading placeholder and no S:* payload."""
    return (
        b"<!doctype html><html><head><title>Issuer Portal</title></head><body>"
        b'<div id="root"><template id="B:0"><p>Loading...</p></template></div>'
        b'<script src="/static/app.bundle.js"></script>'
        b"</body></html>"
    )


def html_noscript_substantive() -> bytes:
    """Full article index enclosed inside a substantive <noscript> fallback."""
    return (
        b"<!doctype html><html><head><title>6ix Corporate Update</title></head><body>"
        b'<div id="app"></div>'
        b"<noscript><article><h2>Production Milestone Announced</h2>"
        b"<p>Company achieved 1,250 barrels of oil equivalent per day across "
        b"core operating fields with zero debt drawn.</p></article></noscript>"
        b"<script src='/static/client.js'></script>"
        b"</body></html>"
    )


def html_noscript_js_gate() -> bytes:
    """Interstitial JS gate whose <noscript> asks the user to enable JavaScript."""
    return (
        b"<!doctype html><html><head><title>Security Check</title></head><body>"
        b"<noscript><p>Please enable JavaScript and cookies to continue.</p></noscript>"
        b"<script>window.challengeRun = true;</script>"
        b"</body></html>"
    )


def html_noscript_gtm_pixel() -> bytes:
    """Readable article carrying a 0x0 Google Tag Manager <noscript> pixel."""
    return (
        b"<!doctype html><html><head><title>Investegate Release</title></head><body>"
        b'<noscript><iframe src="https://www.googletagmanager.com/ns.html" '
        b'height="0" width="0" style="display:none;visibility:hidden"></iframe></noscript>'
        b"<main><article><h1>Final Results</h1>"
        b"<p>Revenue increased 12% year-on-year to GBP 48.2 million.</p>"
        b"</article></main></body></html>"
    )


def html_shadow_dom_open_vs_closed() -> bytes:
    """Declarative open shadow DOM alongside closed shadow, hidden div, and script template."""
    return (
        b"<!doctype html><html><head><title>Shadow Comparison</title></head><body>"
        b'<div id="host-open"><template shadowrootmode="open">'
        b"<section><p>Aura 13:1 consolidation confirmed at 0.026 USD rights price.</p></section>"
        b"</template></div>"
        b'<div id="host-closed"><template shadowrootmode="closed">'
        b"<section><p>Closed shadow secret text</p></section>"
        b"</template></div>"
        b"<div hidden><p>Hammerson hidden exchange notice</p></div>"
        b'<template id="js-tmpl"><p>Inert template body</p></template>'
        b'<script>const t = document.getElementById("js-tmpl");</script>'
        b"</body></html>"
    )


def html_article_landmarks_jsonld() -> bytes:
    """Article page with nav/footer chrome, OG tags, JSON-LD @graph, and benign CF script."""
    return (
        b"<!doctype html><html><head>"
        b"<title>Quarterly Letter</title>"
        b'<meta property="og:title" content="Quarterly Letter">'
        b'<meta name="author" content="J. Analyst">'
        b'<script type="application/ld+json">'
        b'{"@graph":[{"@type":"Article","headline":"Quarterly Letter",'
        b'"author":{"@type":"Person","name":"J. Analyst"},'
        b'"datePublished":"2026-10-15"}]}'
        b"</script>"
        b'<script src="/cdn-cgi/challenge-platform/scripts/jsd/main.js"></script>'
        b"</head><body>"
        b"<nav><a href='/'>Home</a> | <a href='/pricing'>Pricing</a></nav>"
        b"<main><article><h1>Quarterly Letter</h1>"
        b"<p>Operating cash flow remained positive throughout the third quarter, "
        b"covering capital expenditure twice over while reducing net leverage.</p>"
        b"</article></main>"
        b"<footer>Copyright 2026 Issuer Ltd. Terms and Cookies.</footer>"
        b"</body></html>"
    )


def html_cloudflare_challenge() -> bytes:
    """Cloudflare challenge page identified by interstitial title without article body."""
    return (
        b"<!doctype html><html><head><title>Just a moment...</title></head><body>"
        b'<div id="cf-wrapper"><p>Checking if the site connection is secure.</p></div>'
        b"</body></html>"
    )


def html_tracking_iframes_and_srcdoc() -> bytes:
    """HTML pairing 1x1 and 0x0 tracking iframes with one substantive iframe srcdoc."""
    return (
        b"<!doctype html><html><body>"
        b'<iframe src="https://tracker.invalid/px" width="1" height="1"></iframe>'
        b'<iframe src="https://tracker.invalid/zero" width="0" height="0"></iframe>'
        b'<iframe srcdoc="<p>Embedded Notice Table: Offer Price 105 pence</p>"></iframe>'
        b"<p>Primary release header text.</p>"
        b"</body></html>"
    )


def html_cfemail_and_pdf2htmlex() -> bytes:
    """Cloudflare data-cfemail span alongside pdf2htmlEX pagination, base64 image, and kerning."""
    tiny_png_b64 = b"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
    return (
        b"<!doctype html><html><body>"
        b'<div id="pf1">'
        b'<img alt="bg" src="data:image/png;base64,' + tiny_png_b64 + b'"/>'
        b'<div><span>Rev</span><span class="_ _0"></span><span>enue 2025</span></div>'
        b'<p>Contact: <a class="__cf_email__" data-cfemail="70191e161f301508111d001c155e131f1d">'
        b"[email&#160;protected]</a></p>"
        b"</div></body></html>"
    )


def html_financial_tables_and_unclosed_head() -> bytes:
    """Malformed unclosed <head> with colspan merged headers and nested table structure."""
    return (
        b"<!doctype html><html><head><title>Genus Style Archive</title>"
        b'<meta charset="utf-8">'
        b"<body>"
        b"<table><thead>"
        b'<tr><th rowspan="2">Metric</th><th colspan="2">Position</th></tr>'
        b"<tr><th>Long</th><th>Short</th></tr>"
        b"</thead><tbody>"
        b"<tr><td>Ordinary Shares</td><td>1,250,000</td><td>0</td></tr>"
        b"<tr><td>Details</td><td colspan='2'>"
        b"<table><tr><th>Tranche</th><th>Price</th></tr><tr><td>A</td><td>450p</td></tr></table>"
        b"</td></tr></tbody></table></body></html>"
    )


def ixbrl_signed_scaled_continuations() -> bytes:
    """XHTML iXBRL carrying hidden facts, scale=6 sign=-, fixed-zero, and continuations."""
    return (
        b'<?xml version="1.0" encoding="utf-8"?>\n'
        b"<!DOCTYPE html>\n"
        b'<html xmlns="http://www.w3.org/1999/xhtml" '
        b'xmlns:ix="http://www.xbrl.org/2013/inlineXBRL" '
        b'xmlns:ixt="http://www.xbrl.org/inlineXBRL/transformation/2020-02-12" '
        b'xmlns:ifrs="https://xbrl.ifrs.org/taxonomy/2023-03-23/ifrs-full">\n'
        b"<head><title>ESEF Financial Report</title></head><body>\n"
        b'<ix:header><ix:hidden><ix:nonFraction name="ifrs:HiddenInternalMetric" '
        b'contextRef="ctx1" unitRef="gbp" decimals="0">HiddenFact999</ix:nonFraction>'
        b"</ix:hidden></ix:header>\n"
        b"<table><tr><td>Operating Loss</td><td>"
        b'<ix:nonFraction name="ifrs:ProfitLossFromOperatingActivities" '
        b'contextRef="ctx1" unitRef="gbp" decimals="-6" scale="6" sign="-">1,369</ix:nonFraction>'
        b"</td><td>"
        b'<ix:nonFraction name="ifrs:ImpairmentLoss" contextRef="ctx1" unitRef="gbp" '
        b'decimals="0" format="ixt:fixed-zero">-</ix:nonFraction>'
        b"</td></tr></table>\n"
        b'<p><ix:nonNumeric name="ifrs:DisclosureNote" contextRef="ctx1" continuedAt="c2">'
        b"Narrative Part 1 <ix:exclude>Page 4 Running Header</ix:exclude>"
        b"</ix:nonNumeric></p>\n"
        b'<p><ix:continuation id="c2">Narrative Part 2 Complete.</ix:continuation></p>\n'
        b"</body></html>\n"
    )


def ixbrl_issb_sustainability() -> bytes:
    """XHTML iXBRL carrying IFRS S2 GHG, carbon credit fixed-zero, remuneration & continuation."""
    return (
        b'<?xml version="1.0" encoding="utf-8"?>\n'
        b"<!DOCTYPE html>\n"
        b'<html xmlns="http://www.w3.org/1999/xhtml" '
        b'xmlns:ix="http://www.xbrl.org/2013/inlineXBRL" '
        b'xmlns:ixt="http://www.xbrl.org/inlineXBRL/transformation/2020-02-12" '
        b'xmlns:ifrs-s2="https://xbrl.ifrs.org/taxonomy/2024-04-26/ifrs-s2">\n'
        b"<head><title>ISSB S2 Climate Sustainability Disclosure</title></head><body>\n"
        b"<ix:header><ix:hidden>"
        b'<ix:nonNumeric name="ifrs-s2:InternalWorkingDraftNote" contextRef="ctx2025">'
        b"HiddenSustainabilityTaxonomyToken</ix:nonNumeric>"
        b"</ix:hidden></ix:header>\n"
        b'<table aria-label="IFRS S2 Climate Metrics">'
        b"<tr><td>Scope 1 (ktCO2e)</td><td>"
        b'<ix:nonFraction name="ifrs-s2:GrossScope1GreenhouseGasEmissions" '
        b'contextRef="ctx2025" unitRef="tco2e" decimals="-1" scale="3">14.25</ix:nonFraction>'
        b"</td></tr>"
        b"<tr><td>Scope 2 location-based (ktCO2e)</td><td>"
        b'<ix:nonFraction name="ifrs-s2:GrossScope2LocationBasedGreenhouseGasEmissions" '
        b'contextRef="ctx2025" unitRef="tco2e" decimals="-1" scale="3">38.40</ix:nonFraction>'
        b"</td></tr>"
        b"<tr><td>Scope 2 market-based (ktCO2e)</td><td>"
        b'<ix:nonFraction name="ifrs-s2:GrossScope2MarketBasedGreenhouseGasEmissions" '
        b'contextRef="ctx2025" unitRef="tco2e" decimals="-1" scale="3">4.12</ix:nonFraction>'
        b"</td></tr>"
        b"<tr><td>Scope 3 Category 15 Financed (MtCO2e)</td><td>"
        b'<ix:nonFraction name="ifrs-s2:GrossScope3Category15FinancedEmissions" '
        b'contextRef="ctx2025" unitRef="tco2e" decimals="-3" scale="6">0.612</ix:nonFraction>'
        b"</td></tr>"
        b"<tr><td>Carbon credits retired</td><td>"
        b'<ix:nonFraction name="ifrs-s2:CarbonCreditsRetired" contextRef="ctx2025" '
        b'unitRef="tco2e" decimals="0" format="ixt:fixed-zero">\xe2\x80\x94</ix:nonFraction>'
        b"</td></tr>"
        b"<tr><td>Internal carbon price (USD/tCO2e)</td><td>"
        b'<ix:nonFraction name="ifrs-s2:InternalCarbonPricePerMetricTonneCO2e" '
        b'contextRef="ctx2025" unitRef="usd_tco2e" decimals="0">95</ix:nonFraction>'
        b"</td></tr>"
        b"<tr><td>Climate-linked executive remuneration</td><td>"
        b'<ix:nonFraction name="ifrs-s2:PercentageOfExecutiveRemunerationLinkedToClimate" '
        b'contextRef="ctx2025" unitRef="pure" decimals="2" scale="-2">15</ix:nonFraction>%'
        b"</td></tr>"
        b"</table>\n"
        b'<p><ix:nonNumeric name="ifrs-s2:ClimateScenarioAnalysisNarrative" '
        b'contextRef="ctx2025" continuedAt="s2-cont-1">'
        b"Scenario analysis covers IEA NZE 2050 (1.5C)</ix:nonNumeric></p>\n"
        b'<p><ix:continuation id="s2-cont-1"> and NGFS Delayed Transition.</ix:continuation></p>\n'
        b"</body></html>\n"
    )


def html_article_markdown_links_tables_time() -> bytes:
    """signal-works Substack/blog archetype: article Markdown links, GFM table, blockquote, og:title, <time>."""
    return (
        b"<!doctype html><html><head>"
        b'<meta charset="utf-8">'
        b'<meta property="og:title" content="Reliable Extraction \xc2\xb7 Substack Edition">'
        b'<meta name="author" content="J. Researcher">'
        b"<title>Fallback Site | Substack</title></head><body>"
        b'<nav><a href="/home">Home</a> <a href="/archive">Archive</a> <a href="/about">About</a></nav>'
        b"<article><h1>Reliable Extraction</h1>"
        b'<time datetime="2026-10-14T08:00:00Z">Oct 14, 2026</time>'
        b'<p>Read the <a href="https://example.com/spec">full specification</a> for details.</p>'
        b"<blockquote><p>Measure behavior on frozen bytes.</p></blockquote>"
        b"<table><tr><th>Metric</th><th>Value</th></tr>"
        b"<tr><td>Recall</td><td>0.99</td></tr></table>"
        b"</article>"
        b"<aside><p>Subscribe now chrome</p></aside>"
        b"<footer>Copyright 2026 Chrome Footer</footer>"
        b"</body></html>"
    )


def html_medium_member_preview() -> bytes:
    """signal-works Medium archetype: Member-only story banner retained in primary_article_markdown."""
    return (
        b"<!doctype html><html><head>"
        b'<meta property="og:title" content="Deep Architecture Notes">'
        b"<title>Deep Architecture Notes | Medium</title></head><body>"
        b'<nav><a href="/a">Sign in</a> <a href="/b">Write</a> <a href="/c">Membership</a></nav>'
        b"<article><p>Member-only story</p><h1>Deep Architecture Notes</h1>"
        b"<p>Introductory preview paragraph visible before the paywall boundary.</p>"
        b"</article><footer>Medium Footer Chrome</footer></body></html>"
    )


def html_fenced_code_custom_elements_li_pre() -> bytes:
    """signal-works GitHub/docs archetype: fenced <pre>, custom elements, <li><pre>, comments, open template."""
    return (
        b"<!doctype html><html><head><title>Repo Guide</title></head><body>"
        b"<main><turbo-frame id='repo'><react-app><article>"
        b"<h1>Install Guide</h1>"
        b"<div>Updated <relative-time datetime='2026-10-01'>yesterday</relative-time> by Alice</div>"
        b"<pre data-language='python'><code>"
        b"<button>Copy</button>"
        b"def run(n: int) -&gt; int:<!--$-->\n    return n * 2\n"
        b"<span style='display:none'>HIDDEN_TOKEN</span>"
        b"<template shadowrootmode='open'># open\n<span># tail</span></template>"
        b"</code></pre>"
        b"<pre lang='en'><code class='language-md'>Outer ```fence``` inside</code></pre>"
        b"<ul><li><p>Bootstrap environment:</p>"
        b"<pre lang='bash'><code>uv sync<br>uv run pytest</code></pre></li>"
        b"<li><table><tr><th>Key</th></tr><tr><td>Val</td></tr></table>"
        b"<pre><code>ok</code></pre></li></ul>"
        b"<details><summary>Advanced</summary><p>Expanded detail prose.</p></details>"
        b"</article></react-app></turbo-frame></main></body></html>"
    )


def html_ssr_sparse_nul_utf8() -> bytes:
    """signal-works kody.codes TanStack Start SSR archetype: sparse NUL bytes inside valid UTF-8 script."""
    return (
        b'<!doctype html><html><head><meta charset="utf-8"/>'
        b'<meta property="og:title" content="@pkg/secrets | Package"/></head><body>'
        b"<article><h1>Secrets Package</h1>"
        b"<p>Substantive package guide with deterministic installation steps.</p>"
        b"<pre data-language='bash'><code>kody install @pkg/secrets</code></pre>"
        b"</article>"
        b'<script>window.__R={matches:[{i:"__root__\x00{}",s:"ok"}]};</script>'
        b"</body></html>"
    )


def html_multi_article_changelog_peers() -> bytes:
    """signal-works x.ai/changelog archetype: sibling substantive <article> entries + large hydration script."""
    return (
        b"<!doctype html><html><head><title>Product Changelog</title></head><body>"
        b'<nav><a href="/1">Docs</a> <a href="/2">Pricing</a> <a href="/3">Blog</a></nav>'
        b"<div class='promo'>Outer sidebar promo banner text.</div>"
        b"<div class='feed'>"
        b"<article id='2026-12-18'><h2>Dec 18</h2><p>"
        + (b"Release entry alpha with new workflow actions. " * 6)
        + b"</p></article>"
        b"<article id='2026-12-16'><h2>Dec 16</h2><p>"
        + (b"Release entry beta with team workspace sharing. " * 6)
        + b"</p></article>"
        b"<article id='2026-12-14'><h2>Dec 14</h2><p>"
        + (b"Release entry gamma with native integrations. " * 6)
        + b"</p></article>"
        b"</div>"
        b'<script id="__NEXT_DATA__" type="application/json">{"pad":"'
        + (b"x" * 12000)
        + b'"}</script>'
        b"<footer>Changelog Footer Chrome</footer></body></html>"
    )


def html_multi_article_feature_cards_fallback() -> bytes:
    """signal-works ref.tools archetype: small <article> feature cards (<1/3 body) fall back to <body>."""
    return (
        b"<!doctype html><html><head><title>Workspace Product</title></head><body>"
        b'<nav><a href="/a">Home</a> <a href="/b">Docs</a> <a href="/c">Login</a></nav>'
        b"<section><h1>Workspace Overview</h1><p>"
        + (b"Detailed multiplayer documentation narrative for engineering teams. " * 18)
        + b"</p></section>"
        b"<section class='features'>"
        b"<article><p>Feature card one: hand off cleanly.</p></article>"
        b"<article><p>Feature card two: run agents anywhere.</p></article>"
        b"<article><p>Feature card three: review before merge.</p></article>"
        b"</section>"
        b"<footer>Landing Page Legal Footer</footer></body></html>"
    )


def html_deep_nested_spans_chrome_scale() -> bytes:
    """signal-works solmaz.io archetype: deep nested inline spans + protected tables/headings under O(N) budget."""
    deep = (b"<span>" * 150) + b"DeepMathKernelToken" + (b"</span>" * 150)
    siblings = b"".join(f"<span>term_{i} </span>".encode("ascii") for i in range(300))
    return (
        b"<!doctype html><html><head><title>Throughput Upper Bounds</title></head><body>"
        b"<main><div>"
        b"<h1><a href='/a'>A</a> <a href='/b'>B</a> <a href='/c'>C</a> Bounds</h1>"
        b"<p>" + deep + b" " + siblings + b"</p>"
        b"<table><tr><td><div><a href='/1'>Q1</a> <a href='/2'>Q2</a> <a href='/3'>Q3</a></div></td><td>42</td></tr></table>"
        b"<div><a href='/x'>NavOne</a> <a href='/y'>NavTwo</a> <a href='/z'>NavThree</a></div>"
        b"<p>"
        + (b"Roofline memory bandwidth arithmetic intensity narrative. " * 15)
        + b"</p>"
        b"</div></main></body></html>"
    )


def html_adversarial_ixbrl_overflow_and_default_ns() -> bytes:
    """Adversarial iXBRL: scale='9999999' Decimal overflow + prefixless default iXBRL namespace hidden leak."""
    return (
        b'<?xml version="1.0" encoding="utf-8"?>\n'
        b'<html xmlns="http://www.w3.org/1999/xhtml" '
        b'xmlns:ix="http://www.xbrl.org/2013/inlineXBRL" '
        b'xmlns:qa="https://example.invalid/qa"><head><title>iXBRL Adversarial</title></head><body>'
        b'<p>CANARY_SCALE_SAFE <ix:nonFraction name="qa:Big" contextRef="c" unitRef="u" '
        b'scale="9999999">1</ix:nonFraction></p>'
        b'<div xmlns="http://www.xbrl.org/2013/inlineXBRL">'
        b'<hidden><nonNumeric name="qa:H" contextRef="c">HIDDEN_DEFAULT_IX_LEAK</nonNumeric></hidden>'
        b'<p><nonNumeric name="qa:V" contextRef="c">CANARY_DEFAULT_IX_VISIBLE</nonNumeric></p>'
        b"</div></body></html>"
    )


def html_adversarial_jsonld_rc_and_cf_title() -> bytes:
    """Adversarial HTML: JSON-LD $RC smuggling, Cloudflare-like article title, and mixed <noscript>."""
    prose = (
        b"During our annual interview the chief executive detailed capital allocation, "
        b"liquidity resilience, and long-term operating margin discipline across divisions. "
    ) * 10
    return (
        b'<!doctype html><html lang="en"><head><meta charset="utf-8">'
        b"<title>Just a moment with our CEO: Annual Interview</title></head><body>"
        b'<template id="B:1"><p>Loading1...</p></template>'
        b'<div hidden id="S:1"><p>CANARY_PROMOTED_S1</p></div>'
        b'<template id="B:3"><p>Loading3...</p></template>'
        b'<div hidden id="S:3"><p>HIDDEN_JSONLD_RC_LEAK</p></div>'
        b"<script>$RC('B:1','S:1')</script>"
        b'<script type="application/ld+json">{"note":"$RC(\'B:3\',\'S:3\')"}</script>'
        b"<noscript>"
        b'<iframe src="https://www.googletagmanager.com/ns.html?id=GTM-1" height="0" width="0"></iframe>'
        b"<p>CANARY_NOSCRIPT_MIXED</p></noscript>"
        b"<article><h1>CANARY_CEO_INTERVIEW</h1><p>"
        + prose
        + b"</p></article></body></html>"
    )


def html_adversarial_css_obfuscation_and_iso_cp1252() -> bytes:
    """Adversarial HTML: CSS obfuscation, visibility override, stylesheet rules, style regex traps, and WHATWG iso-8859-1."""
    html_str = (
        '<!doctype html><html lang="en"><head><meta charset="iso-8859-1">'
        "<title>CSS Adversarial</title>"
        "<style>"
        ".secret { display: none; } "
        "#ghost { visibility: hidden; } "
        "@media print { .screen-ok { display: none; } }"
        "</style></head><body>"
        "<!-- Example PDF header: %PDF-1.4 -->"
        "<p>CANARY_CP1252 \u20ac \u201cquoted\u201d \u2014 ok</p>"
        '<p class="screen-ok">CANARY_MEDIA_PRINT_SAFE</p>'
        "<p style=\"background:url('/bg?display:none'); --display:none\">CANARY_REGEX_TRAP_A</p>"
        '<p style="display:none-invalid">CANARY_REGEX_TRAP_B</p>'
        '<div style="dis/**/play:none">HIDDEN_COMMENT_SMUGGLE</div>'
        '<div style="visibility:hidden">HIDDEN_VIS_PARENT'
        '<span style="visibility:visible">CANARY_VIS_CHILD</span></div>'
        '<div style="opacity:0">HIDDEN_OPACITY</div>'
        '<div style="opacity:0;transform:translateY(14px)">CANARY_FRAMER_REVEAL</div>'
        '<span style="font-size:0">HIDDEN_FONTSIZE</span>'
        '<span style="color:transparent">HIDDEN_COLOR</span>'
        '<div style="position:absolute;clip:rect(0,0,0,0)">HIDDEN_CLIP</div>'
        '<div style="position:absolute;left:-9999px">HIDDEN_OFFSCREEN</div>'
        '<div style="width:0;height:0;overflow:hidden">HIDDEN_ZERODIM</div>'
        '<p style="text-indent:-9999px">HIDDEN_INDENT</p>'
        '<div style="transform:scale(0)">HIDDEN_SCALE0</div>'
        '<div class="secret">HIDDEN_CLASS_RULE</div>'
        '<div id="ghost">HIDDEN_ID_RULE</div>'
        "</body></html>"
    )
    return html_str.encode("cp1252")


def html_wave_a_colspan_ixbrl_nested_table() -> bytes:
    """Wave A regression: bounded colspan header alignment, iXBRL block table dedup, and 2x2 nested cell table."""
    return (
        b'<!doctype html><html xmlns="http://www.w3.org/1999/xhtml" xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"><body>'
        b"<table>"
        b"<tr><th></th><th colspan='2'>Revenue</th><th colspan='2'>Profit</th></tr>"
        b"<tr><th>Line</th><th>2025</th><th>2024</th><th>2025</th><th>2024</th></tr>"
        b"<tr><td>Group</td><td>100</td><td>90</td><td>20</td><td>15</td></tr>"
        b"</table>"
        b'<ix:nonNumeric name="x:note" contextRef="c1" continuedAt="k1">Segment intro</ix:nonNumeric>'
        b'<ix:continuation id="k1"><ix:continuation id="k2">UNIQUE_CONT_PHRASE</ix:continuation>'
        b"<table><tr><th>Segment</th><th>2024</th></tr>"
        b"<tr><td>Thermal</td><td>418.2</td></tr></table></ix:continuation>"
        b"<table><tr><td>Price(s) and volume(s)</td>"
        b"<td><table><tr><th>Price(s)</th><th>Volume(s)</th></tr>"
        b"<tr><td>855.519p</td><td>3,072</td></tr></table></td></tr></table>"
        b"</body></html>"
    )


def html_wave_b_katex_article_precision() -> bytes:
    """Wave B regression: KaTeX dedup, aria-hidden modal/copy chrome, link-density exemptions, main header, and quote aside."""
    return (
        b"<html><body><main id='js-repo-pjax-container'>"
        b"<div>Go to file Latest commit Releases</div>"
        b"<article class='markdown-body'><h1>Bounds</h1>"
        b"<p>If <span class='katex'><span class='katex-mathml'><math><mrow><mi>D</mi><mo>=</mo><mi>C</mi><mi>R</mi></mrow>"
        b"<annotation encoding='application/x-tex'>D=CR</annotation></math></span>"
        b"<span class='katex-html' aria-hidden='true'>D=CR</span></span> "
        b"and <span class='katex'><span class='katex-mathml'><math><mfrac><mrow><mi>C</mi><mo>\xe2\x88\x92</mo><mi>W</mi></mrow><mi>K</mi></mfrac></math></span>"
        b"<span class='katex-html' aria-hidden='true'>(C-W)/K</span></span> "
        b"in <span class='katex'><span class='katex-mathml'><math><mrow><msup><mi>GB</mi><mn>2</mn></msup><mo>/s</mo></mrow></math></span>"
        b"<span class='katex-html' aria-hidden='true'>GB2/s</span></span> holds.</p>"
        b"<div class='copy-md-group'><button>Copy page</button></div>"
        b"<div class='copy-md-dropdown' aria-hidden='true'>Copy as Markdown</div>"
        b"<textarea class='vp-raw-markdown' aria-hidden='true'>RAW_DUP_TEXT</textarea>"
        b"<div class='modal fade' aria-hidden='true'>Cookie modal disclaimer</div>"
        b"<p class='authors'><a href='/a'>Alice</a>, <a href='/b'>Bob</a>, <a href='/c'>Carol</a></p>"
        b"<div id='staff'><h2>Instructors</h2><a href='/1'>D1</a> <a href='/2'>D2</a> <a href='/3'>D3</a></div>"
        b"<ul><li>Section 8: "
        + b"Detailed table of contents description. "
        * 10
        + b"<ul><li><a href='#8.1'>8.1</a></li><li><a href='#8.2'>8.2</a></li><li><a href='#8.3'>8.3</a></li></ul></li></ul>"
        b"<aside class='quote no-group'><p>Quoted peer point.</p></aside>"
        b"<aside class='sidebar'>Sidebar noise</aside>"
        b"<p>" + b"Substantive technical narrative paragraph. " * 10 + b"</p>"
        b"</article></main></body></html>"
    )


def html_precutover_deep_dom_and_base64_prestrip() -> bytes:
    conts = b"".join(
        f'<ix:continuation id="c{i}" continuedAt="c{i + 1}"><span></span></ix:continuation>'.encode()
        for i in range(400)
    )
    return (
        b'<!doctype html><html xmlns="http://www.w3.org/1999/xhtml" xmlns:ix="http://www.xbrl.org/2013/inlineXBRL">'
        b'<head><style>@font-face{src:url("data:font/woff2;base64,'
        + (b"A" * 262_144)
        + b'")}</style></head><body>'
        + (b"<div>" * 240)
        + b'<ix:nonNumeric name="x:t" contextRef="r1" continuedAt="c0">START</ix:nonNumeric>'
        + b"<p>DEEP_ITERATIVE_DOM_SURVIVOR</p>"
        + (b"</div>" * 240)
        + conts
        + b'<ix:continuation id="c400"><p>CONT_CHAIN_END</p></ix:continuation>'
        + b'<img src="data:image/png;base64,'
        + (b"B" * 262_144)
        + b'"/><p>POST_BASE64_FACT 456,789</p></body></html>'
    )


def html_microscope_rowspan_sup_pua() -> bytes:
    """Microscope regression: W3C rowspan+colspan grids, numeric sup footnotes, and PUA/C0 cleanup."""
    return (
        b"<!doctype html><html><body>"
        b"<table>"
        b"<tr><th rowspan='2'>Segment</th><th rowspan='2'>Unit</th>"
        b"<th colspan='2'>FY Results</th></tr>"
        b"<tr><th>2024<sup>1</sup></th><th>2023<sup>2</sup></th></tr>"
        b"<tr><td rowspan='2'>Core</td><td>Alpha</td><td>100</td><td>90</td></tr>"
        b"<tr><td>Beta</td><td>200</td><td>180</td></tr>"
        b"</table>"
        b"<p>Metric 6.0<sup>3</sup> on the 2<sup>nd</sup> review.</p>"
        + "<p>\uf0b7 Clean item\ue003\x02</p>".encode()
        + b"</body></html>"
    )


WEB_FIXTURES: dict[str, Callable[[], bytes]] = {
    "html_react_streaming_ssr": html_react_streaming_ssr,
    "html_unhydrated_ssr_shell": html_unhydrated_ssr_shell,
    "html_noscript_substantive": html_noscript_substantive,
    "html_noscript_js_gate": html_noscript_js_gate,
    "html_noscript_gtm_pixel": html_noscript_gtm_pixel,
    "html_shadow_dom_open_vs_closed": html_shadow_dom_open_vs_closed,
    "html_article_landmarks_jsonld": html_article_landmarks_jsonld,
    "html_cloudflare_challenge": html_cloudflare_challenge,
    "html_tracking_iframes_and_srcdoc": html_tracking_iframes_and_srcdoc,
    "html_cfemail_and_pdf2htmlex": html_cfemail_and_pdf2htmlex,
    "html_financial_tables_and_unclosed_head": html_financial_tables_and_unclosed_head,
    "ixbrl_signed_scaled_continuations": ixbrl_signed_scaled_continuations,
    "ixbrl_issb_sustainability": ixbrl_issb_sustainability,
    "html_article_markdown_links_tables_time": html_article_markdown_links_tables_time,
    "html_medium_member_preview": html_medium_member_preview,
    "html_fenced_code_custom_elements_li_pre": html_fenced_code_custom_elements_li_pre,
    "html_ssr_sparse_nul_utf8": html_ssr_sparse_nul_utf8,
    "html_multi_article_changelog_peers": html_multi_article_changelog_peers,
    "html_multi_article_feature_cards_fallback": html_multi_article_feature_cards_fallback,
    "html_deep_nested_spans_chrome_scale": html_deep_nested_spans_chrome_scale,
    "html_adversarial_ixbrl_overflow_and_default_ns": html_adversarial_ixbrl_overflow_and_default_ns,
    "html_adversarial_jsonld_rc_and_cf_title": html_adversarial_jsonld_rc_and_cf_title,
    "html_adversarial_css_obfuscation_and_iso_cp1252": html_adversarial_css_obfuscation_and_iso_cp1252,
    "html_wave_a_colspan_ixbrl_nested_table": html_wave_a_colspan_ixbrl_nested_table,
    "html_wave_b_katex_article_precision": html_wave_b_katex_article_precision,
    "html_precutover_deep_dom_and_base64_prestrip": html_precutover_deep_dom_and_base64_prestrip,
    "html_microscope_rowspan_sup_pua": html_microscope_rowspan_sup_pua,
}
