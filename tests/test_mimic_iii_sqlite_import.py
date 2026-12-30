"""Unit tests for MIMIC-III SQLite CSV discovery helpers."""

import gzip
import importlib.util
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path


def _load_import_module():
    path = (
        Path(__file__).resolve().parents[1]
        / "mimic-iii"
        / "buildmimic"
        / "sqlite"
        / "import.py"
    )
    spec = importlib.util.spec_from_file_location("mimic_iii_sqlite_import", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    # Avoid executing the __main__ import path; load definitions only.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_table_name_from_csv_literal_suffix():
    mod = _load_import_module()
    assert mod._table_name_from_csv("ADMISSIONS.csv") == "admissions"
    assert mod._table_name_from_csv("ADMISSIONS.csv.gz") == "admissions"
    # Literal suffix: do not strip trailing characters that happen to match
    # letters inside ".csv" (historical str.strip bug class).
    assert mod._table_name_from_csv("notacsvfile.csv") == "notacsvfile"


def test_data_files_prefer_csv_gz_over_plain_csv():
    mod = _load_import_module()
    mapping = mod._data_files_by_table(
        csv_paths=["ADMISSIONS.csv", "PATIENTS.csv"],
        csv_gz_paths=["ADMISSIONS.csv.gz"],
    )
    assert mapping["admissions"] == "ADMISSIONS.csv.gz"
    assert mapping["patients"] == "PATIENTS.csv"


def test_data_files_include_plain_csv_only_tables():
    mod = _load_import_module()
    mapping = mod._data_files_by_table(
        csv_paths=["CHARTEVENTS.csv"],
        csv_gz_paths=[],
    )
    assert mapping == {"chartevents": "CHARTEVENTS.csv"}


def _sqlite_dir():
    return (
        Path(__file__).resolve().parents[1]
        / "mimic-iii"
        / "buildmimic"
        / "sqlite"
    )


def _write_plain(path, label):
    path.write_text("ROW_ID,LABEL\n1,{}\n".format(label), encoding="utf-8")


def _write_gzip(path, label):
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        handle.write("ROW_ID,LABEL\n1,{}\n".format(label))


def _run_import_sh(workdir):
    script = workdir / "import.sh"
    shutil.copy(_sqlite_dir() / "import.sh", script)
    script.chmod(0o755)
    subprocess.run(["sh", str(script)], cwd=workdir, check=True)
    db = sqlite3.connect(workdir / "mimic3.db")
    try:
        rows = [
        (str(row_id), label)
        for row_id, label in db.execute("SELECT ROW_ID, LABEL FROM admissions")
    ]
    finally:
        db.close()
    return rows


def test_import_sh_plain_csv_only(tmp_path):
    _write_plain(tmp_path / "ADMISSIONS.csv", "plain")
    rows = _run_import_sh(tmp_path)
    assert rows == [("1", "plain")]


def test_import_sh_gzip_only(tmp_path):
    _write_gzip(tmp_path / "ADMISSIONS.csv.gz", "gzip")
    rows = _run_import_sh(tmp_path)
    assert rows == [("1", "gzip")]


def test_import_sh_prefers_gzip_when_both_exist(tmp_path):
    _write_plain(tmp_path / "ADMISSIONS.csv", "plain")
    _write_gzip(tmp_path / "ADMISSIONS.csv.gz", "gzip")
    rows = _run_import_sh(tmp_path)
    assert rows == [("1", "gzip")]
