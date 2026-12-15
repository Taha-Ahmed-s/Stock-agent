import json
import logging
import numpy as np
import pandas as pd
import joblib
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import LogisticRegression
from sklearn.calibration import CalibratedClassifierCV
from sklearn.metrics import brier_score_loss,accuracy_score,roc_auc_score
from .config import MODEL_DIR,MIN_TRAIN_ROWS,MIN_CALIBRATION_ROWS,HORIZON_DAYS
from .storage import record_model_run

log = logging.getLogger(__name__)

FEATURES = ["ret1","ret5","ret20","dist_ma20","dist_ma50","dist_ma200",
            "rsi14","macd_pct","macd_signal_pct","volatility20",
            "volume_ratio20","range_pct"]

def _calibrator(base):
    """Calibrate an already-fitted model. Newer scikit-learn removed cv='prefit'."""
    try:
        from sklearn.frozen import FrozenEstimator
        return CalibratedClassifierCV(FrozenEstimator(base),method="sigmoid")
    except ImportError:
        return CalibratedClassifierCV(estimator=base,method="sigmoid",cv="prefit")

def train_model(dataset,extra_metrics=None,horizon_sessions=HORIZON_DAYS):
    """Train using date-based, purged chronological fit/calibration/test partitions.

    Rows from different tickers on the same date always stay in the same partition.
    The purge prevents forward-return labels from crossing partition boundaries.
    """
    if not isinstance(dataset,pd.DataFrame):
        raise ValueError("Training data must be a pandas DataFrame.")
    if not set(FEATURES+['target']).issubset(dataset.columns):
        raise ValueError("Training data must contain all model features and a target column.")
    if len(dataset)<MIN_TRAIN_ROWS:
        raise ValueError(f"Need at least {MIN_TRAIN_ROWS} labelled rows; got {len(dataset)}.")
    if not isinstance(horizon_sessions,int) or isinstance(horizon_sessions,bool) or horizon_sessions<1:
        raise ValueError("horizon_sessions must be a positive integer.")

    dataset=dataset.copy()
    target_values=set(pd.to_numeric(dataset["target"],errors="coerce").dropna().unique())
    if not target_values.issubset({0,1}) or dataset["target"].isna().any():
        raise ValueError("Training targets must contain only non-missing binary values 0 and 1.")
    parsed_dates=pd.to_datetime(dataset.index,errors="coerce")
    if parsed_dates.isna().any():
        raise ValueError("Training dataset index must contain valid observation dates.")
    dataset.index=pd.DatetimeIndex(parsed_dates).normalize()
    dataset=dataset.sort_index()
    dates=pd.DatetimeIndex(dataset.index.unique()).sort_values()
    purge=horizon_sessions
    test_start=int(len(dates)*0.80)
    calibration_start=int(test_start*0.75)
    fit_end=calibration_start-purge
    calibration_end=test_start-purge
    if fit_end<=0 or calibration_end<=calibration_start:
        raise ValueError("Not enough distinct dates for purged fit, calibration, and test periods.")

    fit_dates=dates[:fit_end]
    calibration_dates=dates[calibration_start:calibration_end]
    test_dates=dates[test_start:]
    fit_data=dataset.loc[dataset.index.isin(fit_dates)]
    calibration_data=dataset.loc[dataset.index.isin(calibration_dates)]
    test_data=dataset.loc[dataset.index.isin(test_dates)]
    if len(fit_data)<MIN_TRAIN_ROWS//2:
        raise ValueError("Insufficient fitting observations after purging overlapping label periods.")
    if len(calibration_data)<MIN_CALIBRATION_ROWS:
        raise ValueError("Insufficient calibration observations after purging overlapping label periods.")
    if len(test_data)<2:
        raise ValueError("Insufficient final holdout observations.")

    X_fit,y_fit=fit_data[FEATURES],fit_data['target'].astype(int)
    X_cal,y_cal=calibration_data[FEATURES],calibration_data['target'].astype(int)
    X_test,y_test=test_data[FEATURES],test_data['target'].astype(int)
    if any(y.nunique()<2 for y in (y_fit,y_cal,y_test)):
        raise ValueError("Fit, calibration, and final test periods must each contain both outcome classes.")

    base=Pipeline([
        ("imputer",SimpleImputer(strategy="median")),
        ("scaler",StandardScaler()),
        ("classifier",LogisticRegression(max_iter=2000,class_weight="balanced"))
    ])
    base.fit(X_fit,y_fit)
    calibrated=_calibrator(base)
    calibrated.fit(X_cal,y_cal)
    probabilities=calibrated.predict_proba(X_test)[:,1]
    predictions=(probabilities>=0.5).astype(int)
    baseline=np.full(len(y_test),float(y_fit.mean()))
    metrics={
        "fit_rows":int(len(fit_data)),
        "calibration_rows":int(len(calibration_data)),
        "holdout_rows":int(len(test_data)),
        "fit_date_start":str(fit_dates.min().date()),
        "fit_date_end":str(fit_dates.max().date()),
        "calibration_date_start":str(calibration_dates.min().date()),
        "calibration_date_end":str(calibration_dates.max().date()),
        "holdout_date_start":str(test_dates.min().date()),
        "holdout_date_end":str(test_dates.max().date()),
        "purged_sessions_per_boundary":purge,
        "distinct_dates":int(len(dates)),
        "brier_score":float(brier_score_loss(y_test,probabilities)),
        "baseline_brier_score":float(brier_score_loss(y_test,baseline)),
        "accuracy":float(accuracy_score(y_test,predictions)),
        "roc_auc":float(roc_auc_score(y_test,probabilities)),
        "positive_rate":float(y_test.mean()),
        "note":"Date-based purged chronological holdout. All tickers on a date stay together. "
               "This is not a full walk-forward backtest; survivorship and point-in-time data risks remain."
    }
    metrics.update(extra_metrics or {})
    path=MODEL_DIR/"profit_probability.joblib"
    tmp=path.with_suffix(".tmp")
    joblib.dump({
        "model": calibrated,
        "features": list(FEATURES),
        "feature_schema_version": "price-volume-v1",
        "model_version": "direction-5-session-v1",
        "target_definition": "next_shared_session_entry_then_5_session_stock_return_greater_than_round_trip_cost",
        "metrics": metrics,
    },tmp)
    tmp.replace(path)
    record_model_run("trained",metrics,path)
    log.info("Model trained: %s",json.dumps(metrics))
    return calibrated,metrics

def load_model():
    path = MODEL_DIR/"profit_probability.joblib"
    return joblib.load(path) if path.exists() else None

def predict(bundle,row):
    """Predict using a schema-checked model bundle.

    Legacy bundles without a stored feature list remain readable for backwards
    compatibility, but newly trained bundles must match the active schema exactly.
    """
    if not isinstance(bundle, dict) or "model" not in bundle:
        raise ValueError("Model bundle is invalid or missing its model.")
    stored_features = bundle.get("features")
    if stored_features is not None and list(stored_features) != list(FEATURES):
        raise ValueError(
            "Model feature schema is incompatible with the active application. "
            "Retrain or explicitly migrate the model before scanning."
        )
    stored_schema = bundle.get("feature_schema_version")
    if stored_schema is not None and stored_schema != "price-volume-v1":
        raise ValueError(
            "Model feature schema version is unsupported by the active application."
        )
    if not hasattr(bundle["model"], "predict_proba"):
        raise ValueError("Model bundle does not contain a probability classifier.")
    X = pd.DataFrame([{key:row.get(key) for key in FEATURES}], columns=FEATURES)
    probabilities = np.asarray(bundle["model"].predict_proba(X), dtype=float)
    if probabilities.ndim != 2 or probabilities.shape != (1, 2):
        raise ValueError("Model returned an unexpected probability shape.")
    if not np.isfinite(probabilities).all() or (probabilities < 0).any() or (probabilities > 1).any():
        raise ValueError("Model returned invalid class probabilities.")
    if not np.isclose(float(probabilities.sum()), 1.0, atol=1e-6):
        raise ValueError("Model class probabilities must sum to 1.")
    probability = float(probabilities[0, 1])
    if not np.isfinite(probability) or not 0 <= probability <= 1:
        raise ValueError("Model returned an invalid probability.")
    return probability
