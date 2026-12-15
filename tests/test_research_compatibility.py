import numpy as np
import pytest

from agent.discovery import common_stock_symbols
from agent import model


def test_common_stock_filter_accepts_plain_and_standard_class_shares():
    assert common_stock_symbols(["AAPL", "BRK-B", "BF-B", "GOOG"]) == [
        "AAPL", "BRK-B", "BF-B", "GOOG"
    ]


def test_common_stock_filter_rejects_known_non_common_suffixes_and_bad_symbols():
    assert common_stock_symbols([
        "AAPL", "XYZ-U", "ABC-P", "WXYZ-W", "RIGHT-R", "TOO-LONG"
    ]) == ["AAPL"]


class ProbabilityModel:
    def predict_proba(self, frame):
        return np.array([[0.25, 0.75]])


def test_prediction_rejects_incompatible_feature_schema():
    bundle = {"model": ProbabilityModel(), "features": list(model.FEATURES) + ["future_feature"]}
    with pytest.raises(ValueError, match="incompatible"):
        model.predict(bundle, {name: 0.0 for name in model.FEATURES})


def test_prediction_rejects_invalid_probability_output():
    class InvalidProbabilityModel:
        def predict_proba(self, frame):
            return np.array([[0.2, 0.9]])

    bundle = {"model": InvalidProbabilityModel(), "features": list(model.FEATURES)}
    with pytest.raises(ValueError, match="sum to 1|probability"):
        model.predict(bundle, {name: 0.0 for name in model.FEATURES})
