import numpy as np
import pytest

from models.innovation import DEFAULTS, restore


def test_hyperparameters_match_paper():
    assert DEFAULTS["rho"] == pytest.approx(0.91)
    assert DEFAULTS["window"] == 5
    assert DEFAULTS["lambda"] == pytest.approx(0.2)


def test_output_shape_and_dtype():
    x = np.zeros((2, 3, 16, 16), dtype=np.float32)
    anchor = np.ones((2, 3, 16, 16), dtype=np.float32)
    out = restore(x, anchor)
    assert out.shape == x.shape
    assert out.dtype == np.float32


def test_numeric_alignment_with_reference():
    x = (np.arange(25, dtype=np.float32).reshape(1, 1, 5, 5) / 25.0)
    anchor = np.flip(x, axis=3).copy()
    expected = np.array(
        [
            -0.08736, -0.06192, -0.02920, 0.00352, 0.02896,
            0.18544, 0.21088, 0.24360, 0.27632, 0.30176,
            0.42184, 0.44728, 0.48000, 0.51272, 0.53816,
            0.65824, 0.68368, 0.71640, 0.74912, 0.77456,
            0.93104, 0.95648, 0.98920, 1.02192, 1.04736,
        ],
        dtype=np.float32,
    ).reshape(1, 1, 5, 5)
    out = restore(x, anchor)
    assert float(np.max(np.abs(out - expected))) < 1e-4

