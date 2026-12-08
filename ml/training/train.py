"""SageMaker training entry point: a thin wrapper around ml.run (no model logic here).

SageMaker mounts the input channels and hyperparameters under /opt/ml and uploads what
the job writes to /opt/ml/model. Expected channels (File mode):
  curated : one CURATED root (the directory that contains runs/<curated_run_id>/)
  labels  : the synthetic RAW objects with their labels.csv (evaluation only)
Hyperparameters: curated_run_id (required), cutoff (YYYY-MM-DD, optional), seed (optional).

The run directory written to /opt/ml/model/runs/<run id>/ is the same as the local one:
copy it under the API's FINOPS_ML_ROOT to serve it. NOT RUN ON SAGEMAKER (gate G04).
"""

import json
import os
import sys
import traceback
from datetime import date
from pathlib import Path


def main(environment=os.environ) -> int:
    base = Path(environment.get("SM_BASE_DIR", "/opt/ml"))
    try:
        # SageMaker passes every hyperparameter as a string.
        raw = json.loads((base / "input/config/hyperparameters.json").read_text(encoding="utf-8"))
        cutoff = date.fromisoformat(raw["cutoff"]) if raw.get("cutoff") else None
        from ml.run import run

        summary = run(base / "input/data/curated", raw["curated_run_id"],
                      base / "input/data/labels", base / "model", cutoff,
                      int(raw.get("seed", 42)))  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - SageMaker reads the reason from this file
        (base / "output").mkdir(parents=True, exist_ok=True)
        (base / "output/failure").write_text(
            f"{type(exc).__name__}: {exc}"[:1024], encoding="utf-8"
        )
        traceback.print_exc()
        return 1
    keys = ("run_id", "replay", "label", "selection", "forecast", "interval_coverage")
    print(json.dumps({key: summary[key] for key in keys}, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
