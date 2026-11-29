"""Precision / recall of the matching passes against an answer key (Phase 3 task 6)."""
import pandas as pd
import pytest

from scripts.evaluate_matching import evaluate

TRUTH = pd.DataFrame([
    {"row": 1, "new_key": "N1", "original_key": "K1", "noise": "none"},
    {"row": 2, "new_key": "N2", "original_key": "K2", "noise": "date"},
    {"row": 3, "new_key": "N3", "original_key": "K3", "noise": "desc"},
    {"row": 4, "new_key": "", "original_key": "K4", "noise": "empty"},
    {"row": 5, "new_key": "N5", "original_key": "K5", "noise": "none"},  # K5 not in GL: cannot be matched
])
ANCHOR = {"K1", "K2", "K3", "K4", "K9"}


def test_precision_recall_per_pass():
    matches = [
        {"source": "FA", "source_key": "N1", "anchor_key": "K1", "pass": "rule"},           # tp
        {"source": "FA", "source_key": "#row4", "anchor_key": "K4", "pass": "probabilistic"},  # tp
        {"source": "FA", "source_key": "N3", "anchor_key": "K9", "pass": "probabilistic"},  # fp
        {"source": "MA", "source_key": "X", "anchor_key": "K2", "pass": "rule"},            # other source: ignored
    ]
    suggestions = [{"source": "FA", "source_key": "N2", "anchor_key": "K2", "probability": 0.9}]
    r = evaluate(matches, suggestions, TRUTH, ANCHOR, source="FA")
    assert r["denominator"] == 4
    assert r["passes"]["rule"] == {"matched": 1, "tp": 1, "fp": 0, "precision": 1.0, "recall": 0.25}
    assert r["passes"]["probabilistic"] == {"matched": 2, "tp": 1, "fp": 1, "precision": 0.5, "recall": 0.25}
    assert r["automatic"]["precision"] == pytest.approx(2 / 3) and r["automatic"]["recall"] == 0.5
    assert r["suggested"] == {"count": 1, "correct": 1, "precision": 1.0}
    assert r["automatic_plus_suggested_recall"] == 0.75
    assert r["by_noise"]["none"] == {"rows": 1, "automatic": 1.0, "with_suggestions": 1.0}
    assert r["by_noise"]["date"] == {"rows": 1, "automatic": 0.0, "with_suggestions": 1.0}
    assert r["by_noise"]["desc"]["automatic"] == 0.0
    assert r["missed"] == 1
