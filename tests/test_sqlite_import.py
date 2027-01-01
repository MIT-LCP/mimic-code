import gzip
import runpy
import sqlite3
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "mimic-iv" / "buildmimic" / "sqlite" / "import.py"


@pytest.fixture
def importer(tmp_path, monkeypatch):
    module = runpy.run_path(str(SCRIPT))
    main = module["main"]
    data = tmp_path / "data"
    data.mkdir()
    for table in module["_MIMIC_TABLES"]:
        (data / f"{table}.csv").write_text("id\n1\n")
    output = tmp_path / "output"
    output.mkdir()
    monkeypatch.chdir(output)
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--data_dir", str(data)])
    return main, data, output / "mimic4.db"


def test_import_single_copy(importer):
    main, data, db = importer
    other = data / "other"
    other.mkdir()
    (data / "extra.csv").write_text("id\n1\n")
    (other / "extra.csv").write_text("id\n1\n")

    main()

    with sqlite3.connect(db) as connection:
        assert connection.execute("SELECT COUNT(*) FROM chartevents").fetchone()[0] == 1


@pytest.mark.parametrize("chunked", [False, True])
@pytest.mark.parametrize("existing_db", [False, True])
def test_duplicate_table_rejected(importer, monkeypatch, capsys, chunked, existing_db):
    main, data, db = importer
    other = data / "second-extract"
    other.mkdir()
    with gzip.open(other / "chartevents.csv.gz", "wt") as f:
        f.write("id\n1\n")
    if chunked:
        monkeypatch.setitem(main.__globals__, "THRESHOLD_SIZE", 0)
    if existing_db:
        db.write_bytes(b"existing database")
        monkeypatch.setattr(sys, "argv", sys.argv + ["--overwrite"])

    with pytest.raises(SystemExit) as exc:
        main()

    assert exc.value.code == 1
    output = capsys.readouterr().out
    assert "Multiple files found for table chartevents" in output
    assert "chartevents.csv.gz" in output
    if existing_db:
        assert db.read_bytes() == b"existing database"
    else:
        assert not db.exists()
