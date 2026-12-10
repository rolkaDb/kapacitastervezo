"""SQLite adatbázis a historikus forgalomhoz, és az SQL-alapú előrejelzés.

A számítás az `sql/schema.sql` nézeteiben van; ez a modul tölti be az adatot
és olvassa ki az eredményt.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from historikus import event_for, workdays

SCHEMA = Path(__file__).with_name("sql") / "schema.sql"
HISTORY_COLUMNS = ["date", "interval", "channel", "offered", "handled", "aht_actual", "exception"]


def connect(path: str | Path = ":memory:") -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    return conn


def load_history(conn: sqlite3.Connection, history: pd.DataFrame) -> int:
    """Historikus forgalom betöltése. A meglévő napokat felülírja."""
    missing = [c for c in HISTORY_COLUMNS if c not in history.columns]
    if missing:
        raise ValueError(f"Hiányzó oszlop a historikus adatban: {', '.join(missing)}")
    df = history[HISTORY_COLUMNS].copy()
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    df["exception"] = df["exception"].astype(int)
    rows = df.itertuples(index=False, name=None)
    with conn:
        conn.executemany(
            "INSERT OR REPLACE INTO traffic (date, interval, channel, offered, handled, aht_actual, exception) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    fill_calendar(conn, date.fromisoformat(df["date"].min()), date.fromisoformat(df["date"].max()))
    return len(df)


def fill_calendar(conn: sqlite3.Connection, start: date, end: date) -> None:
    """Munkanapok a naptárba, a naptárhoz kötött eseménnyel."""
    with conn:
        conn.executemany(
            "INSERT OR REPLACE INTO calendar (date, event) VALUES (?, ?)",
            [(d.isoformat(), event_for(d)) for d in workdays(start, end)])


def last_history_date(conn: sqlite3.Connection) -> date:
    (value,) = conn.execute("SELECT MAX(date) FROM traffic").fetchone()
    if value is None:
        raise ValueError("Az adatbázisban nincs historikus adat.")
    return date.fromisoformat(value)


def next_workdays(after: date, count: int) -> list[date]:
    days, d = [], after
    while len(days) < count:
        d += timedelta(days=1)
        if d.weekday() < 5:
            days.append(d)
    return days


def forecast(conn: sqlite3.Connection, days: int = 10) -> pd.DataFrame:
    """Előrejelzés a historikus adat utáni `days` munkanapra, félórás bontásban."""
    horizon = next_workdays(last_history_date(conn), days)
    fill_calendar(conn, horizon[0], horizon[-1])
    return pd.read_sql_query(
        "SELECT date, interval, event, contacts FROM v_forecast "
        "WHERE date BETWEEN ? AND ? ORDER BY date, interval",
        conn, params=(horizon[0].isoformat(), horizon[-1].isoformat()))


def view(conn: sqlite3.Connection, name: str) -> pd.DataFrame:
    allowed = {"v_daily", "v_weekday_factor", "v_event_uplift", "v_intraday_profile", "v_aht_by_interval"}
    if name not in allowed:
        raise ValueError(f"Ismeretlen nézet: {name}")
    return pd.read_sql_query(f"SELECT * FROM {name}", conn)


def historical_aht(conn: sqlite3.Connection) -> float:
    """A kiugró napok nélküli, kezelt hívásokkal súlyozott átlagos kezelési idő (perc)."""
    (value,) = conn.execute(
        "SELECT SUM(aht_actual * handled) / SUM(handled) FROM traffic WHERE exception = 0").fetchone()
    return float(value)
