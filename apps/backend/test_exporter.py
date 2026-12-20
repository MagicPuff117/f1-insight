import os
import unittest
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch

from . import exporter, metrics


class Exporter(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, F1_STATE_DIR=self.enterContext(TemporaryDirectory())))

    def test_missing(self):
        self.assertIn("f1_metrics_available 0", exporter.render())
        self.assertFalse(metrics.database().exists())

    def test_real_labels_and_cumulative_histogram(self):
        metrics.record("private", "assistant", "mock", monotonic(), usage={"prompt_tokens": 9})
        metrics.record("private", "assistant", "mock", monotonic()-2, attempt=2, error="timeout")
        metrics.record("private", "compare", "mock", monotonic(), kind="cache")
        metrics.record("private", "compare_laps", None, monotonic(), kind="tool")
        for op in ("private1", "private2"):
            metrics.record("private", op, None, monotonic(), kind="tool")
        out = exporter.render()
        self.assertNotIn("private", out)
        self.assertIn('f1_events_total{kind="tool",operation="other"} 2', out)
        self.assertIn('f1_events_total{kind="tool",operation="compare_laps"} 1', out)
        self.assertIn('f1_events_total{kind="cache",operation="compare"} 1', out)
        self.assertIn('f1_events_total{kind="model",operation="compare"} 0', out)
        self.assertIn('f1_retries_total{operation="assistant"} 1', out)
        self.assertIn('f1_tokens_total{direction="input",operation="assistant"} 9', out)
        for le, n in [("1", 1), ("5", 2), ("+Inf", 2)]:
            self.assertIn('f1_duration_seconds_bucket{kind="model",operation="assistant",le="'+le+'"} '+str(n), out)
        labels = [line.split()[0] for line in out.splitlines() if not line.startswith("#")]
        self.assertEqual(len(labels), len(set(labels)))
