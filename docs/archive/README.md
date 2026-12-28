# Archive

Old work, kept unchanged for the record. Nothing in the app or in the reports uses it.

- **`kaggle_live (1).ipynb`** (uploaded 2026-12-07, in Vietnamese): an earlier live model built on the Kaggle "Football Events"
  data: a Dixon-Coles prior and a classifier at fixed minutes, calibrated by Platt scaling. It does not run from this repository.
  It needs `data/archive/events.csv`, `data/df_audit_v2.parquet` and other files that were never added, and it imports
  `dixon_coles_fixed.py` from the repository's root folder. The current live model is fitted by `backend/scripts/fit_and_backtest.py`,
  and the current process is `backend/scripts/ml_process.py`.
