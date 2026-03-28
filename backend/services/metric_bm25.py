"""
Metric BM25 Index

BM25-based retrieval for normalizing DrHyper node names to database metric names.
Uses the NODE_TO_METRIC_MAPPING keys as the corpus, with optional extra metrics
from the database.

Pure CPU, no GPU required. Index is built once and reused.
"""

from rank_bm25 import BM25Okapi


class MetricBM25Index:
    """BM25 index over metric name variants for fuzzy matching."""

    def __init__(self):
        self._bm25: BM25Okapi | None = None
        self._values: list[str] = []
        self._initialized = False

    @property
    def initialized(self) -> bool:
        return self._initialized

    def build(
        self,
        mapping: dict[str, str],
        extra_metrics: list[str] | None = None,
    ) -> None:
        """
        Build the BM25 index from a metric name mapping.

        Args:
            mapping: Dict of variant_name -> canonical_metric_name
                (e.g. {"systolic blood pressure": "Systolic BP"})
            extra_metrics: Additional canonical metric names from DB
                (e.g. ["Systolic BP", "Heart Rate"])
        """
        keys: list[str] = []
        values: list[str] = []

        for key, value in mapping.items():
            keys.append(key.lower())
            values.append(value)

        if extra_metrics:
            for metric in extra_metrics:
                metric_lower = metric.lower()
                if metric_lower not in keys:
                    keys.append(metric_lower)
                    values.append(metric)

        tokenized_corpus = [k.split() for k in keys]
        self._bm25 = BM25Okapi(tokenized_corpus)
        self._values = values
        self._initialized = True

    def search(
        self,
        query: str,
        top_k: int = 1,
        threshold: float = 1.0,
    ) -> list[tuple[str, float]]:
        """
        Search for the best matching metric name.

        Args:
            query: The node name to match (e.g. "systolic bp reading")
            top_k: Number of results to return
            threshold: Minimum BM25 score to include

        Returns:
            List of (metric_name, score) tuples, sorted by score descending.
            Empty list if no match exceeds threshold.
        """
        if not self._initialized or not query.strip():
            return []

        tokenized_query = query.lower().split()
        scores = self._bm25.get_scores(tokenized_query)

        # Get top-k indices sorted by score descending
        top_indices = sorted(
            range(len(scores)),
            key=lambda i: scores[i],
            reverse=True,
        )[:top_k]

        results = []
        for idx in top_indices:
            if scores[idx] >= threshold:
                results.append((self._values[idx], float(scores[idx])))

        return results
