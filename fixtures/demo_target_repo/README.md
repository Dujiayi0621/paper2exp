# SPDRL Screen Restoration (target demo repository)

This small, dependency-light repository is the target codebase used by the built-in Paper2Exp demo.
It intentionally ships only an anchor baseline; the structured-prior, candidate-admission and
anchor-guided innovation modules are added by the S6 port stage and reviewed in G2.

```bash
pip install -r requirements.txt
python -m pytest -q
```

The code is a transparent numpy demonstration, not the official implementation of a real paper.

