# ADR-003 supporting evidence: HTML contact obfuscation and RW-04-06 DOM analysis

Non-governing empirical analysis supporting [ADR-003](../decisions/adr-003-html-contact-obfuscation-policy.md) and the `RW-04-06` catalog correction in `tests/evaluation/catalog_real_world.py`. Measurements executed against the `41`-case `TD-2-HTML` benchmark (`72` checks) using `lxml 6.2.1` offline adapters.

## Global decoding vs omission-only comparison (`TD-2-HTML`)

In Wave 2 benchmarks comparing strict gap-only handling (`lxml-tuned`) against unconditional pure-Python Cloudflare XOR decoding (`lxml-cfemail-decoded`), every `data-cfemail` span on the `5` mismatched FCA NSM RNS HTML pages (`RW-04-05`, `RW-04-08`, `RW-04-09`, `RW-04-13`, and `RW-04-14`) sat inside regulatory distribution disclaimer chrome and decoded cleanly to `rns@lseg.com`.

| Variant | Cases Passed | Outcomes Matched | Checks Passed | Det | `RW-04-10` Median | Root Cause of Remaining Non-Passes |
|---|---:|---:|---:|---:|---:|---|
| `lxml-tuned` (all `data-cfemail` emit `obfuscated_contact` and `partial`) | `35/41` | `36/41` | `71/72` | `41/41` | `235.61ms` | `RW-04-06` hidden-div check contradiction (`-1` check); `5` NSM RNS pages (`RW-04-05`, `08`, `09`, `13`, `14`) downgraded from `usable` to `partial` solely by footer disclaimer `rns@lseg.com` links. |
| `lxml-cfemail-decoded` (global XOR decode on all `data-cfemail`) | `39/41` | `40/41` | `70/72` | `41/41` | `242.63ms` | Fixes all `5` NSM RNS outcomes (`usable`); misses `TF-68` check `tf68-3` (`missing gaps: ['obfuscated_contact']` on substantive body `<p>Contact: ...</p>`); leaves only `RW-04-06` (`rw04-06-a`). |

### Observed `data-cfemail` DOM contexts

| Case ID | Expected Outcome | Decoded Email | Surrounding HTML Context | Intended Disposition under `ADR-003` |
|---|---|---|---|---|
| `TF-68` | `partial` (`obfuscated_contact`) | `info@example.com` | `<p>Contact: <a class="__cf_email__" data-cfemail="7019...">[email&#160;protected]</a></p>` inside main document body (`div` alongside revenue prose). | Keep undecoded, emit `obfuscated_contact` `CoverageGap`, return `partial`. |
| `RW-04-05`, `RW-04-08`, `RW-04-09`, `RW-04-13`, `RW-04-14` | `usable` | `rns@lseg.com` | `html > body > div[style="text-align:left;font-family:Arial, Helvetica, sans-serif; font-size: 10pt;"] > div > a[href="/cdn-cgi/l/email-protection#..."] > span[data-cfemail]` inside trailing standalone RNS attribution disclaimer boilerplate (`"This information is provided by RNS..."` outside announcement prose/tables, with zero `<footer>`/`<nav>` tags). | Deterministically XOR-decode inside boilerplate chrome and standalone regulatory attribution disclaimers with computed provenance; do not emit `partial`. |

## Direct DOM verification of `RW-04-06` (`exchange.html`, Hammerson PLC)

Inspection of the raw HTML bytes (`102,187` bytes, SHA-256 `f04c75f105931f15f225314cbc39c988b374cebe197cbbc9ac7f7556322f7719`) proved why no CSS-visibility extractor could simultaneously satisfy both prior assertions (`rw04-06-a` requiring `"Company information"` in `ordered_sequence` and `rw04-06-b` forbidding `"0864G"` and `"15:45:26 27 September 2024"`):

- `"Company information"` appears only once in the entire file (raw byte offset `35292`, or `35290` in CRLF-normalized text), inside `<div class="RichTextGrid-label Typestack--p1Bold"><div>Company information</div></div>`.
- Tracing its DOM ancestors reaches `<div class="Section article-detail" style="display: none">` (no overriding style rules expose it).
- Forbidden strings `"0864G"` (`tail="0864G"`) and `"15:45:26 27 September 2024"` (`tail="15:45:26 27 September 2024"`) reside inside that exact same `style="display: none"` container alongside duplicate `<h3 class="article-headline">Share Consolidation</h3>` and hidden `<a>Hammerson PLC</a>` elements (while a second copy lives escaped inside `<script>var articleBody=...</script>`).
- In the visible DOM (`TunedHTMLAdapterV2`, `455` bytes extracted), visible strings appear strictly in reading order across navigation and visible heading chrome: `"Market News"`, `"Hammerson PLC"`, `"About London Stock Exchange"`, while `"Share Consolidation - (HMSO) | London Stock Exchange"` resides in `<title>` and `<meta>` tags.
- Updating `rw04-06-a` to assert `"Market News"`, `"Hammerson PLC"`, `"About London Stock Exchange"` and adding `"Company information"` to `rw04-06-b` (`forbids`) removes the contradiction cleanly and aligns `TD-2-HTML` with `72/72` valid check expressibility.
