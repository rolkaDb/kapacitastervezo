"""Az SQL-réteg, az előrejelzés és a Power BI export tesztjei."""

import io

import pandas as pd
import pytest

import adatbazis as db
import historikus
from elorejelzes import run
from kapacitas import Params


@pytest.fixture(scope="module")
def history():
    return pd.DataFrame(historikus.generate(seed=7))


@pytest.fixture(scope="module")
def conn(history):
    c = db.connect()
    db.load_history(c, history)
    return c


def test_load_counts_and_calendar(conn, history):
    (rows,) = conn.execute("SELECT COUNT(*) FROM traffic").fetchone()
    (days,) = conn.execute("SELECT COUNT(*) FROM calendar").fetchone()
    assert rows == len(history)
    assert days == history["date"].nunique()


def test_intraday_profile_sums_to_one_per_weekday(conn):
    prof = db.view(conn, "v_intraday_profile")
    sums = prof.groupby("weekday")["share"].sum()
    assert list(sums.index) == [1, 2, 3, 4, 5]
    assert sums.round(9).eq(1.0).all()


def test_weekday_factor_recovers_pattern(conn):
    wf = db.view(conn, "v_weekday_factor").set_index("weekday")["factor"]
    assert wf.mean() == pytest.approx(1.0)
    assert wf[1] == pytest.approx(1.22, abs=0.05)   # hétfő
    assert wf[5] == pytest.approx(0.81, abs=0.05)   # péntek
    assert wf.idxmax() == 1 and wf.idxmin() == 5


def test_event_uplift_recovers_pattern(conn):
    up = db.view(conn, "v_event_uplift").set_index("event")["uplift"]
    assert up["szamlakikuldes"] == pytest.approx(1.30, abs=0.05)
    assert up["leolvasas"] == pytest.approx(1.15, abs=0.05)


def test_exception_days_do_not_leak_into_forecast(history):
    """Ugyanaz az adat üzemzavaros napokkal és nélkülük: a napi alap nem változhat."""
    clean = history[history["exception"] == 0]
    c1, c2 = db.connect(), db.connect()
    db.load_history(c1, history)
    db.load_history(c2, clean)
    base = "SELECT weekday, avg_offered FROM v_weekday_base ORDER BY weekday"
    assert c1.execute(base).fetchall() == c2.execute(base).fetchall()
    p1, p2 = db.view(c1, "v_intraday_profile"), db.view(c2, "v_intraday_profile")
    pd.testing.assert_frame_equal(p1, p2)


def test_unflagged_outage_would_distort_base(history):
    """Ha a kiugró napot nem jelöljük, beárazódik: ezért kötelező az exception oszlop."""
    unflagged = history.assign(exception=0)
    c1, c2 = db.connect(), db.connect()
    db.load_history(c1, history)
    db.load_history(c2, unflagged)
    q = "SELECT SUM(avg_offered) FROM v_weekday_base"
    assert c2.execute(q).fetchone()[0] > c1.execute(q).fetchone()[0]


def test_forecast_shape_and_ordering(conn):
    fc = db.forecast(conn, days=10)
    assert len(fc) == 10 * len(historikus.INTERVALS)
    daily = fc.groupby("date")["contacts"].sum()
    first_monday, first_friday = daily.index[0], daily.index[4]
    assert pd.Timestamp(first_monday).weekday() == 0
    assert daily[first_monday] > daily[first_friday]
    assert (fc["contacts"] >= 0).all()


def test_forecast_applies_event_uplift(conn):
    fc = db.forecast(conn, days=10)
    daily = fc.groupby(["date", "event"], dropna=False)["contacts"].sum().reset_index()
    billing = daily[daily["event"] == "szamlakikuldes"]
    assert not billing.empty
    for _, row in billing.iterrows():
        same_weekday = daily[(pd.to_datetime(daily["date"]).dt.weekday == pd.Timestamp(row["date"]).weekday())
                             & daily["event"].isna()]
        assert row["contacts"] > same_weekday["contacts"].max() * 1.2


def test_historical_aht_excludes_outages(conn):
    assert db.historical_aht(conn) == pytest.approx(6.0, abs=0.05)


def test_view_rejects_unknown_names(conn):
    with pytest.raises(ValueError):
        db.view(conn, "traffic; DROP TABLE traffic")


def test_pipeline_builds_power_bi_model(tmp_path, history):
    src = tmp_path / "hist.csv"
    history.to_csv(src, index=False)
    out = tmp_path / "model.xlsx"
    _, plan, model, p = run(src, days=5, db_path=":memory:", out=out)

    sheets = pd.read_excel(out, sheet_name=None)
    assert set(sheets) == {"dim_date", "dim_interval", "fact_traffic", "fact_plan",
                           "weekday_factor", "intraday_profile", "event_uplift", "parameters"}
    fp = sheets["fact_plan"]
    assert len(fp) == 5 * len(historikus.INTERVALS)
    assert {"rostered", "erlang_method", "workload_method", "avg_day_rostered"} <= set(fp.columns)
    # minden tény- és tervnap szerepel a naptárban (a kapcsolatokhoz kell)
    dates = set(pd.to_datetime(sheets["dim_date"]["date"]).dt.date)
    assert set(pd.to_datetime(fp["date"]).dt.date) <= dates
    assert set(pd.to_datetime(sheets["fact_traffic"]["date"]).dt.date) <= dates
    assert "hourly_cost_huf" in set(sheets["parameters"]["name"])
    assert p.aht_minutes == pytest.approx(6.0, abs=0.1)
