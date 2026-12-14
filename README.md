# Stock Opportunity Agent (local Windows app)

A local research tool that discovers finance headlines, downloads daily prices, trains a calibrated statistical model and ranks US stocks. Data is stored in a **local MySQL database** and the app opens in **Google Chrome** from a double-click.

> **Not financial advice.** The probability is a screening estimate. It does not guarantee profit, places no orders, and has not been validated for real-money use. See "Limitations" at the end.

## Quick start

1. Start **XAMPP** once so it is installed and working (you do not need Apache; only MySQL is used).
2. Double-click **`Install.bat`** (needs internet; takes a few minutes the first time).
3. Double-click **`Start App.bat`** (or the *Stock Opportunity Agent* desktop shortcut). Chrome opens with the app.
4. Go to **Train model** (start with 50 tickers), then **Discover & scan**.
5. When finished, double-click **`Stop App.bat`**.

## About "MySQL" and XAMPP

XAMPP's MySQL module actually runs **MariaDB**, a MySQL-compatible server. This app uses standard SQL and the PyMySQL driver, so it works with XAMPP's server as well as with Oracle MySQL 8. Nothing is silently replaced by SQLite: if the server is not reachable the app stops with a message. To use Oracle MySQL 8 instead, install it, then set `DB_HOST` / `DB_PORT` in `.env` (use a different port such as 3307 if XAMPP is also installed) and run `Install.bat` again.

## What each file does

| File | Purpose |
|---|---|
| `Install.bat` | Creates the Python environment, installs packages, creates database `stock_agent` and a dedicated database user with a random password (saved only in `.env`), creates the tables, adds a desktop shortcut. |
| `Start App.bat` | Checks MySQL (starts XAMPP's MySQL if it is stopped), applies database updates, starts the app on `http://localhost:8501`, opens Chrome. Running it twice does not start a second copy or open a second window. |
| `Stop App.bat` | Stops the app server. MySQL is left running (XAMPP Control Panel stops it). |
| `Backup.bat` | Saves the database (and trained model) to `backups\`. |
| `Restore.bat` | Restores a chosen backup (asks you to type YES). Stop the app first. |
| `Run Tests.bat` | Runs the unit tests plus a create/read/update/delete test on your real database. |

## Configuration (`.env`)

After cloning the repository, copy `.env.example` to `.env` and replace the database password with the value created by `Install.bat`. Keep `.env` local: it contains credentials and is intentionally excluded from Git. Invalid numeric settings and unsupported log levels now stop startup with a clear configuration error instead of silently falling back to defaults.

Created by `Install.bat`. Never share it. Useful settings:

- `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`: local MySQL connection. Credentials are read only by the Python server and are never sent to the browser.
- `APP_PORT`: preferred port (default 8501). If it is busy, the launcher picks the next free port and tells you.
- `CHROME_APP_MODE`: `true` opens a clean app-style window; `false` opens a normal Chrome tab.
- `SEC_USER_AGENT`: required before SEC lookups; set an application name plus a real contact email (SEC fair-access identity). The application refuses to make SEC requests when this is blank or uses an example.com placeholder.
- `PROVIDER_RETRY_ATTEMPTS`: external-provider retry attempts (default 3, maximum 5).
- `PROVIDER_RETRY_BASE_DELAY`: initial retry delay in seconds (default 0.5; exponential backoff with jitter).
- `DATA_MAX_AGE_DAYS`: maximum calendar age of the newest daily price bar (default 7, allowed 1–30). Older or future-dated market histories are rejected rather than used for training or analysis.
- `XAMPP_DIR`: only needed if XAMPP is not in `C:\xampp`.

## Database

Tables are created and updated automatically from the numbered files in `migrations\` (tracked in a `schema_migrations` table), every time the app starts. To change the schema later, add a new file such as `002_add_something.sql`; never edit an applied one.

## Daily use after a Windows restart

Just double-click `Start App.bat`. XAMPP's MySQL does not start with Windows by itself, so the launcher starts it if needed.

## Troubleshooting

| Message / symptom | Fix |
|---|---|
| "Python 3.10 or newer was not found" | Install Python from python.org, tick **Add python.exe to PATH**, run `Install.bat` again. |
| "MySQL is not running ... could not be started" | Open XAMPP Control Panel, click **Start** next to MySQL. If it turns red, another program may use port 3306 (see its log), or MySQL did not shut down cleanly. |
| Install asks for a MySQL root password | XAMPP's default is empty; if you set one, type it. It is used once and not saved. |
| "MySQL rejected user 'stock_agent'" | Run `Install.bat` again (it resets the user's password to match `.env`). |
| "Port 8501 is used by another program" | Nothing to do; the launcher chooses another port. Or set `APP_PORT` in `.env`. |
| Browser shows nothing / app did not start | Read `logs\server.err.log` and `logs\app.log`. |
| Scan finds nothing | Train a model first. Check `logs\app.log` for per-ticker failures (internet, Yahoo rate limits). |
| Chrome not found | The default browser is opened instead. |
| `Start App.bat` says already running but nothing opens | Run `Stop App.bat`, then `Start App.bat`. |

Logs: `logs\app.log` (application, rotating), `logs\launcher.log` (scripts), `logs\server.*.log` (web server).

## Internet is still required for data

The app and database are fully local and nothing is hosted remotely, but the market data (Yahoo Finance via yfinance), headlines (Google News RSS), ticker list (Nasdaq) and SEC filing links come from the internet.

## V1.1 stability and correctness changes

- Model partitions are now based on unique observation dates, so all tickers from a date remain together. Each fit/calibration/test boundary has a purge gap equal to the configured prediction horizon to reduce overlapping forward-label leakage.
- The final holdout remains a single chronological evaluation period; this is not a full walk-forward backtest.
- RSI explicitly handles no-loss, no-gain, and flat rolling windows.
- Downloaded OHLCV data is checked for required columns, duplicate dates, non-positive prices, negative volume, and inconsistent high/low ranges before storage or analysis.
- Scan output distinguishes queued, attempted, successfully analyzed, skipped, and failed symbols. `scanned` now means attempted analysis, not merely queued symbols.
- Windows restore imports the SQL backup through redirected standard input, avoiding the MySQL client's interactive `source` path parsing for backup filenames containing spaces.
- The migration runner now fails closed when an already-applied migration checksum changes; schema changes must use a new numbered migration.

## Market-data reliability safeguards

- Yahoo Finance history downloads and Nasdaq ticker-universe requests use bounded retries for transient failures. Market scans continue without news prioritization when the RSS provider remains unavailable; universe and price failures are surfaced rather than silently treated as valid data.
- Daily price histories are checked for freshness before being returned to training or analysis. The default seven-calendar-day threshold allows ordinary weekends and a limited holiday gap; operators can adjust it in `.env`.
- Prediction evidence records the provider, requested history period, retrieval timestamp, symbol, history date range, and whether adjusted-close data was present. The prices table also stores its source and retrieval timestamp.
- SEC EDGAR requests require an operator-configured application identity and real contact email. SEC filing lookup is skipped with a clear warning when this is not configured.

## Observed ticker-universe history

- Each successful market scan stores an immutable snapshot of the eligible common-stock universe returned by the configured Nasdaq screener source.
- A snapshot records its as-of date, UTC retrieval timestamp, source label, eligibility-filter version, symbol count, and a SHA-256 fingerprint of the sorted symbols. Repeating identical content for the same date/source/filter is idempotent; changed content creates a separate observation.
- Snapshot comparisons report additions and removals only between two snapshots that were actually collected.
- **Important:** collection begins when this feature is deployed. These observations do not reconstruct past constituents, delisted companies, mergers, or historical exchange membership. A genuinely survivorship-bias-aware historical backtest still requires a licensed point-in-time universe source.

## Remaining limitations

- yfinance is not an exchange-direct feed; replace it with a licensed feed before any real-money use.
- The model still needs a full purged walk-forward backtest, point-in-time fundamentals/news, survivorship-bias controls, and issuer/entity resolution before its predictions can be treated as decision-grade.
- The legacy `expected_return` storage field contains the observed trailing five-session return, not a forecast. The UI labels it accordingly. `risk_score` remains a 0–100 heuristic based on annualized 20-session volatility plus a low-volume penalty; it is not a probability of loss or a complete risk model. Compare the model's Brier score with the baseline shown on the Overview page; if it is not lower, the model adds no measurable probability skill.
- Screener rows without an explicit common-stock security type must identify common stock/common shares/ordinary shares in the instrument name. Ambiguous issuer names are excluded rather than assumed to be common equity.
- Headline ticker extraction is a heuristic; results are filtered against the ticker universe but can still be wrong.
