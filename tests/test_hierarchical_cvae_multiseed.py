from pathlib import Path

import pandas as pd

from model.run_hierarchical_cvae_multiseed import (
    REQUIRED_ARTIFACTS,
    aggregate_seed_summaries,
    model_is_complete,
    rebuild_seed_summary,
    seed_is_complete,
)


def test_aggregate_seed_summaries_uses_training_seed_as_unit():
    frames = [
        pd.DataFrame({"model": ["unified"], "seed": [seed], "n_test": [100],
                      "composition_rmse": [value], "presence_f1": [0.8 + value]})
        for seed, value in [(11, 0.01), (22, 0.02), (33, 0.03)]
    ]
    runs, summary = aggregate_seed_summaries(frames)
    row = summary.query("model == 'unified' and metric == 'composition_rmse'").iloc[0]
    assert len(runs) == 3
    assert row["n_seeds"] == 3
    assert abs(row["mean"] - 0.02) < 1e-12
    assert row["sd"] > 0
    assert row["ci_low"] < row["mean"] < row["ci_high"]
    assert "n_test" not in set(summary["metric"])


def test_seed_completion_requires_every_model_artifact(tmp_path: Path):
    models = ["oxide", "unified"]
    rows = []
    for model in models:
        model_dir = tmp_path / model
        model_dir.mkdir()
        for artifact in REQUIRED_ARTIFACTS:
            (model_dir / artifact).touch()
        (model_dir / "summary.json").write_text(
            '{"model": "' + model + '", "seed": 11}', encoding="utf-8"
        )
        rows.append({"model": model, "seed": 11})
    pd.DataFrame(rows).to_csv(tmp_path / "all_model_summary.csv", index=False)
    assert seed_is_complete(tmp_path, models)
    (tmp_path / "unified" / "model.pt").unlink()
    assert not seed_is_complete(tmp_path, models)


def test_rebuild_seed_summary_supports_model_level_resume(tmp_path: Path):
    models = ["oxide", "unified"]
    for model in models:
        model_dir = tmp_path / model
        model_dir.mkdir()
        for artifact in REQUIRED_ARTIFACTS:
            (model_dir / artifact).touch()
        (model_dir / "summary.json").write_text(
            '{"model": "' + model + '", "seed": 22, "composition_rmse": 0.01}',
            encoding="utf-8",
        )
        assert model_is_complete(tmp_path, model)
    frame = rebuild_seed_summary(tmp_path, models)
    assert set(frame["model"]) == set(models)
    assert seed_is_complete(tmp_path, models)
