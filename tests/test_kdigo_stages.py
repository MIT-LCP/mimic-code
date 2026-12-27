"""Run the MIMIC-IV KDIGO urine output staging on synthetic stays in DuckDB."""
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from mimic_utils.transpile import transpile_query

duckdb = pytest.importorskip("duckdb")

ORGANFAILURE_DIR = (
    Path(__file__).resolve().parent.parent / "mimic-iv" / "concepts" / "organfailure"
)
INTIME = datetime(2150, 1, 1)
WEIGHT_KG = 80


def stage_urine_output(readings, weight=WEIGHT_KG):
    """Stage one stay from (hours since ICU admission, mL) pairs.

    Returns {hour: (aki_stage_uo, aki_stage)}.
    """
    con = duckdb.connect()
    con.execute("""
        CREATE SCHEMA mimiciv_icu;
        CREATE SCHEMA mimiciv_derived;
        CREATE TABLE mimiciv_icu.icustays
            (subject_id INT, hadm_id INT, stay_id INT, intime TIMESTAMP);
        CREATE TABLE mimiciv_derived.urine_output
            (stay_id INT, charttime TIMESTAMP, urineoutput DOUBLE);
        CREATE TABLE mimiciv_derived.weight_durations
            (stay_id INT, starttime TIMESTAMP, endtime TIMESTAMP, weight DOUBLE);
        CREATE TABLE mimiciv_derived.kdigo_creatinine
            (stay_id INT, charttime TIMESTAMP, creat DOUBLE
            , creat_low_past_48hr DOUBLE, creat_low_past_7day DOUBLE);
        CREATE TABLE mimiciv_derived.crrt
            (stay_id INT, charttime TIMESTAMP, crrt_mode VARCHAR);
    """)
    con.execute("INSERT INTO mimiciv_icu.icustays VALUES (1, 1, 1, ?)", [INTIME])
    if weight is not None:
        con.execute(
            "INSERT INTO mimiciv_derived.weight_durations VALUES (1, ?, ?, ?)",
            [INTIME, INTIME + timedelta(days=30), weight],
        )
    for hour, volume in readings:
        con.execute(
            "INSERT INTO mimiciv_derived.urine_output VALUES (1, ?, ?)",
            [INTIME + timedelta(hours=hour), volume],
        )
    for concept in ("kdigo_uo", "kdigo_stages"):
        query = (ORGANFAILURE_DIR / f"{concept}.sql").read_text(encoding="utf-8")
        query = transpile_query(query, "bigquery", "duckdb").rstrip().rstrip(";")
        con.execute(f"CREATE TABLE mimiciv_derived.{concept} AS {query}")
    rows = con.execute(
        "SELECT charttime, aki_stage_uo, aki_stage FROM mimiciv_derived.kdigo_stages"
    ).fetchall()
    return {(t - INTIME) / timedelta(hours=1): (uo, aki) for t, uo, aki in rows}


@pytest.mark.parametrize("interval", [1, 2, 4, 6, 8, 12, 24])
@pytest.mark.parametrize("ml_per_hour, stage", [
    (0, 3),    # anuria for >= 12 hours
    (15, 3),   # 0.19 mL/kg/h for >= 24 hours
    (30, 2),   # 0.38 mL/kg/h for >= 12 hours
    (100, 0),  # 1.25 mL/kg/h
])
def test_stage_does_not_depend_on_charting_interval(ml_per_hour, stage, interval):
    readings = [(h, ml_per_hour * interval) for h in range(interval, 73, interval)]
    assert stage_urine_output(readings)[72] == (stage, stage)


def test_long_gap_after_hourly_charting():
    readings = [(h, 100) for h in range(1, 25)] + [(36, 180)]
    # 280 mL over 13 hours is 0.27 mL/kg/h, but not yet for 24 hours
    assert stage_urine_output(readings)[36] == (2, 2)


def test_stage_1_is_unchanged():
    # below 0.5 mL/kg/h for 6 hours, but not for 12
    readings = [(h, 100) for h in range(1, 19)] + [(h, 20) for h in range(19, 26)]
    assert stage_urine_output(readings)[25] == (1, 1)


def test_no_stage_with_less_than_6_hours_of_charting():
    assert stage_urine_output([(8, 0), (10, 0)])[10] == (None, 0)


def test_no_stage_without_a_weight():
    readings = [(h, 0) for h in range(12, 73, 12)]
    assert stage_urine_output(readings, weight=None)[72] == (None, 0)
