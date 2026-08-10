"""Batch GlassNet/VITRIFY worker with a small JSON file interface.

This file is intentionally dependency-isolated so it can run in a dedicated
Python 3.11 environment even when CVAE training uses another Python version.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd


PROPERTIES = ["RefractiveIndex", "AbbeNum", "MeanDispersion"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    payload = json.loads(args.input.read_text(encoding="utf-8"))
    recipes = payload["recipes"]
    frame = pd.DataFrame(recipes).fillna(0.0)

    from glasspy.predict import GlassNet
    try:
        from glasspy.predict import VITRIFY
    except ImportError:
        VITRIFY = None

    glassnet = GlassNet()
    predicted = glassnet.predict(frame)[PROPERTIES]
    # GlassNet trains log-marked targets in log10 space and returns that space
    # from predict().  Our CVAE condition uses absolute nF-nC.
    predicted["MeanDispersion"] = 10.0 ** predicted["MeanDispersion"]
    vitrify_notice = None
    try:
        if VITRIFY is None:
            raise RuntimeError("VITRIFY is unavailable in this GlassPy version")
        vitrify = VITRIFY()
        glass_probability = np.asarray(
            vitrify.predict_proba_glass(frame)
        ).reshape(-1)
    # VITRIFY 0.6 may fetch a separate ONNX asset on first use.  GlassNet is
    # still a valid public forward backend if that optional download is offline.
    except Exception as error:
        glass_probability = np.full(len(frame), np.nan)
        vitrify_notice = str(error)
    result = {
        "backend": (
            "GlassPy GlassNet + VITRIFY"
            if vitrify_notice is None else "GlassPy GlassNet"
        ),
        "properties": predicted.to_dict(orient="records"),
        "glass_probability": glass_probability.astype(float).tolist(),
        "vitrify_notice": vitrify_notice,
    }
    args.output.write_text(
        json.dumps(result, ensure_ascii=False), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
