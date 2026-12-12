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
}
