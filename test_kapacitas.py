"""A kapacitas.py tesztjei: validálás, terv, összesítő, export."""

import io
import re
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

from kapacitas import ForecastError, Params, build_plan, load_forecast, summarize, to_csv_bytes, to_xlsx_bytes

SAMPLE = Path(__file__).with_name("pelda_elorejelzes.csv")


def test_sample_matches_readme():
    p = Params()
    plan = build_plan(load_forecast(SAMPLE), p)
    row = plan.set_index("interval").loc["08:00"]
    assert (row.erlang, row.workload_method, row.erlang_method, row.difference, row.rostered) == (7.8, 10, 11, 1, 15)
    s = summarize(plan, p)
    assert (s.total_contacts, s.peak_rostered, s.min_rostered, s.average_rostered, s.peak_gap) == (2000, 47, 12, 32, 15)
    assert s.peak_interval == "10:30"


def test_semicolon_and_optional_columns():
    df = load_forecast("interval;contacts;channel\n08:00;10;telefon\n08:00;5;email\n")
    assert list(df.columns) == ["interval", "contacts", "channel"]
    assert len(df) == 2  # ugyanaz az intervallum más csatornán nem duplikátum


def test_missing_column_message():
    with pytest.raises(ForecastError, match="Hiányzó kötelező oszlop: contacts"):
        load_forecast("interval,calls\n08:00,10\n")


@pytest.mark.parametrize(
    "body, fragment",
    [("08:00,-3", "3. sor: a megkeresésszám nem lehet negatív"),
     ("08:00,abc", "3. sor: a megkeresésszám nem szám"),
     ("08:00,2.5", "3. sor: a megkeresésszám egész szám"),
     (",7", "3. sor: hiányzik az intervallum"),
     ("07:30,4", "3. sor: az intervallum (07:30) többször szerepel")],
)
def test_bad_rows_are_rejected_with_line_number(body, fragment):
    with pytest.raises(ForecastError, match=re.escape(fragment)):
        load_forecast(f"interval,contacts\n07:30,5\n{body}\n")


def test_header_only_is_rejected():
    with pytest.raises(ForecastError, match="nincs adatsor"):
        load_forecast(io.StringIO("interval,contacts\n"))


def test_invalid_params_rejected():
    with pytest.raises(ValueError):
        build_plan(load_forecast(SAMPLE), Params(shrinkage=1.0))


def test_csv_export_has_params_header_and_roundtrips():
    p = Params(aht_minutes=7)
    plan = build_plan(load_forecast(SAMPLE), p)
    data = to_csv_bytes(plan, p, datetime(2026, 12, 1, 9, 0)).decode("utf-8-sig")
    assert data.startswith("# Futtatás időpontja: 2026-12-01 09:00:00")
    assert "# Átlagos kezelési idő (perc): 7" in data
    back = pd.read_csv(io.StringIO(data), comment="#")
    assert back["rostered"].tolist() == plan["rostered"].tolist()


def test_xlsx_export_has_params_and_plan():
    p = Params()
    plan = build_plan(load_forecast(SAMPLE), p)
    sheet = pd.read_excel(io.BytesIO(to_xlsx_bytes(plan, p)), sheet_name="Terv", header=None)
    assert sheet.iloc[0, 0] == "Paraméter"
    assert "Shrinkage" in sheet[0].tolist()
    assert "rostered" in sheet.iloc[len(vars(p)) + 3].tolist()
