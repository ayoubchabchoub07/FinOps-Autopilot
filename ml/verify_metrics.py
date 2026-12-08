"""Independent recomputation of forecast metrics from predictions.csv (stdlib only).

Deliberately shares no code with ml.metrics: compares its own numbers with metrics.json.
Usage: python -m ml.verify_metrics <run directory>
"""

import csv
import json
import math
import sys
from pathlib import Path

TOLERANCE = 1e-6


def recompute(path: Path) -> dict:
    groups = {}
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["actual"] in ("", "nan", "NaN"):
                continue
            actual, predicted = float(row["actual"]), float(row["predicted"])
            groups.setdefault((row["model"], row["split"]), []).append((actual, predicted))
    result = {}
    for (model, split), pairs in groups.items():
        absolute = [abs(a - p) for a, p in pairs]
        total = sum(abs(a) for a, _ in pairs)
        nonzero = [abs(a - p) / abs(a) for a, p in pairs if a != 0]
        result.setdefault(model, {})[split] = {
            "n": len(pairs),
            "mae": sum(absolute) / len(pairs),
            "rmse": math.sqrt(sum(e * e for e in absolute) / len(pairs)),
            "mape": sum(nonzero) / len(nonzero) if nonzero else None,
            "wape": sum(absolute) / total if total else None,
        }
    return result


def compare(directory: Path) -> list[str]:
    recomputed = recompute(directory / "predictions.csv")
    stored = json.loads((directory / "metrics.json").read_text(encoding="utf-8"))["scores"]
    differences = []
    if set(recomputed) != set(stored):
        differences.append("model sets differ")
    for model, splits in recomputed.items():
        for split, values in splits.items():
            reference = stored.get(model, {}).get(split, {}).get("global")
            if reference is None:
                differences.append(f"{model}/{split}: missing in metrics.json")
                continue
            for key, value in values.items():
                other = reference[key]
                same = other == value if None in (value, other) else abs(value - other) <= TOLERANCE
                if not same:
                    differences.append(f"{model}/{split}/{key}: {value} != {other}")
    return differences


def main():
    differences = compare(Path(sys.argv[1]))
    print(json.dumps({"status": "FAIL" if differences else "PASS", "differences": differences,
                      "tolerance": TOLERANCE}))  # fmt: skip
    raise SystemExit(1 if differences else 0)


if __name__ == "__main__":
    main()
