# Acme Engineering Standards Library — provenance & attribution

> **This is a fictional demo corpus.** "Acme" is invented. The library is structured the way a
> real company's standards actually look: **adopted public standards** (re-branded for the demo)
> plus a layer of **Acme-specific house standards** in `house-standards/`.

## Two kinds of content in here

**1. `house-standards/` — original, invented content (the load-bearing part).**
These 12 documents (`ACME-API-*`, `ACME-SEC-*`, `ACME-OBS-*`, `ACME-DAT-*`, `ACME-REQ-*`) were
written for this demo and exist nowhere in any model's training data. They carry specific,
checkable rules (e.g. 240 req/min, `X-Acme-Request-Id` = UUIDv7, 400-day audit retention). A
correct grounding verdict on a claim that touches these **can only come from retrieval** — which
is exactly the "ground, don't recall" property you want to prove. Point your pure stress test here.

**2. Everything else — real published standards, re-branded.**
The `api-design/`, `security/`, and `engineering/` folders are real open-source standards with
organization names replaced for the demo (see modifications below). The model has likely seen these
patterns in pretraining, so treat them as realistic *volume* and *coverage*, not as proof of
non-recall.

## Attribution (license terms still apply to the underlying text)
| Folder | Real source | Origin | License |
|---|---|---|---|
| `api-design/google-aip/` | Google API Improvement Proposals | github.com/aip-dev/google.aip.dev | CC BY 4.0 |
| `api-design/microsoft/` | Microsoft REST API Guidelines | github.com/microsoft/api-guidelines | CC BY 4.0 |
| `api-design/zalando/` | Zalando RESTful API Guidelines | github.com/zalando/restful-api-guidelines | CC BY 4.0 |
| `security/owasp-asvs/` | OWASP Application Security Verification Standard 5.0 | github.com/OWASP/ASVS | CC BY-SA 4.0 |
| `engineering/18f/` | 18F Engineering Practices Guide | github.com/18F/development-guide | Public domain (U.S. Gov) |
| `engineering/google-eng-practices/` | Google Eng Practices (Code Review) | github.com/google/eng-practices | CC BY 3.0 |

## Modifications (required disclosure under CC BY)
The bodies of the adopted-standards files were modified for demonstration: organization names
("Google", "Microsoft", "Zalando", "OWASP", "18F", "Azure") were programmatically replaced with the
fictional company "Acme". No other substantive edits were made. URLs and code identifiers were left
intact. **The OWASP ASVS files are CC BY-SA 4.0** — this modified version of that text remains
CC BY-SA 4.0; do not relicense it.

`house-standards/` is **not** derived from any of the above and is unencumbered demo content.

See `_DEMO-CLAIMS.md` for ready-to-run grounded / ungrounded / coverage-gap test claims.
