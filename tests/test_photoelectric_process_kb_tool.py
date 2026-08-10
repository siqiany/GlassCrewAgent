import sqlite3

from src.GlassCrewAgent.tools.photoelectric_process_kb_tool import (
    search_photoelectric_process_knowledge,
)


def _make_database(path):
    with sqlite3.connect(path) as connection:
        connection.executescript(
            """
            CREATE TABLE materials (
                material_id TEXT, material_system TEXT, formula_template TEXT, category TEXT,
                spectral_region TEXT, cutoff_text TEXT, growth_route TEXT, device_process TEXT,
                architectures TEXT, substrate TEXT, maturity TEXT, hazard_flag TEXT,
                evidence_level TEXT, raw_json TEXT
            );
            CREATE TABLE evidence (
                evidence_id TEXT, evidence_kind TEXT, title TEXT, doi TEXT,
                publication_year INTEGER, keywords TEXT, content TEXT, source_url TEXT
            );
            INSERT INTO materials VALUES (
                'MAT-001', 'Lead sulfide quantum dots', 'PbS', 'colloidal', 'near infrared',
                '1.5 um', 'colloidal synthesis', 'spin-coated photodiode stack',
                'photodiode', 'ITO glass', 'research', 'lead handling', 'curated',
                '{"source_dois":"10.1000/example"}'
            );
            INSERT INTO evidence VALUES (
                'PROCESS_MENTION-00001', 'process_mention', 'PbS detector processing',
                '10.1000/example', 2025, 'PbS spin coating',
                'The PbS quantum-dot photodiode was prepared by spin coating on ITO glass.',
                'https://doi.org/10.1000/example'
            );
            """
        )


def test_search_returns_material_process_evidence(monkeypatch, tmp_path):
    database = tmp_path / "process_knowledge.sqlite3"
    _make_database(database)
    monkeypatch.setenv("PHOTOELECTRIC_PROCESS_KB_PATH", str(database))

    result = search_photoelectric_process_knowledge.func("PbS photodiode spin coating", 4)

    assert "MAT-001" in result
    assert "spin-coated photodiode stack" in result
    assert "PROCESS_MENTION-00001" in result
    assert "10.1000/example" in result


def test_search_reports_missing_database(monkeypatch, tmp_path):
    monkeypatch.setenv("PHOTOELECTRIC_PROCESS_KB_PATH", str(tmp_path / "missing.sqlite3"))

    result = search_photoelectric_process_knowledge.func("PbS")

    assert "不可用" in result
