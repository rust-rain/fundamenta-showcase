# Engineering notes

## Designing for incomplete feeds

Fundamenta treats discovery, financial-statement retrieval, and calculation as separate operations. An issuer snapshot records the disclosure date and position weights. A company snapshot records a separate fetch time. That separation lets an issuer fail without wiping successful company results, and it lets a refresh update one ticker at a time without making stale values look current.

The ratio registry records the formula, units, and required inputs. Before dividing, the calculations check the fiscal period ends and use figures in their original reporting currency. The offline replays exercise non-positive cash flow, missing and misaligned periods, conflicting security identifiers, partial ETF coverage, and overlapping fund membership.

## Verifying the workflow

1. Reproduce the interface at `http://127.0.0.1:8000/?demo=1` with fictional companies and no external browser requests.
2. Run the offline suite for calculations, provider parsing, refresh and cache behavior, exports, and API responses. The suite uses temporary storage and disallows network connections.
3. Run `scripts/live_smoke.py` to check availability independently. In the 5 December 2026 run, 35 equities loaded successfully. SMH returned all 25 disclosed equities. BUG's issuer responded with HTTP 429, so the app labelled its ten available Yahoo holdings as partial. The script reported incomplete coverage via its exit code.

The distinction between repeatable tests and live observations is deliberate. A passing offline replay checks behavior for known inputs. Live execution checks what the provider actually returned on that run. Live datasets and logs with constituent values stay outside the source tree.
