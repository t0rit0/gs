"""
Unit tests for MetricBM25Index.

Tests BM25-based metric name normalization.
"""

import pytest

from backend.services.metric_bm25 import MetricBM25Index


@pytest.fixture
def mapping() -> dict[str, str]:
    """Sample metric mapping matching NODE_TO_METRIC_MAPPING structure."""
    return {
        "systolic blood pressure": "Systolic BP",
        "systolic": "Systolic BP",
        "systolic bp": "Systolic BP",
        "diastolic blood pressure": "Diastolic BP",
        "diastolic": "Diastolic BP",
        "blood pressure": "Blood Pressure",
        "bp": "Blood Pressure",
        "heart rate": "Heart Rate",
        "hr": "Heart Rate",
        "pulse": "Heart Rate",
        "pulse rate": "Heart Rate",
        "glucose": "Glucose",
        "blood glucose": "Glucose",
        "blood sugar": "Glucose",
        "fasting glucose": "Glucose",
        "fasting blood glucose": "Glucose",
        "weight": "Weight",
        "body weight": "Weight",
        "bmi": "BMI",
        "body mass index": "BMI",
        "total cholesterol": "Total Cholesterol",
        "ldl": "LDL Cholesterol",
        "ldl cholesterol": "LDL Cholesterol",
        "hdl cholesterol": "HDL Cholesterol",
        "triglycerides": "Triglycerides",
        "hba1c": "HbA1c",
        "creatinine": "Creatinine",
        "egfr": "eGFR",
    }


@pytest.fixture
def index(mapping: dict[str, str]) -> MetricBM25Index:
    idx = MetricBM25Index()
    idx.build(mapping)
    return idx


class TestMetricBM25IndexBuild:

    def test_build_initializes_index(self, mapping):
        idx = MetricBM25Index()
        assert not idx.initialized
        idx.build(mapping)
        assert idx.initialized

    def test_build_with_extra_metrics(self, mapping):
        idx = MetricBM25Index()
        idx.build(mapping, extra_metrics=["New Metric"])
        results = idx.search("new metric")
        assert len(results) == 1
        assert results[0][0] == "New Metric"

    def test_build_deduplicates_extra_metrics(self, mapping):
        """Extra metric that already exists in mapping should not be duplicated."""
        idx = MetricBM25Index()
        idx.build(mapping, extra_metrics=["Systolic BP"])
        # "Systolic BP" should still map correctly
        results = idx.search("systolic")
        assert len(results) >= 1
        assert "Systolic BP" in results[0]


class TestMetricBM25IndexSearch:

    def test_exact_match(self, index: MetricBM25Index):
        """Direct mapping variants should return correct metric."""
        results = index.search("systolic blood pressure")
        assert len(results) >= 1
        assert results[0][0] == "Systolic BP"

    def test_partial_word_match(self, index: MetricBM25Index):
        """Partial queries should return relevant metrics."""
        results = index.search("systolic")
        assert len(results) >= 1
        assert results[0][0] == "Systolic BP"

    def test_variant_match_blood_sugar(self, index: MetricBM25Index):
        """'blood sugar' should match 'Glucose'."""
        results = index.search("blood sugar")
        assert len(results) >= 1
        assert results[0][0] == "Glucose"

    def test_multi_word_query(self, index: MetricBM25Index):
        """Multi-word queries should rank the most relevant metric first."""
        results = index.search("fasting blood glucose")
        assert len(results) >= 1
        assert results[0][0] == "Glucose"

    def test_abbreviations(self, index: MetricBM25Index):
        """Abbreviations should match."""
        results = index.search("hr")
        assert len(results) >= 1
        assert results[0][0] == "Heart Rate"

    def test_top_k_returns_multiple(self, index: MetricBM25Index):
        """top_k > 1 should return multiple results."""
        results = index.search("blood pressure", top_k=3, threshold=0.0)
        assert len(results) >= 2

    def test_threshold_filters_low_scores(self, index: MetricBM25Index):
        """High threshold should filter out weak matches."""
        results = index.search("xyznonexistent", threshold=5.0)
        assert results == []

    def test_empty_query(self, index: MetricBM25Index):
        """Empty query should return empty list."""
        assert index.search("") == []
        assert index.search("   ") == []

    def test_no_match(self, index: MetricBM25Index):
        """Non-matching query should return empty list with reasonable threshold."""
        results = index.search("xyznonexistent", threshold=1.0)
        assert results == []

    def test_scores_are_floats(self, index: MetricBM25Index):
        """Scores should be float values."""
        results = index.search("glucose", threshold=0.0)
        for _, score in results:
            assert isinstance(score, float)

    def test_scores_sorted_descending(self, index: MetricBM25Index):
        """Results should be sorted by score descending."""
        results = index.search("blood", top_k=5, threshold=0.0)
        if len(results) >= 2:
            for i in range(len(results) - 1):
                assert results[i][1] >= results[i + 1][1]

    def test_rebuild_index(self, mapping):
        """Rebuilding index should replace previous data."""
        idx = MetricBM25Index()
        first_mapping = {**mapping, "old metric": "Old Metric"}
        idx.build(first_mapping)
        assert len(idx.search("glucose", threshold=0.0)) >= 1

        # Rebuild without "old metric"
        idx.build(mapping)
        results = idx.search("glucose", threshold=0.0)
        assert len(results) >= 1
        assert results[0][0] == "Glucose"


class TestMetricBM25IndexUninitialized:

    def test_search_without_build_returns_empty(self):
        idx = MetricBM25Index()
        assert idx.search("glucose") == []

    def test_initialized_false_after_init(self):
        idx = MetricBM25Index()
        assert not idx.initialized
