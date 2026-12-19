import numpy as np

from models import AnchorRestorer, restore_baseline


def test_anchor_restorer_shape():
    x = np.zeros((2, 3, 8, 8), dtype=np.float32)
    anchor = np.ones((2, 3, 8, 8), dtype=np.float32)
    out = AnchorRestorer().restore(x, anchor)
    assert out.shape == x.shape
    assert out.dtype == np.float32


def test_baseline_is_clipped():
    x = np.full((1, 1, 4, 4), 2.0, dtype=np.float32)
    anchor = np.full((1, 1, 4, 4), 2.0, dtype=np.float32)
    out = restore_baseline(x, anchor)
    assert float(out.max()) <= 1.0

