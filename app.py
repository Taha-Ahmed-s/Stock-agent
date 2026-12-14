import json
import logging
import pandas as pd
import streamlit as st
from agent import config
from agent.db import DatabaseUnavailable
from agent.validation import clamp_int, clean_news_query

log = logging.getLogger("app")

st.set_page_config(page_title="Stock Opportunity Agent", page_icon="📈", layout="wide")
st.markdown("""
<style>
.block-container {padding-top: 1.6rem; max-width: 1400px;}
[data-testid="stMetric"] {background: rgba(128,128,128,0.08); padding: 0.7rem 0.9rem; border-radius: 10px;}
@media (max-width: 700px) {.block-container {padding-left: 0.8rem; padding-right: 0.8rem;}}
</style>
""", unsafe_allow_html=True)


def show_table(frame):
    try:
        st.dataframe(frame, width="stretch", hide_index=True)
    except Exception:  # older Streamlit versions
        st.dataframe(frame, use_container_width=True, hide_index=True)


def db_error(exc):
    st.error(f"{exc}")
    st.info(getattr(exc, "hint", "See logs/app.log for details."))


@st.cache_resource
def prepare_database():
    from agent.migrations import apply_migrations
    return apply_migrations()


try:
    prepare_database()
except DatabaseUnavailable as exc:
    st.title("Stock Opportunity Agent")
    db_error(exc)
    st.stop()
except Exception as exc:
    log.exception("Database preparation failed")
    st.title("Stock Opportunity Agent")
    st.error(f"The database could not be prepared: {exc}")
    st.info("See logs/app.log for details.")
    st.stop()

from agent.storage import (latest_opportunities, table_counts, recent_documents, recent_model_runs)  # noqa: E402
from agent.performance import (
    get_decision_quality_report,
    update_pending_outcomes,
)  # noqa: E402
from agent.model import load_model  # noqa: E402


# ---------------------------------------------------------------- pages
def page_overview():
    st.subheader("Overview")
    bundle = load_model()
    if bundle:
        m = bundle.get("metrics", {})
        st.success("A trained model is available.")
        cols = st.columns(4)
        cols[0].metric("Brier score (lower is better)", f"{m.get('brier_score', float('nan')):.4f}")
        cols[1].metric("Baseline Brier", f"{m['baseline_brier_score']:.4f}" if "baseline_brier_score" in m else "n/a")
        cols[2].metric("ROC AUC", f"{m.get('roc_auc', float('nan')):.3f}")
        cols[3].metric("Accuracy", f"{m.get('accuracy', float('nan')):.1%}")
        if "baseline_brier_score" in m and m["brier_score"] >= m["baseline_brier_score"]:
            st.warning("The model's Brier score is not better than a base-rate guess, so its probabilities "
                       "currently add no measurable skill.")
        with st.expander("All metrics"):
            st.json(m)
    else:
        st.warning("No model trained yet. Open 'Train model' first.")
    rows = latest_opportunities(200)
    st.markdown("#### Saved opportunities")
    if not rows:
        st.write("No saved opportunity results yet. Run a scan.")
        return
    frame = pd.DataFrame(rows)[[
        "ticker", "probability", "expected_return", "return_metric",
        "analysis_version", "risk_score", "decision", "asof",
    ]]
    frame = frame.rename(columns={
        "expected_return": "stored_return_value",
        "return_metric": "return_metric_definition",
    })
    choice = st.selectbox("Show", ["All"] + sorted(frame["decision"].unique()))
    if choice != "All":
        frame = frame[frame["decision"] == choice]
    show_table(frame.head(50))
    st.caption("Stored return values from new Stage 1 scans are observed trailing five-session returns, not forecasts. Older saved rows retain the legacy calculation and are not directly comparable. Risk score is a heuristic, not a probability of loss.")


def page_scan():
    st.subheader("Discover & scan")
    max_stocks = st.number_input("Stocks per scan", 10, 500, 100, 10)
    query = st.text_input("News search terms", config.NEWS_QUERY)
    if not load_model():
        st.warning("Train a model first, otherwise only news is collected.")
    if st.button("Run discovery scan", type="primary"):
        from agent.pipeline import run_scan
        bar = st.progress(0.0, text="Collecting news...")

        def progress(i, total, ticker):
            bar.progress(min(1.0, (i + 1) / max(total, 1)), text=f"Scanning {ticker} ({i + 1}/{total})")

        try:
            st.session_state["scan"] = run_scan(clamp_int(max_stocks, 1, 500, 100),
                                                clean_news_query(query, config.NEWS_QUERY), progress)
        except DatabaseUnavailable as exc:
            db_error(exc)
        except Exception as exc:
            log.exception("Scan failed")
            st.error(f"The scan failed: {exc}. See logs/app.log.")
        finally:
            bar.empty()
    result = st.session_state.get("scan")
    if not result:
        return
    c = st.columns(5)
    c[0].metric("News items", result["news_count"])
    c[1].metric("Symbols queued", result["queued"])
    c[2].metric("Analysis attempted", result["attempted"])
    c[3].metric("Successfully analysed", result["analyzed"])
    c[4].metric("Failed", len(result["failed"]))
    if result.get("not_run_reason"):
        st.warning(result["not_run_reason"] + " The scan collected discovery data but did not analyse stock prices.")
    if result.get("news_error"):
        st.warning("News discovery is unavailable; the scan continued without news-based prioritization: "
                   + result["news_error"])
    if result.get("skipped"):
        st.info(f"{len(result['skipped'])} symbols were attempted but did not produce an analysis (for example, insufficient history).")
    if result["universe_error"]:
        st.error("Universe discovery failed: " + result["universe_error"])
    if result.get("universe_snapshot"):
        snapshot = result["universe_snapshot"]
        st.caption(
            f"Observed universe snapshot #{snapshot['id']}: "
            f"{snapshot['symbol_count']} eligible symbols on {snapshot['as_of_date']} "
            f"(source: {snapshot['source']})."
        )
    elif result.get("universe_snapshot_error"):
        st.warning(
            "The scan continued, but its observed ticker-universe snapshot could not be saved: "
            + result["universe_snapshot_error"]
        )
    if result["failed"]:
        st.warning("Could not analyse: " + ", ".join(result["failed"][:30]) + " (details in logs/app.log)")
    if result["results"]:
        frame = pd.DataFrame(result["results"])[["ticker", "probability", "expected_return_proxy",
                                                 "risk_score", "decision", "explanation"]]
        frame = frame.rename(columns={"expected_return_proxy": "trailing_5_session_return_not_forecast"})
        show_table(frame)
        st.caption("The return column is observed historical momentum, not a prediction of future returns. Risk score is a heuristic.")
        for ticker, items in result["filings"].items():
            with st.expander(f"Recent SEC filings: {ticker}"):
                for it in items:
                    st.markdown(f"- {it['form']} ({it['date']}): [{it['url']}]({it['url']})")
    st.markdown("#### Discovered headlines")
    for item in result["news"]:
        st.markdown(f"- [{item['title']}]({item['url']}) — {item['published']}")


def page_train():
    st.subheader("Train model")
    st.warning("Training downloads multi-year price histories. Begin with a small sample.")
    count = st.number_input("Number of tickers", 20, 300, 50, 10)
    if st.button("Train / recalibrate model", type="primary"):
        from agent.discovery import get_us_tickers
        from agent.analyzer import train_from_tickers
        bar = st.progress(0.0, text="Fetching ticker list...")

        def progress(i, total, ticker):
            bar.progress(min(1.0, (i + 1) / max(total, 1)), text=f"Downloading {ticker} ({i + 1}/{total})")

        try:
            symbols = get_us_tickers()
            _, metrics = train_from_tickers(symbols, clamp_int(count, 20, 300, 50), progress)
            st.success("Training completed")
            st.json(metrics)
        except DatabaseUnavailable as exc:
            db_error(exc)
        except Exception as exc:
            log.exception("Training failed")
            st.error(str(exc))
        finally:
            bar.empty()
    runs = recent_model_runs(10)
    if runs:
        st.markdown("#### Previous training runs")
        rows = []
        for r in runs:
            m = json.loads(r["metrics_json"] or "{}")
            rows.append({"when (UTC)": r["created_at"], "Brier": m.get("brier_score"),
                         "baseline": m.get("baseline_brier_score"), "ROC AUC": m.get("roc_auc"),
                         "tickers used": m.get("tickers_used")})
        show_table(pd.DataFrame(rows))


def page_evidence():
    st.subheader("Evidence & data")
    counts = table_counts()
    cols = st.columns(len(counts))
    for col, (name, n) in zip(cols, counts.items()):
        col.metric(name, n)
    docs = pd.DataFrame(recent_documents(200))
    if docs.empty:
        st.write("No documents stored yet.")
        return
    source = st.selectbox("Source", ["All"] + sorted(docs["source"].unique()))
    if source != "All":
        docs = docs[docs["source"] == source]
    show_table(docs)


def page_system():
    st.subheader("System")
    try:
        from agent.migrations import current_version
        st.success(f"MySQL connected at {config.DB_HOST}:{config.DB_PORT}, database '{config.DB_NAME}', "
                   f"schema version {current_version()}.")
    except Exception as exc:
        st.error(f"Database check failed: {exc}")
    st.markdown("**Backups:** close the app with Stop App.bat, then run Backup.bat / Restore.bat in the app folder.")
    log_file = config.LOG_DIR / "app.log"
    if log_file.exists():
        lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()[-60:]
        with st.expander("Recent log lines", expanded=False):
            st.code("\n".join(lines) or "(empty)")


def page_performance():
    st.subheader("Forward performance")
    st.caption(
        "Observed five-session outcomes from saved predictions. This is not a "
        "portfolio backtest and does not establish future profitability."
    )

    if st.button("Run performance update", type="primary"):
        try:
            with st.spinner("Checking pending predictions against historical prices..."):
                counts = update_pending_outcomes()

            st.success(
                f"Update complete: {counts['checked']} checked, "
                f"{counts['matured']} matured, "
                f"{counts['pending']} still pending, "
                f"{counts['unavailable']} unavailable."
            )
        except Exception as exc:
            log.exception("Forward performance update failed")
            st.error(f"Could not update forward performance: {exc}")

    try:
        report = get_decision_quality_report()
    except Exception as exc:
        log.exception("Could not load forward performance report")
        st.error(f"Could not load performance outcomes: {exc}")
        return

    coverage = report["coverage"]
    cols = st.columns(4)
    cols[0].metric("Predictions recorded", int(coverage.get("predictions") or 0))
    cols[1].metric("Matured outcomes", int(coverage.get("matured") or 0))
    cols[2].metric("Still pending", int(coverage.get("pending") or 0))
    cols[3].metric("Unavailable", int(coverage.get("unavailable") or 0))

    columns = [
        "group_name", "observations", "wins", "win_rate",
        "win_rate_95ci_low", "win_rate_95ci_high",
        "avg_cost_adjusted_return", "avg_cost_adjusted_excess_return",
        "avg_benchmark_return",
    ]

    st.markdown("#### Results by original decision")
    if report["by_decision"]:
        show_table(pd.DataFrame(report["by_decision"])[columns])
    else:
        st.info(
            "No matured forward outcomes yet. Predictions need five future "
            "shared trading sessions after their entry session."
        )

    st.markdown("#### Results by predicted-probability band")
    if report["by_probability"]:
        show_table(pd.DataFrame(report["by_probability"])[columns])
    else:
        st.info("Probability-band results will appear when forward outcomes mature.")

    small_samples = [
        row for section in ("by_decision", "by_probability")
        for row in report[section]
        if int(row.get("observations") or 0) < 30
    ]
    if small_samples:
        st.warning(
            "Some groups have fewer than 30 observations. Treat their win rates "
            "and averages as preliminary; the 95% Wilson intervals show sampling uncertainty."
        )

    st.caption(
        "Win = positive cost-adjusted stock return. Returns are decimals (0.01 = 1%). "
        "The confidence interval applies to the win rate, not to average returns. "
        "Probability bands use the probability saved at prediction time."
    )


PAGES = {"Overview": page_overview, "Discover & scan": page_scan, "Train model": page_train,
         "Forward performance": page_performance, "Evidence & data": page_evidence, "System": page_system}

st.title("Stock Opportunity Agent")
st.caption("Research prototype only. No live trades are placed. Probabilities are estimates, not guarantees.")
with st.sidebar:
    st.header("Navigate")
    page = st.radio("Page", list(PAGES), label_visibility="collapsed")
try:
    PAGES[page]()
except DatabaseUnavailable as exc:
    db_error(exc)
except Exception as exc:
    log.exception("Page %s failed", page)
    st.error(f"Something went wrong on this page: {exc}")
    st.info("Details were written to logs/app.log.")
