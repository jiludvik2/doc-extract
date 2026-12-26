"""Wave 2 comprehensive unit and feature tests for ``doc_extract.html``."""

from __future__ import annotations

import hashlib
from pathlib import Path

from doc_extract.html import (
    HtmlDocument,
    HtmlFailure,
    HtmlOptions,
    extract_html,
    extract_iframe_srcdoc,
)
from tests.evaluation.fixtures.archives import (
    gz_single_html,
    html_cp1252_fallback,
    html_us_ascii_utf8_pound,
    html_utf16_spoof,
    legacy_doc_ole2,
    rar5_magic,
    tar_archive,
    xml_doctype_reject,
    xml_valid_standalone,
    zip_general_multi,
)
from tests.evaluation.fixtures.pdf import pdf_minimal_digital
from tests.evaluation.fixtures.web import (
    html_article_landmarks_jsonld,
    html_cfemail_and_pdf2htmlex,
    html_cloudflare_challenge,
    html_financial_tables_and_unclosed_head,
    html_noscript_gtm_pixel,
    html_noscript_js_gate,
    html_noscript_substantive,
    html_react_streaming_ssr,
    html_shadow_dom_open_vs_closed,
    html_tracking_iframes_and_srcdoc,
    html_unhydrated_ssr_shell,
    ixbrl_issb_sustainability,
    ixbrl_signed_scaled_continuations,
)


def test_html_encodings_and_anti_spoof() -> None:
    # TF-11: us-ascii declaration overridden strictly to UTF-8
    res11 = extract_html(html_us_ascii_utf8_pound(), declared_hint=".html")
    assert isinstance(res11, HtmlDocument)
    assert res11.outcome == "usable"
    assert res11.resolved_encoding == "utf-8"
    assert "encoding_override" in res11.metadata.computed_notices
    assert "£250,000 per annum" in res11.plain_reading_order
    assert "Â£" not in res11.plain_reading_order

    # TF-12: Windows-1252 single-byte fallback
    res12 = extract_html(html_cp1252_fallback())
    assert isinstance(res12, HtmlDocument)
    assert res12.outcome == "usable"
    assert res12.resolved_encoding == "cp1252"
    assert "single_byte_fallback" in res12.metadata.computed_notices
    assert "£1.25 per share" in res12.plain_reading_order

    # TF-13: Un-BOMed UTF-16LE anti-spoof rejection
    err13 = extract_html(html_utf16_spoof())
    assert isinstance(err13, HtmlFailure)
    assert err13.error_code == "invalid_encoding"

    # Advisory charset override notice only when different from meta charset
    matching = extract_html(
        b'<meta charset="utf-8"><p>Valid UTF-8</p>',
        options=HtmlOptions(advisory_charset="utf-8"),
    )
    assert isinstance(matching, HtmlDocument)
    assert "encoding_override" not in matching.metadata.computed_notices

    differing = extract_html(
        b'<meta charset="iso-8859-1"><p>Override test</p>',
        options=HtmlOptions(advisory_charset="utf-8"),
    )
    assert isinstance(differing, HtmlDocument)
    assert "encoding_override" in differing.metadata.computed_notices


def test_html_ssr_noscript_shadow_and_challenges() -> None:
    # TF-59: React Streaming SSR ($RC) promotes S:8 and hides ordinary hidden chrome
    res59 = extract_html(html_react_streaming_ssr())
    assert isinstance(res59, HtmlDocument)
    assert res59.outcome == "usable"
    assert "13:1 share consolidation" in res59.plain_reading_order
    assert "Ordinary UI modal chrome" not in res59.plain_reading_order
    assert res59.gaps == ()

    # TF-60: Unhydrated SSR shell -> needs_render / fail_on_unusable
    res60 = extract_html(html_unhydrated_ssr_shell())
    assert isinstance(res60, HtmlDocument)
    assert res60.outcome == "needs_render"
    assert "[No text extracted]" not in res60.plain_reading_order
    assert [g.code for g in res60.gaps] == ["script_shell_only"]

    fail60 = extract_html(
        html_unhydrated_ssr_shell(),
        options=HtmlOptions(escalation_policy="fail_on_unusable"),
    )
    assert isinstance(fail60, HtmlFailure)
    assert fail60.error_code == "script_shell_only"

    # TF-61, TF-62, TF-63: 3-way <noscript>
    res61 = extract_html(html_noscript_substantive())
    assert isinstance(res61, HtmlDocument)
    assert res61.outcome == "usable"
    assert "1,250 barrels of oil equivalent per day" in res61.plain_reading_order

    res62 = extract_html(html_noscript_js_gate())
    assert isinstance(res62, HtmlDocument)
    assert res62.outcome == "needs_render"
    assert [g.code for g in res62.gaps] == ["script_shell_only"]

    res63 = extract_html(html_noscript_gtm_pixel())
    assert isinstance(res63, HtmlDocument)
    assert res63.outcome == "usable"
    assert "Revenue increased 12% year-on-year" in res63.plain_reading_order
    assert "googletagmanager.com" not in res63.plain_reading_order

    # TF-64: Open vs closed shadow DOM & inert script templates + data-se-open-shadow-root
    res64 = extract_html(html_shadow_dom_open_vs_closed())
    assert isinstance(res64, HtmlDocument)
    assert res64.outcome == "partial"
    assert "Aura 13:1 consolidation confirmed" in res64.plain_reading_order
    assert "Closed shadow secret text" not in res64.plain_reading_order
    assert "Hammerson hidden exchange notice" not in res64.plain_reading_order
    assert "Inert template body" not in res64.plain_reading_order
    assert any(g.code == "excluded_inert_or_closed_template" for g in res64.gaps)

    attr_open = extract_html(
        b'<div id="host"><template data-se-open-shadow-root="1"><p>Attr shadow prose</p></template></div>'
    )
    assert isinstance(attr_open, HtmlDocument)
    assert attr_open.outcome == "usable"
    assert "Attr shadow prose" in attr_open.plain_reading_order

    # TF-66: Cloudflare challenge
    res66 = extract_html(html_cloudflare_challenge())
    assert isinstance(res66, HtmlDocument)
    assert res66.outcome == "needs_render"
    assert [g.code for g in res66.gaps] == ["script_shell_only"]


def test_html_landmarks_jsonld_passive_scripts_and_primary_article() -> None:
    # TF-65: landmarks + JSON-LD + browser_rendered_dom notice
    res65 = extract_html(
        html_article_landmarks_jsonld(),
        options=HtmlOptions(dom_origin="browser_rendered_dom"),
    )
    assert isinstance(res65, HtmlDocument)
    assert res65.outcome == "usable"
    assert "Operating cash flow remained positive" in res65.plain_reading_order
    assert "Pricing" in res65.plain_reading_order
    assert "Pricing" not in res65.primary_article
    assert "Cookies" not in res65.primary_article
    assert res65.metadata.declared.author == "J. Analyst"
    assert res65.metadata.declared.published_date == "2026-10-15"
    assert res65.metadata.dom_origin == "browser_rendered_dom"
    assert "browser_rendered_dom" in res65.metadata.computed_notices

    # High-link-density nav chrome stripped from primary_article when body fallback is used
    nav_heavy = (
        b"<html><body>"
        b'<div><a href="/1">HomePage</a> <a href="/2">Markets</a> '
        b'<a href="/3">Filings</a> <a href="/4">Alerts</a></div>'
        b"<p>Substantive standalone release prose with financial guidance.</p>"
        b"</body></html>"
    )
    res_nav = extract_html(nav_heavy)
    assert isinstance(res_nav, HtmlDocument)
    assert "HomePage" in res_nav.plain_reading_order
    assert "HomePage" not in res_nav.primary_article
    assert "Substantive standalone release prose" in res_nav.primary_article

    # OPD-4: opt-in passive scripts & byte limit truncation
    scripts_html = (
        b"<html><head>"
        b'<script id="__NEXT_DATA__" type="application/json">{"page":"/rns","ok":true}</script>'
        b'<script id="__NUXT_DATA__" type="application/json">[1,2,3]</script>'
        b'<script type="application/json">{"extra":"val"}</script>'
        b"</head><body><p>Body text</p></body></html>"
    )
    default_only = extract_html(scripts_html)
    assert isinstance(default_only, HtmlDocument)
    assert default_only.passive_scripts == ()

    opted_in = extract_html(
        scripts_html,
        options=HtmlOptions(
            passive_script_kinds=frozenset(
                {"next_data", "nuxt_data", "application_json"}
            )
        ),
    )
    assert isinstance(opted_in, HtmlDocument)
    assert {s.kind for s in opted_in.passive_scripts} == {
        "next_data",
        "nuxt_data",
        "application_json",
    }

    capped = extract_html(
        scripts_html,
        options=HtmlOptions(
            passive_script_kinds=frozenset({"next_data"}),
            max_passive_script_bytes=8,
        ),
    )
    assert isinstance(capped, HtmlDocument)
    assert capped.outcome == "partial"
    assert any(g.code == "passive_script_truncated" for g in capped.gaps)
    assert capped.passive_scripts[0].parsed_json is None


def test_html_cfemail_adr003_and_pdf2htmlex_and_srcdoc() -> None:
    # TF-67: tracking iframes stripped + srcdoc artifact + Hop-2 verification
    src67 = html_tracking_iframes_and_srcdoc()
    res67 = extract_html(src67)
    assert isinstance(res67, HtmlDocument)
    assert res67.outcome == "partial"
    assert "Primary release header text." in res67.plain_reading_order
    assert "tracker.invalid" not in res67.plain_reading_order
    assert len(res67.iframe_artifacts) == 1
    art = res67.iframe_artifacts[0]
    assert art.locator == "iframe_srcdoc"
    assert [g.code for g in res67.gaps] == ["embedded_document_not_expanded"]

    pulled = extract_iframe_srcdoc(
        src67, locator=art.locator, expected_sha256=art.sha256
    )
    assert isinstance(pulled, bytes)
    assert pulled == b"<p>Embedded Notice Table: Offer Price 105 pence</p>"
    assert hashlib.sha256(pulled).hexdigest() == art.sha256

    bad_hash = extract_iframe_srcdoc(
        src67, locator=art.locator, expected_sha256="0" * 64
    )
    assert isinstance(bad_hash, HtmlFailure)
    assert bad_hash.error_code == "sha256_mismatch"

    missing = extract_iframe_srcdoc(src67, locator="iframe_srcdoc[9]")
    assert isinstance(missing, HtmlFailure)
    assert missing.error_code == "artifact_not_found"

    # TF-68: substantive body data-cfemail fails safe + stripped base64 + pdf2htmlEX pages & kerning
    res68 = extract_html(html_cfemail_and_pdf2htmlex())
    assert isinstance(res68, HtmlDocument)
    assert res68.outcome == "partial"
    assert "Revenue 2025" in res68.plain_reading_order
    assert "iVBORw0KGgo" not in res68.plain_reading_order
    assert "[email" not in res68.plain_reading_order
    gap_codes_68 = {g.code for g in res68.gaps}
    assert {"obfuscated_contact", "stripped_data_uri_assets"} <= gap_codes_68
    assert len(res68.pages) == 1
    assert res68.pages[0].dom_id == "pf1"
    assert "Revenue 2025" in res68.pages[0].plain_text

    # ADR-003: boilerplate chrome footer + trailing body>div RNS decode cleanly -> usable
    rns_hex = "70021e03301c0315175e131f1d"  # rns@lseg.com XOR 0x70
    rns_html = (
        f"<!doctype html><html><body><p>Interim results announced.</p>"
        f"<div>This information is provided by RNS, the news service of the London Stock Exchange. "
        f'<a href="/cdn-cgi/l/email-protection#1"><span data-cfemail="{rns_hex}">'
        f"[email&#160;protected]</span></a></div></body></html>"
    ).encode()
    res_rns = extract_html(rns_html)
    assert isinstance(res_rns, HtmlDocument)
    assert res_rns.outcome == "usable"
    assert "rns@lseg.com" in res_rns.plain_reading_order
    assert "cfemail_decoded" in res_rns.metadata.computed_notices
    assert res_rns.gaps == ()

    # Hidden data-cfemail element must not raise obfuscated_contact or cfemail_decoded
    hidden_cf = (
        f"<html><body><p>Visible announcement.</p>"
        f'<div style="display: none"><span class="__cf_email__" data-cfemail="{rns_hex}">'
        f"[email&#160;protected]</span></div></body></html>"
    ).encode()
    res_hidden_cf = extract_html(hidden_cf)
    assert isinstance(res_hidden_cf, HtmlDocument)
    assert res_hidden_cf.outcome == "usable"
    assert res_hidden_cf.gaps == ()
    assert "cfemail_decoded" not in res_hidden_cf.metadata.computed_notices

    # Non-trailing RNS text before substantive article fails safe to partial + obfuscated_contact
    non_trailing_rns = (
        f"<html><body><div>This information is provided by RNS, the news service of the London Stock Exchange. "
        f'<a href="/cdn-cgi/l/email-protection#1"><span data-cfemail="{rns_hex}"></span></a></div>'
        f"<article><p>{'Detailed operational trading statement. ' * 10}</p></article></body></html>"
    ).encode()
    res_nontrail = extract_html(non_trailing_rns)
    assert isinstance(res_nontrail, HtmlDocument)
    assert res_nontrail.outcome == "partial"
    assert [g.code for g in res_nontrail.gaps] == ["obfuscated_contact"]

    # Malformed data-cfemail inside footer fails safe to partial + obfuscated_contact
    bad_footer_cf = (
        b"<html><body><p>Announcement body.</p>"
        b'<footer>Contact <span class="__cf_email__" data-cfemail="zz">bad</span></footer>'
        b"</body></html>"
    )
    res_bad_cf = extract_html(bad_footer_cf)
    assert isinstance(res_bad_cf, HtmlDocument)
    assert res_bad_cf.outcome == "partial"
    assert [g.code for g in res_bad_cf.gaps] == ["obfuscated_contact"]


def test_html_tables_ixbrl_facts_spans_and_failures(tmp_path: Path) -> None:
    # TF-69: unclosed <head>, nested tables, TSV vs canonical pipe, Markdown
    res69 = extract_html(
        html_financial_tables_and_unclosed_head(),
        options=HtmlOptions(include_markdown=True),
    )
    assert isinstance(res69, HtmlDocument)
    assert res69.outcome == "usable"
    for expected in ("Ordinary Shares", "1,250,000", "Tranche", "450p"):
        assert expected in res69.plain_reading_order
    assert "Ordinary Shares\t1,250,000\t0" in res69.plain_reading_order
    assert "Ordinary Shares | 1,250,000 | 0" in res69.canonical_structured
    assert res69.markdown is not None
    assert "| Ordinary Shares | 1,250,000 | 0 |" in res69.markdown
    assert len(res69.tables) >= 2

    # TF-58: iXBRL scale=6 sign=- fixed-zero continuations & hidden/exclude isolation
    res58 = extract_html(ixbrl_signed_scaled_continuations(), declared_hint=".xhtml")
    assert isinstance(res58, HtmlDocument)
    assert res58.outcome == "usable"
    assert "Narrative Part 1 Narrative Part 2 Complete." in res58.plain_reading_order
    assert "HiddenFact999" not in res58.plain_reading_order
    assert "Page 4 Running Header" not in res58.plain_reading_order
    facts58 = {f.concept: f for f in res58.structured_facts}
    assert (
        facts58["ifrs:ProfitLossFromOperatingActivities"].numeric_value == "-1369000000"
    )
    assert facts58["ifrs:ProfitLossFromOperatingActivities"].scale == 6
    assert facts58["ifrs:ProfitLossFromOperatingActivities"].sign == "-"
    assert facts58["ifrs:ImpairmentLoss"].is_fixed_zero is True
    assert facts58["ifrs:ImpairmentLoss"].numeric_value == "0"
    assert facts58["ifrs:HiddenInternalMetric"].is_hidden is True
    assert facts58["ifrs:DisclosureNote"].continuation_ids == ("c2",)

    # TF-79: ISSB S2 iXBRL facts & continuations
    res79 = extract_html(ixbrl_issb_sustainability())
    assert isinstance(res79, HtmlDocument)
    assert res79.outcome == "usable"
    assert (
        "IEA NZE 2050 (1.5C) and NGFS Delayed Transition." in res79.plain_reading_order
    )
    assert "HiddenSustainabilityTaxonomyToken" not in res79.plain_reading_order
    facts79 = {f.concept: f for f in res79.structured_facts}
    assert facts79["ifrs-s2:GrossScope1GreenhouseGasEmissions"].numeric_value == "14250"
    assert (
        facts79["ifrs-s2:GrossScope3Category15FinancedEmissions"].numeric_value
        == "612000"
    )
    assert facts79["ifrs-s2:CarbonCreditsRetired"].numeric_value == "0"
    assert (
        facts79[
            "ifrs-s2:PercentageOfExecutiveRemunerationLinkedToClimate"
        ].numeric_value
        == "0.15"
    )

    # Wrong-format rejections including standalone XML + DOCTYPE
    for wrong in (
        pdf_minimal_digital(),
        zip_general_multi(),
        gz_single_html(),
        rar5_magic(),
        tar_archive(),
        legacy_doc_ole2(),
        xml_valid_standalone(),
        xml_doctype_reject(),
    ):
        err = extract_html(wrong)
        assert isinstance(err, HtmlFailure)
        assert err.error_code == "typed_target_mismatch"

    # Empty static modes + spans + filesystem determinism
    empty_html = b"<!doctype html><html><body></body></html>"
    empty_allow = extract_html(empty_html, options=HtmlOptions(allow_empty_static=True))
    assert isinstance(empty_allow, HtmlDocument)
    assert empty_allow.outcome == "usable"
    empty_fail = extract_html(
        empty_html, options=HtmlOptions(escalation_policy="fail_on_unusable")
    )
    assert isinstance(empty_fail, HtmlFailure)
    assert empty_fail.error_code == "empty_static"

    sample_file = tmp_path / "sample.html"
    sample_file.write_bytes(
        b"<!doctype html><html><body><p>Alpha \xc2\xa3 beta</p></body></html>"
    )
    r_bytes = extract_html(sample_file, options=HtmlOptions(span_basis="utf8_bytes"))
    r_chars = extract_html(
        sample_file, options=HtmlOptions(span_basis="unicode_codepoints")
    )
    assert isinstance(r_bytes, HtmlDocument) and isinstance(r_chars, HtmlDocument)
    assert len(r_bytes.text_spans) >= 1
    sb = r_bytes.text_spans[0]
    sc = r_chars.text_spans[0]
    assert (
        r_bytes.plain_reading_order.encode("utf-8")[sb.start : sb.end].decode("utf-8")
        == "Alpha £ beta"
    )
    assert r_chars.plain_reading_order[sc.start : sc.end] == "Alpha £ beta"
    assert extract_html(sample_file) == extract_html(sample_file)


def test_html_review_regressions() -> None:
    # 1. Deeply nested JSON-LD catches RecursionError instead of crashing
    nested_json = (
        b'<html><head><script type="application/ld+json">'
        + b"[" * 5000
        + b"1"
        + b"]" * 5000
        + b"</script></head><body><p>Nested JSON body</p></body></html>"
    )
    res_rec = extract_html(nested_json)
    assert isinstance(res_rec, HtmlDocument)
    assert "Nested JSON body" in res_rec.plain_reading_order
    assert any(g.code == "passive_script_truncated" for g in res_rec.gaps)
    assert res_rec.passive_scripts[0].parsed_json is None

    # 2. Hidden <tr> and <tbody style="display:none"> stay excluded across tables & markdown
    hidden_tbl = (
        b"<html><body><table>"
        b"<tr><td>Visible</td><td>100</td></tr>"
        b"<tr hidden><td>HiddenTr</td><td>999</td></tr>"
        b'<tbody style="display:none"><tr><td>HiddenTbody</td><td>888</td></tr></tbody>'
        b"</table></body></html>"
    )
    res_htbl = extract_html(hidden_tbl, options=HtmlOptions(include_markdown=True))
    assert isinstance(res_htbl, HtmlDocument)
    assert res_htbl.tables == ((("Visible", "100"),),)
    assert res_htbl.markdown is not None
    assert "HiddenTr" not in res_htbl.markdown
    assert "HiddenTbody" not in res_htbl.markdown

    # 3. High-link-density rows inside <table> and descendants inside <h1>..<h6> survive in primary_article
    linked_tbl = (
        b"<html><body><article>"
        b'<h1><a href="/1">A</a> <a href="/2">B</a> <a href="/3">C</a> Title</h1>'
        b"<table><tr><td>"
        b'<a href="/q1">Q1</a> <a href="/q2">Q2</a> <a href="/q3">Q3</a>'
        b"</td><td>100</td></tr></table>"
        b"<p>Substantive earnings disclosure paragraph.</p>"
        b"</article></body></html>"
    )
    res_ltbl = extract_html(linked_tbl)
    assert isinstance(res_ltbl, HtmlDocument)
    assert "Q1 Q2 Q3\t100" in res_ltbl.primary_article
    assert "Title" in res_ltbl.primary_article

    # 4. Markdown includes <div>/<section>/pdf2htmlEX prose without duplicating <li><p>...</p></li>
    md_html = (
        b"<html><body><h1>Heading</h1>"
        b'<div id="pf1"><span>Rev</span><span class="_ _0"></span><span>enue 2025</span></div>'
        b"<section>Section prose line.</section>"
        b"<ul><li><p>Bullet one</p></li></ul></body></html>"
    )
    res_md = extract_html(md_html, options=HtmlOptions(include_markdown=True))
    assert isinstance(res_md, HtmlDocument)
    assert res_md.markdown is not None
    assert "# Heading" in res_md.markdown
    assert "Revenue 2025" in res_md.markdown
    assert "Section prose line." in res_md.markdown
    assert res_md.markdown.count("Bullet one") == 1
    assert "- Bullet one" in res_md.markdown

    # 5. Chrome-only page yields empty primary_article without echoing <nav>/<footer>
    chrome_only = b"<html><body><nav><a href='/'>Nav</a></nav><footer>Copyright</footer></body></html>"
    res_chrome = extract_html(chrome_only)
    assert isinstance(res_chrome, HtmlDocument)
    assert "Nav" in res_chrome.plain_reading_order
    assert res_chrome.primary_article == ""


def test_html_primary_article_markdown_links_tables_and_metadata() -> None:
    article_html = (
        b"<!doctype html><html lang='en'><head>"
        b"<title>AI Evals - Example Substack</title>"
        b"<meta property='og:title' content='AI Evals'>"
        b"<meta name='author' content='Jane Doe'>"
        b"</head><body>"
        b"<header><nav><a href='https://example.com/'>Home</a> <a href='/archive'>Archive</a></nav></header>"
        b"<main><article>"
        b"<h1>AI Evals</h1>"
        b"<time style='display:none' datetime='1999-01-01'>Hidden</time>"
        b"<time datetime='2026-08-01T10:00:00Z'>Aug 1, 2026</time>"
        b"<p>Line one<br>Line two with <a href='https://example.com/spec'>full [spec]</a> "
        b"and <a href='javascript:alert(1)'>unsafe</a> and <a href='/rel'>rel</a>.</p>"
        b"<blockquote><p>Quoted one.</p><p>Quoted two.</p></blockquote>"
        b"<ul><li>First bullet</li><li>Second bullet</li></ul>"
        b"<table><tr><th>Metric</th><th>Value</th></tr>"
        b"<tr><td>A | B</td><td>42</td></tr></table>"
        b"</article><aside><h3>Popular Posts</h3><ul><li><a href='https://example.com/x'>Sidebar</a></li></ul></aside></main>"
        b"<footer>Copyright 2026</footer></body></html>"
    )
    res = extract_html(article_html, options=HtmlOptions(include_markdown=True))
    assert isinstance(res, HtmlDocument)
    assert res.outcome == "usable"
    assert res.metadata.declared.title == "AI Evals - Example Substack"
    assert ("og:title", "AI Evals") in res.metadata.declared.extra
    assert res.metadata.declared.published_date == "2026-08-01T10:00:00Z"

    art_md = res.primary_article_markdown
    assert art_md is not None
    assert "# AI Evals" in art_md
    assert (
        "Line one Line two with [full \\[spec\\]](https://example.com/spec) and unsafe and rel."
        in art_md
    )
    assert "> Quoted one. Quoted two." in art_md
    assert "- First bullet" in art_md
    assert "| Metric | Value |\n| --- | --- |\n| A \\| B | 42 |" in art_md
    assert "| Metric | Value |\n\n| --- | --- |" not in art_md
    assert "Home" not in art_md
    assert "Popular Posts" not in art_md
    assert "Copyright 2026" not in art_md
    assert "javascript:" not in art_md

    # Full-page markdown retains valid GFM table and framing-free plain_reading_order stays link-free
    assert res.markdown is not None
    assert "Copyright 2026" in res.markdown
    assert "| Metric | Value |\n| --- | --- |\n| A \\| B | 42 |" in res.markdown
    assert "https://example.com/spec" not in res.plain_reading_order

    # Default include_markdown=False keeps primary_article_markdown as None
    res_no_md = extract_html(article_html)
    assert isinstance(res_no_md, HtmlDocument)
    assert res_no_md.markdown is None
    assert res_no_md.primary_article_markdown is None

    # Regression checks: cfemail, inert <template>, iXBRL continuedAt, inline whitespace, ragged GFM tables, HTTPS/unsafe href
    res_cf = extract_html(
        html_cfemail_and_pdf2htmlex(), options=HtmlOptions(include_markdown=True)
    )
    assert isinstance(res_cf, HtmlDocument)
    assert "[email" not in (res_cf.markdown or "")
    assert "[email" not in (res_cf.primary_article_markdown or "")

    res_ix = extract_html(
        ixbrl_signed_scaled_continuations(),
        options=HtmlOptions(include_markdown=True),
        declared_hint=".xhtml",
    )
    assert isinstance(res_ix, HtmlDocument)
    assert "Narrative Part 1 Narrative Part 2 Complete." in (res_ix.markdown or "")

    edge_html = (
        b"<html><body><article>"
        b"<div style='display:none'><time datetime='1999-01-01'>Old1</time></div>"
        b"<div hidden><time datetime='1999-01-02'>Old2</time></div>"
        b"<template><time datetime='1999-01-03'>Old3</time></template>"
        b"<time datetime='2026-99-99'>Bad1</time>"
        b"<time datetime='2026-ab-cd'>Bad2</time>"
        b"<time datetime='2020-01-01'>Earlier</time>"
        b"<p>Visible <template>Inert secret</template> "
        b"<a href='HTTPS://example.com/spec'><b>Full</b> <i>Spec</i></a> "
        b"<a href='https://example.com/a>b'>Angle</a></p>"
        b"<div><span>See </span><a href='https://example.com/x'>link</a><p>Para</p></div>"
        b"<div>Line one<br>Line two<p>Next</p></div>"
        b"<blockquote><section>One</section><section>Two</section></blockquote>"
        b"<table><tr><th colspan='2'>Header</th></tr><tr><td>A</td><td>42</td></tr></table>"
        b"</article>"
        b'<script type=\'application/ld+json\'>{"datePublished": "2026-08-01"}</script>'
        b"</body></html>"
    )
    res_edge = extract_html(edge_html, options=HtmlOptions(include_markdown=True))
    assert isinstance(res_edge, HtmlDocument)
    assert res_edge.metadata.declared.published_date == "2026-08-01"
    emd = res_edge.primary_article_markdown or ""
    assert "Inert secret" not in emd
    assert "[Full Spec](HTTPS://example.com/spec)" in emd
    assert "Angle" in emd and "https://example.com/a>b" not in emd
    assert "See [link](https://example.com/x)\n\nPara" in emd
    assert "Line one Line two\n\nNext" in emd
    assert "> One Two" in emd
    assert "| Header |  |\n| --- | --- |\n| A | 42 |" in emd


def test_html_fenced_code_blocks_custom_elements_and_li_pre() -> None:
    html = (
        b"<html><body><main><turbo-frame id='repo'><react-app>"
        b"<article><h1>Install</h1>"
        b"<pre data-language='python'><code>"
        b"<button>Copy</button>"
        b"def greet(name: str) -&gt; str:<!--$-->\n    return f'hi {name}'\n"
        b"<span style='display:none'>SECRET</span>"
        b"<template shadowrootmode='open'># open\n<span># end</span></template>"
        b"</code></pre>"
        b"<pre lang='en'><code class='language-md'>Outer ```fence``` inside</code></pre>"
        b"<pre>   \n   </pre>"
        b"<div>Updated <relative-time datetime='2026-01-01'>yesterday</relative-time> by Alice</div>"
        b"<ul><li><p>Run setup:</p><pre lang='bash'><code>uv sync<br>uv run pytest</code></pre></li>"
        b"<li><table><tr><th>K</th></tr><tr><td>V</td></tr></table><pre><code>ok</code></pre></li></ul>"
        b"<details><summary>More</summary><p>Detail prose.</p></details>"
        b"</article></react-app></turbo-frame></main></body></html>"
    )
    res = extract_html(html, options=HtmlOptions(include_markdown=True))
    assert isinstance(res, HtmlDocument)
    md = res.primary_article_markdown or ""
    assert "# Install" in md
    assert (
        "```python\ndef greet(name: str) -> str:\n    return f'hi {name}'\n# open\n# end\n```"
        in md
    )
    assert "Copy" not in md
    assert "SECRET" not in md
    assert "````md\nOuter ```fence``` inside\n````" in md
    assert "Updated yesterday by Alice" in md
    assert "- Run setup:" in md
    assert "```bash\nuv sync\nuv run pytest\n```" in md
    assert "\n| K |\n| --- |\n| V |\n" in md
    assert "- | K |" not in md
    assert "Detail prose." in md


def test_html_sparse_ssr_nul_bytes_and_utf16_rejection() -> None:
    ssr_html = (
        b'<!doctype html><html><head><meta charset="utf-8"/></head><body>'
        b"<article><h1>SSR Package</h1><p>Substantive package documentation prose.</p></article>"
        b'<script>window.__R={i:"__root__\x00{}",s:"ok"};</script>'
        b"</body></html>"
    )
    for opts in (
        HtmlOptions(advisory_charset="utf-8", include_markdown=True),
        HtmlOptions(include_markdown=True),
    ):
        res = extract_html(ssr_html, options=opts)
        assert isinstance(res, HtmlDocument)
        assert res.resolved_encoding == "utf-8"
        assert "nul_bytes_stripped" in res.metadata.computed_notices
        assert "\x00" not in res.plain_reading_order
        assert "Substantive package documentation prose." in (
            res.primary_article_markdown or ""
        )

    # UTF-8 BOM + matching advisory charset does not emit false encoding_override; sparse NUL still works
    bom_matching = extract_html(
        b"\xef\xbb\xbf" + ssr_html,
        options=HtmlOptions(advisory_charset="utf-8"),
    )
    assert isinstance(bom_matching, HtmlDocument)
    assert "encoding_override" not in bom_matching.metadata.computed_notices
    assert "nul_bytes_stripped" in bom_matching.metadata.computed_notices

    # Un-BOMed UTF-16LE (ASCII or low-NUL CJK) and non-magic binary with NULs remain rejected
    for bad_payload, opts in (
        (html_utf16_spoof(), HtmlOptions(advisory_charset="latin-1")),
        (
            ("<p>" + ("漢字日本語テスト" * 20) + "</p>").encode("utf-16-le"),
            HtmlOptions(),
        ),
        (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + b"A" * 200, HtmlOptions()),
    ):
        fail = extract_html(bad_payload, options=opts)
        assert isinstance(fail, HtmlFailure)
        assert fail.error_code == "invalid_encoding"


def test_html_multi_article_peers_and_nested_span_chrome_safety() -> None:
    # Changelog with sibling substantive <article> entries + large hydration script stays scoped to feed
    changelog = (
        b"<html><body><nav><a href='/1'>Docs</a> <a href='/2'>Pricing</a></nav>"
        b"<div class='promo'>Outer sidebar promo text.</div>"
        b"<div class='feed'>"
        b"<article><h2>Dec 18</h2><p>"
        + (b"Release notes alpha. " * 10)
        + b"</p></article>"
        b"<article><h2>Dec 16</h2><p>"
        + (b"Release notes beta. " * 10)
        + b"</p></article>"
        b"</div><script id='__NEXT_DATA__' type='application/json'>"
        + (b'{"k":"' + b"x" * 10000 + b'"}')
        + b"</script><footer>Footer chrome</footer></body></html>"
    )
    res_log = extract_html(changelog, options=HtmlOptions(include_markdown=True))
    assert isinstance(res_log, HtmlDocument)
    log_md = res_log.primary_article_markdown or ""
    assert "Release notes alpha." in log_md
    assert "Release notes beta." in log_md
    assert "Outer sidebar promo text." not in log_md
    assert "Footer chrome" not in log_md
    assert "Pricing" not in log_md

    # Dominant single <article> + empty sibling <article> does not widen to <body>
    dom_plus_empty = (
        b"<html><body><div class='sidebar'>Sidebar blurb.</div>"
        b"<article><p>" + (b"Primary deep narrative prose. " * 60) + b"</p></article>"
        b"<article></article></body></html>"
    )
    res_dom = extract_html(dom_plus_empty, options=HtmlOptions(include_markdown=True))
    assert isinstance(res_dom, HtmlDocument)
    assert "Primary deep narrative prose." in (res_dom.primary_article_markdown or "")
    assert "Sidebar blurb." not in (res_dom.primary_article_markdown or "")

    # Nested <table> with iXBRL continuedAt preserves continuation in inner table too
    nested_tbl_ix = (
        b'<html xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"><body>'
        b"<table><tr><td><table><tr><td>"
        b'<ix:nonNumeric continuedAt="c1">Part 1</ix:nonNumeric>'
        b"</td></tr></table></td></tr></table>"
        b'<ix:continuation id="c1">Part 2</ix:continuation>'
        b"</body></html>"
    )
    res_nt = extract_html(nested_tbl_ix, declared_hint=".xhtml")
    assert isinstance(res_nt, HtmlDocument)
    assert res_nt.tables == ((("Part 1 Part 2",),), (("Part 1 Part 2",),))

    # Landing page with small <article> feature cards falls back to body so sibling sections survive
    cards = (
        b"<html><body><nav><a href='/a'>A</a> <a href='/b'>B</a></nav>"
        b"<section><h1>Overview</h1><p>"
        + (b"Detailed platform narrative prose. " * 40)
        + b"</p></section>"
        b"<section class='cards'>"
        b"<article><p>Short feature card one.</p></article>"
        b"<article><p>Short feature card two.</p></article>"
        b"</section><footer>Legal footer</footer></body></html>"
    )
    res_cards = extract_html(cards, options=HtmlOptions(include_markdown=True))
    assert isinstance(res_cards, HtmlDocument)
    cards_md = res_cards.primary_article_markdown or ""
    assert "Detailed platform narrative prose." in cards_md
    assert "Short feature card one." in cards_md
    assert "Short feature card two." in cards_md
    assert "Legal footer" not in cards_md

    # Deeply nested inline spans inside prose + high-link-density div inside <table> survive
    nested = (
        b"<html><body><main><div>"
        + (b"<span>" * 80)
        + b"Deep math prose token "
        + (b"</span>" * 80)
        + b"<table><tr><td><div><a href='/1'>One</a> <a href='/2'>Two</a> <a href='/3'>Three</a></div></td></tr></table>"
        + b"<div><a href='/x'>X</a> <a href='/y'>Y</a> <a href='/z'>Z</a></div>"
        + b"<p>"
        + (b"Long body paragraph content. " * 25)
        + b"</p>"
        + b"</div></main></body></html>"
    )
    res_nested = extract_html(nested, options=HtmlOptions(include_markdown=True))
    assert isinstance(res_nested, HtmlDocument)
    assert "Deep math prose token" in res_nested.primary_article
    assert "One Two Three" in res_nested.primary_article
    assert "X Y Z" not in res_nested.primary_article
    assert "Long body paragraph content." in res_nested.primary_article


def test_html_css_at_rule_eof_3d_transforms_and_inherited_tail_regressions() -> None:
    # 1. Statement @-rules (@charset/@import) and unclosed EOF style blocks still apply hide rules
    payload = (
        b"<!doctype html><html><head>"
        b'<style>@charset "UTF-8"; @import url("x.css"); .secret { display: none; }</style>'
        b"<style>.unclosed { display: none</style>"
        b"</head><body>"
        b"<p>VISIBLE_BASE</p>"
        b'<div class="secret">LEAKED_AFTER_AT_CHARSET</div>'
        b'<div class="unclosed">LEAKED_UNCLOSED</div>'
        b'<div style="transform:scale3d(0,1,1)">HIDDEN_SCALE3D</div>'
        b'<div style="opacity:0;transform:translate3d(0,14px,0)">FRAMER_3D_CONTENT</div>'
        b'<div style="visibility:hidden">'
        b'<a href="https://example.com" style="visibility:visible">VIS_LINK</a>HIDDEN_AFTER_LINK'
        b"<template>inert</template>HIDDEN_AFTER_TEMPLATE"
        b'<template shadowrootmode="open">HIDDEN_OPEN_SHADOW</template>'
        b'<span data-cfemail="006140622e636f6d" style="visibility:visible">x</span>HIDDEN_CF_TAIL'
        b"</div>"
        b'<table style="visibility:hidden"><tr style="visibility:visible"><td>VIS_CELL</td></tr>HIDDEN_AFTER_TR</table>'
        b"</body></html>"
    )
    res = extract_html(payload, options=HtmlOptions(include_markdown=True))
    assert isinstance(res, HtmlDocument)
    for view in (res.plain_reading_order, res.markdown or ""):
        assert "VISIBLE_BASE" in view
        assert "FRAMER_3D_CONTENT" in view
        assert "VIS_LINK" in view
        assert "VIS_CELL" in view
        for leaked in (
            "LEAKED_AFTER_AT_CHARSET",
            "LEAKED_UNCLOSED",
            "HIDDEN_SCALE3D",
            "HIDDEN_AFTER_LINK",
            "HIDDEN_AFTER_TEMPLATE",
            "HIDDEN_OPEN_SHADOW",
            "HIDDEN_CF_TAIL",
            "HIDDEN_AFTER_TR",
        ):
            assert leaked not in view, f"Unexpected leak {leaked!r} in {view!r}"


def test_html_wave_a_colspan_ixbrl_block_tables_and_nested_table() -> None:
    colspan_html = (
        b"<html><body><table>"
        b"<tr><th></th><th colspan='2'>Revenue</th><th colspan='2'>Profit</th></tr>"
        b"<tr><th>Line</th><th>2025</th><th>2024</th><th>2025</th><th>2024</th></tr>"
        b"<tr><td>Group</td><td>100</td><td>90</td><td>20</td><td>15</td></tr>"
        b"</table></body></html>"
    )
    res_cs = extract_html(colspan_html, options=HtmlOptions(include_markdown=True))
    assert isinstance(res_cs, HtmlDocument)
    assert res_cs.tables[0][0] == ("", "Revenue", "", "Profit", "")
    assert res_cs.tables[0][1] == ("Line", "2025", "2024", "2025", "2024")
    assert "|  | Revenue |  | Profit |  |" in (res_cs.markdown or "")

    huge_cs = b"<html><body><table><tr><td colspan='9999'>Wide</td><td>End</td></tr></table></body></html>"
    res_huge = extract_html(huge_cs)
    assert isinstance(res_huge, HtmlDocument)
    assert len(res_huge.tables[0][0]) == 65

    ix_cont_tbl = (
        b'<html xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"><body>'
        b'<ix:nonNumeric name="x:note" contextRef="c1" continuedAt="k1">Intro text</ix:nonNumeric>'
        b'<ix:continuation id="k1"><ix:continuation id="k2">UNIQUE_CONT_PHRASE</ix:continuation>'
        b"<table><tr><th>Segment</th><th>2024</th></tr>"
        b"<tr><td>Thermal</td><td>418.2</td></tr></table></ix:continuation>"
        b"</body></html>"
    )
    res_ix = extract_html(
        ix_cont_tbl, options=HtmlOptions(include_markdown=True), declared_hint=".xhtml"
    )
    assert isinstance(res_ix, HtmlDocument)
    md_ix = res_ix.markdown or ""
    assert md_ix.count("| --- |") == 1
    assert "| Thermal | 418.2 |" in md_ix
    assert res_ix.plain_reading_order.count("UNIQUE_CONT_PHRASE") == 1
    assert res_ix.primary_article.count("UNIQUE_CONT_PHRASE") == 1
    assert md_ix.count("UNIQUE_CONT_PHRASE") == 1

    nested_2x2 = (
        b"<html><body><table><tr><td>Price(s) and volume(s)</td>"
        b"<td><table><tr><th>Price(s)</th><th>Volume(s)</th></tr>"
        b"<tr><td>855.519p</td><td>3,072</td></tr></table></td></tr></table></body></html>"
    )
    res_n = extract_html(nested_2x2, options=HtmlOptions(include_markdown=True))
    assert isinstance(res_n, HtmlDocument)
    assert res_n.tables[0][0][1] == "Price(s) | Volume(s); 855.519p | 3,072"
    assert (
        "| Price(s) and volume(s) | Price(s) \\| Volume(s); 855.519p \\| 3,072 |"
        in (res_n.markdown or "")
    )


def test_html_wave_b_katex_article_precision_and_aria_hidden_chrome() -> None:
    katex_html = (
        b"<html><body><article><h1>Bounds</h1>"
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
        + b"Detailed table of contents entry description. "
        * 10
        + b"<ul><li><a href='#8.1'>8.1</a></li><li><a href='#8.2'>8.2</a></li><li><a href='#8.3'>8.3</a></li></ul></li></ul>"
        b"<aside class='quote no-group'><p>Quoted peer point.</p></aside>"
        b"<aside class='sidebar'>Sidebar noise</aside>"
        b"</article></body></html>"
    )
    res_k = extract_html(katex_html, options=HtmlOptions(include_markdown=True))
    assert isinstance(res_k, HtmlDocument)
    pa = res_k.primary_article
    assert "If D=CR" in pa
    assert "(C\u2212W)/K" in pa
    assert "GB^2/s" in pa
    assert "D=CRD=CR" not in pa
    assert "Copy page" not in pa
    assert "Copy as Markdown" not in pa
    assert "RAW_DUP_TEXT" not in pa
    assert "Cookie modal disclaimer" not in pa
    assert "Alice" in pa and "Carol" in pa
    assert "Instructors" in pa and "D1" in pa and "D3" in pa
    assert "8.1" in pa and "8.3" in pa
    assert "Quoted peer point." in pa
    assert "Sidebar noise" not in pa

    repo_html = (
        b"<html><body><main id='js-repo-pjax-container'>"
        b"<div>Go to file Latest commit Releases Packages</div>"
        b"<article class='markdown-body'><h1>Project</h1><p>"
        + (b"Substantive readme prose line. " * 20)
        + b"</p></article></main></body></html>"
    )
    res_repo = extract_html(repo_html)
    assert isinstance(res_repo, HtmlDocument)
    assert "Substantive readme prose line." in res_repo.primary_article
    assert "Go to file" not in res_repo.primary_article
    assert "Releases" not in res_repo.primary_article

    main_hdr_html = (
        b"<html><body><main><div><header><h1>Market Report</h1>"
        b"<time>Mar 26, 2021</time></header>"
        b"<p>Shares rose 14.40% following strong trading.</p></div></main></body></html>"
    )
    res_mh = extract_html(main_hdr_html)
    assert isinstance(res_mh, HtmlDocument)
    assert "Market Report" in res_mh.primary_article
    assert "Mar 26, 2021" in res_mh.primary_article
    assert "Shares rose 14.40%" in res_mh.primary_article

    multi_art_in_main = (
        b"<html><body><main>"
        b"<article><h2>v2.0 Release</h2><p>"
        + (b"Release two point zero summary notes. " * 12)
        + b"</p></article>"
        b"<article><h2>v1.9 Release</h2><p>"
        + (b"Release one point nine summary notes. " * 10)
        + b"</p></article>"
        b"</main></body></html>"
    )
    res_ma = extract_html(multi_art_in_main, options=HtmlOptions(include_markdown=True))
    assert isinstance(res_ma, HtmlDocument)
    assert "v2.0 Release" in res_ma.primary_article
    assert "v1.9 Release" in res_ma.primary_article
    assert "v1.9 Release" in (res_ma.primary_article_markdown or "")

    prefixed_xhtml = (
        b'<html xmlns:xhtml="http://www.w3.org/1999/xhtml"><body>'
        b"<div><xhtml:table><xhtml:tr><xhtml:td>Cell1</xhtml:td>"
        b"<xhtml:td>Cell2</xhtml:td></xhtml:tr></xhtml:table></div>"
        b"</body></html>"
    )
    res_px = extract_html(prefixed_xhtml, options=HtmlOptions(include_markdown=True))
    assert isinstance(res_px, HtmlDocument)
    assert "| Cell1 | Cell2 |" in (res_px.markdown or "")


def test_html_precutover_deep_nesting_and_oversized_base64_prestrip() -> None:
    conts = b"".join(
        f'<ix:continuation id="c{i}" continuedAt="c{i + 1}"><span></span></ix:continuation>'.encode()
        for i in range(400)
    )
    deep = (
        b'<!doctype html><html xmlns="http://www.w3.org/1999/xhtml" xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"><body>'
        + (b"<div>" * 240)
        + b'<ix:nonNumeric name="x:t" contextRef="r1" continuedAt="c0">START</ix:nonNumeric>'
        + b"<p>DEEP_SURVIVOR_TOKEN</p>"
        + (b"</div>" * 240)
        + conts
        + b'<ix:continuation id="c400"><p>CONT_CHAIN_END</p></ix:continuation>'
        + b"<pre>"
        + (b"<span>" * 220)
        + b"DEEP_PRE_LINE"
        + (b"</span>" * 220)
        + b"</pre></body></html>"
    )
    res_deep = extract_html(deep, options=HtmlOptions(include_markdown=True))
    assert isinstance(res_deep, HtmlDocument)
    assert "DEEP_SURVIVOR_TOKEN" in res_deep.plain_reading_order
    assert "CONT_CHAIN_END" in res_deep.plain_reading_order
    assert "DEEP_SURVIVOR_TOKEN" in (res_deep.markdown or "")
    assert "CONT_CHAIN_END" in (res_deep.markdown or "")
    assert "DEEP_PRE_LINE" in (res_deep.markdown or "")

    huge_b64 = (
        b'<!doctype html><html><head><style>@font-face{src:url("data:font/woff2;base64,'
        + (b"A" * 11_000_000)
        + b'")}</style></head><body><img src="data:image/png;base64,'
        + (b"B" * 2_000_000)
        + b'"/><p>POST_BASE64_BODY_FACT 123,456,789</p></body></html>'
    )
    res_b64 = extract_html(huge_b64, options=HtmlOptions(include_markdown=True))
    assert isinstance(res_b64, HtmlDocument)
    assert res_b64.outcome == "partial"
    b64_gaps = [g for g in res_b64.gaps if g.code == "stripped_data_uri_assets"]
    assert len(b64_gaps) == 1
    assert b64_gaps[0].count == 2
    assert "POST_BASE64_BODY_FACT 123,456,789" in res_b64.plain_reading_order
    assert "POST_BASE64_BODY_FACT 123,456,789" in (res_b64.markdown or "")

    pixel_b64 = (
        "data:image/png;base64,"
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    )
    prose_and_json = (
        f"<!doctype html><html><head>"
        f'<script id="__NEXT_DATA__" type="application/json">{{"blurDataURL":"{pixel_b64}"}}</script>'
        f'<script>const ICON = "{pixel_b64}";</script>'
        f'<!-- <img src="{pixel_b64}"> -->'
        f"</head><body><article><p>Use <code>{pixel_b64}</code> for a 1x1 pixel.</p></article></body></html>"
    ).encode()
    res_pj = extract_html(
        prose_and_json,
        options=HtmlOptions(
            include_markdown=True,
            passive_script_kinds=frozenset({"next_data"}),
        ),
    )
    assert isinstance(res_pj, HtmlDocument)
    assert res_pj.outcome == "usable"
    assert not any(g.code == "stripped_data_uri_assets" for g in res_pj.gaps)
    assert pixel_b64 in res_pj.plain_reading_order
    assert pixel_b64 in res_pj.primary_article
    assert pixel_b64 in (res_pj.markdown or "")
    next_scripts = [
        s for s in res_pj.passive_scripts if s.element_id == "__NEXT_DATA__"
    ]
    assert len(next_scripts) == 1
    assert next_scripts[0].parsed_json == {"blurDataURL": pixel_b64}

    # ReDoS guard: large whitespace after href= alongside a data URI stays linear
    import time

    redos_html = (
        b"<!doctype html><html><body><a href="
        + (b" " * 30_000)
        + b'"https://example.com">link</a>'
        + b'<img src="data:image/png;base64,'
        + (b"A" * 80)
        + b'"><p>LINEAR_OK</p></body></html>'
    )
    t0 = time.perf_counter()
    res_lin = extract_html(redos_html)
    assert time.perf_counter() - t0 < 1.0
    assert isinstance(res_lin, HtmlDocument)
    assert "LINEAR_OK" in res_lin.plain_reading_order

    # 76-char line-wrapped >10 MiB Base64 and multi-candidate srcset both strip cleanly
    wrapped_chunk = (b"A" * 76 + b"\n") * 150_000
    wrapped_html = (
        b'<!doctype html><html><head><style>@font-face{src:url("data:font/woff2;base64,\n'
        + wrapped_chunk
        + b'")}</style></head><body><img srcset="data:image/png;base64,'
        + (b"B" * 80)
        + b" 1x, data:image/png;base64,"
        + wrapped_chunk
        + b' 2x"/><video poster="data:image/png;base64,'
        + (b"C" * 80)
        + b'" style="background:url(data:image/png;base64,'
        + (b"D" * 80)
        + b"),url(data:image/png;base64,"
        + (b"E" * 80)
        + b')"></video><p>WRAPPED_AND_SRCSET_SURVIVOR</p></body></html>'
    )
    res_wrap = extract_html(wrapped_html)
    assert isinstance(res_wrap, HtmlDocument)
    assert "WRAPPED_AND_SRCSET_SURVIVOR" in res_wrap.plain_reading_order
    wrap_gaps = [g for g in res_wrap.gaps if g.code == "stripped_data_uri_assets"]
    assert len(wrap_gaps) == 1
    assert wrap_gaps[0].count == 6


def test_html_microscope_rowspan_sup_and_pua_cleanup() -> None:
    from tests.evaluation.fixtures.web import html_microscope_rowspan_sup_pua

    doc = extract_html(html_microscope_rowspan_sup_pua())
    assert isinstance(doc, HtmlDocument)
    assert doc.tables == (
        (
            ("Segment", "Unit", "FY Results", ""),
            ("", "", "2024 1", "2023 2"),
            ("Core", "Alpha", "100", "90"),
            ("", "Beta", "200", "180"),
        ),
    )
    assert "Metric 6.0 3 on the 2nd review." in doc.plain_reading_order
    assert "\u2022 Clean item" in doc.plain_reading_order
    assert "\ue003" not in doc.plain_reading_order
    assert "\x02" not in doc.plain_reading_order

    edge = extract_html(
        (
            "<!doctype html><html><body>"
            "<p>Note 2024<sup><!--cmt--><span><a>1</a></span>,</sup></p>"
            "<pre>\uf0b7 code\ue003\x02</pre>"
            "</body></html>"
        ).encode(),
        options=HtmlOptions(include_markdown=True),
    )
    assert isinstance(edge, HtmlDocument)
    assert "Note 2024 1," in edge.plain_reading_order
    assert edge.markdown is not None
    assert "\u2022 code" in edge.markdown
    assert "\ue003" not in edge.markdown
    assert "\x02" not in edge.markdown

    pct_sup = extract_html(
        b"<!doctype html><html><body><p>Up 7%<sup>2</sup> vs prior.</p></body></html>"
    )
    assert isinstance(pct_sup, HtmlDocument)
    assert "Up 7% 2 vs prior." in pct_sup.plain_reading_order
    assert "7%2" not in pct_sup.plain_reading_order
