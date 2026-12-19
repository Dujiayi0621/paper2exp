"""Deterministic, transparent synthetic lab used to demonstrate the full Paper2Exp pipeline.

This is deliberately a *synthetic* benchmark, not a reproduction of any specific real paper.
It exercises parsing, alignment, patch review, matrix scheduling, metric aggregation, statistical
testing and report generation with real computation and real files.
"""

from .benchmark import (  # noqa: F401
    DATASETS,
    METRICS,
    SEEDS,
    VARIANTS,
    paper_table_claims,
    run_baseline,
    run_experiment,
)

__version__ = "0.3.0"
