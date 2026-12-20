"""Один снимок событий для Prometheus. В метках только фиксированные значения."""
from bisect import bisect_left
from collections import Counter, defaultdict
from contextlib import closing
from itertools import accumulate
import sqlite3

from .metrics import database

BUCKETS = (0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 15, 30, 60, 120)
GENERATIONS = {"translation", "news", "rules", "compare", "strategy", "telemetry", "ghost"}
TOOLS = {
    "find_final_race", "filter_results", "compare_drivers", "compare_laps", "search_rules",
    "save_comparison", "update_comparison",
}
OPERATIONS = {"model": GENERATIONS | {"assistant", "observer"}, "tool": TOOLS,
              "cache": GENERATIONS, "joined": GENERATIONS}


def render():
    # Базовое значение 0 позволяет increase() увидеть первый вызов новой операции.
    groups = defaultdict(Counter, {(kind, op): Counter() for kind, ops in OPERATIONS.items() for op in ops})
    buckets = defaultdict(lambda: [0] * (len(BUCKETS) + 1))
    try:
        with closing(sqlite3.connect(database().resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            for kind, op, ms, error, attempt, incoming, outgoing in db.execute(
                "SELECT kind,operation,duration_ms,error,attempt,input_tokens,output_tokens FROM events"
            ):
                key = (kind if kind in OPERATIONS else "other",
                       op if op in OPERATIONS.get(kind, ()) else "other")
                row = groups[key]
                row["events"] += 1
                row["errors"] += error is not None
                row["input"] += incoming or 0
                row["output"] += outgoing or 0
                row["retries"] += (attempt or 0) > 1
                if ms is not None:
                    row["count"] += 1
                    row["seconds"] += ms / 1000
                    buckets[key][bisect_left(BUCKETS, ms / 1000)] += 1
    except (OSError, sqlite3.Error):
        return "f1_metrics_available 0\n"

    lines = ["# TYPE f1_metrics_available gauge", "f1_metrics_available 1"]
    for metric in ("events", "errors", "tokens", "retries"):
        lines.append(f"# TYPE f1_{metric}_total counter")
        for (kind, op), row in sorted(groups.items()):
            if metric in ("events", "errors"):
                lines.append(f'f1_{metric}_total{{kind="{kind}",operation="{op}"}} {row[metric]}')
            elif kind == "model":
                if metric == "tokens":
                    for direction in ("input", "output"):
                        lines.append(f'f1_tokens_total{{direction="{direction}",operation="{op}"}} {row[direction]}')
                else:
                    lines.append(f'f1_retries_total{{operation="{op}"}} {row["retries"]}')
    lines.append("# TYPE f1_duration_seconds histogram")
    for (kind, op), row in sorted(groups.items()):
        labels = f'kind="{kind}",operation="{op}"'
        for le, count in zip((*BUCKETS, "+Inf"), accumulate(buckets[kind, op])):
            lines.append(f'f1_duration_seconds_bucket{{{labels},le="{le}"}} {count}')
        lines.append(f'f1_duration_seconds_sum{{{labels}}} {row["seconds"]:.6f}')
        lines.append(f'f1_duration_seconds_count{{{labels}}} {row["count"]}')
    return "\n".join(lines) + "\n"
