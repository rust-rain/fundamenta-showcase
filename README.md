# Fundamenta

Fundamenta is a local equity research screener. It combines the disclosed holdings of configured ETFs with standalone stocks and compares companies using fiscal-year free cash flow, debt, and revenue growth. Each loaded row identifies its source, reporting period, and fetch time. The app shows partial holdings, stale snapshots, and failed tickers in the same workflow.

## Run locally

Open Ubuntu in WSL. Run these commands from the repository root with Python 3.11.5 or later.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m pytest -q
python -m fundamenta
```

If Ubuntu's system Python lacks `venv` or `pip`, use the equivalent commands with [uv](https://docs.astral.sh/uv/).

```bash
uv venv .venv
uv pip install --python .venv/bin/python -e '.[dev]'
.venv/bin/python -m pytest -q
.venv/bin/python -m fundamenta
```

Open [the live-sourced screener](http://127.0.0.1:8000) from Windows or WSL. Open [synthetic demo mode](http://127.0.0.1:8000/?demo=1) for a reproducible walkthrough using fictional companies. Demo mode makes no market-data requests. The browser loads bundled styles and Alpine locally, so the demo also works without internet access after installation.

Run a separate live check from the same environment.

```bash
python scripts/live_smoke.py
```

The smoke check starts with an empty temporary cache, prints source, coverage, and timing, and returns a nonzero exit code for incomplete or failed coverage. A partial result can still contain usable company data. The automated test suite runs offline with synthetic provider replays.

## Compare equities

- **Debt / FCF (FY)** divides fiscal year-end debt by that year's free cash flow. A non-positive FCF leaves the ratio unavailable.
- **FCF margin (FY)** divides fiscal-year FCF by fiscal-year revenue and expresses it as a percentage. A negative margin is valid when revenue is positive.
- **Revenue growth (FY YoY)** compares consecutive fiscal years. **Revenue growth (TTM YoY)** compares trailing four-quarter periods twelve months apart, when eight comparable quarters are available.

The preset thresholds are editable before a criterion is added. They start at debt / FCF below 5×, FCF margin above 10%, and annual revenue growth above 10%. The advanced screener combines criteria with AND or OR, supports groups, and saves filters locally. The overview keeps unavailable rows visible and lets you filter by ETF.

## Sources and storage

Edit `fundamenta/universe.json` or set `FUNDAMENTA_UNIVERSE_FILE` to an absolute path for a separate JSON file. The default universe uses BUG, the U.S. SMH fund, and NVDA. BUG, SMH, and SOXX have issuer adapters. `stocks` accepts Yahoo Finance tickers such as `NVDA` or `000660.KS`. Use `listing_overrides` to map a verified ISIN, issuer identifier, or raw symbol to a Yahoo listing. Use an identifier when a ticker alone is ambiguous.

```json
{
  "funds": ["BUG", "SMH"],
  "stocks": ["NVDA"],
  "listing_overrides": {}
}
```

- Fundamentals and available FX observations come from [Yahoo Finance via yfinance](https://ranaroussi.github.io/yfinance/). Ratios use aligned reporting-currency values and require no FX conversion. Absolute USD fields are present only when a valid rate is available. The latest valid recent rate is used and its date is exported, so the USD values are approximate conversions.
- The holdings adapters read issuer disclosures from [Global X](https://www.globalxetfs.com/funds/bug/), [VanEck](https://www.vaneck.com/us/en/investments/semiconductor-etf-smh/holdings/), and [iShares](https://www.ishares.com/us/products/239705/ishares-semiconductor-etf). The Yahoo top-holdings fallback is explicitly partial. Disclosure dates and fetch timestamps are separate. Unresolved equity positions remain visible and cash appears on the fund card.
- Refreshes use one background worker with provider deadlines, pacing, cached snapshots and backoff. The default cache lifetime is 24 hours. An unchanged issuer disclosure can still be several days old over weekends and holidays. Fetch times are shown in Europe/Berlin time.
- Runtime snapshots, filters, and exports live under `~/.local/share/fundamenta` or an explicit `FUNDAMENTA_DATA_DIR`. The app imports v1 saved filters from a legacy checkout on first use, excluding the old built-in preset. Live and demo exports use separate dated folders. The **Write CSV/Parquet** button also writes JSON with source, data status and date metadata.

## Project structure

- `fundamenta/ingestion/` contains the statement, FX, and issuer adapters.
- `fundamenta/domain/` defines metrics, warnings, and filter evaluation.
- `fundamenta/pipeline.py` assembles the universe and manages refresh and provenance.
- `fundamenta/storage/` contains local snapshots, filters, synthetic demo, and export logic.
- `fundamenta/api/` and `fundamenta/static/` serve the loopback API and frontend.
- `tests/` exercises provider replays, API and domain behavior offline.

The engineering workflow pairs an implementation spec with offline tests and a separate live check. The smoke report distinguishes successful data retrieval from complete ETF coverage.

## Frontend assets

Alpine 3.14.9 is served from `fundamenta/static/vendor/` with an integrity check. Tailwind 3.4.17 generates `site.css` at build time. Their MIT notices are in the same vendor directory. To regenerate CSS after editing HTML or JavaScript, run this from the repo root.

```bash
npm exec --yes --package tailwindcss@3.4.17 -- tailwindcss \
  --input fundamenta/static/tailwind.input.css --output fundamenta/static/site.css \
  --content 'fundamenta/static/index.html,fundamenta/static/app.js' --minify
```

## Use boundary

Run a single local server bound to `127.0.0.1`. There are no user accounts or multi-tenant access controls. Live mode sends ticker requests to data providers, so use only a universe you are comfortable disclosing to those providers. yfinance documents Yahoo Finance as personal-use data. Reported figures and ETF disclosures can be late, incorrect, or subject to usage terms. The repository ships software and fictional fixtures. Live results and exports are for local research under their providers' terms. This tool does not provide investment advice.
