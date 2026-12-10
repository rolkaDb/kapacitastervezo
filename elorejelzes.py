"""Előrejelzés historikus adatból, létszámterv rá, és Power BI-ra kész adatmodell.

    python elorejelzes.py                                   # alapértelmezett mintaadattal
    python elorejelzes.py adatok/historikus_forgalom.csv --napok 10 --db adatok/kapacitas.db

Lépések:
    1. historikus CSV -> SQLite (traffic, calendar)
    2. SQL-nézetek: napfaktor, eseményszorzó, napon belüli profil, kiugró napok nélkül
    3. előrejelzés a következő munkanapokra (v_forecast)
    4. létszámterv minden napra mindkét módszerrel (kapacitas.build_plan)
    5. powerbi/kapacitas_adatmodell.xlsx
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

import adatbazis as db
import powerbi
from kapacitas import Params, build_plan, summarize

HERE = Path(__file__).parent
DEFAULT_HISTORY = HERE / "adatok" / "historikus_forgalom.csv"
DEFAULT_OUT = HERE / "powerbi" / "kapacitas_adatmodell.xlsx"


def plan_for_days(fc: pd.DataFrame, p: Params) -> pd.DataFrame:
    """Létszámterv naponként; minden sorban ott a nap „napi átlagra tervezett” létszáma is."""
    parts = []
    for day, g in fc.groupby("date", sort=True):
        plan = build_plan(g[["interval", "contacts"]].reset_index(drop=True), p)
        plan.insert(0, "date", day)
        plan.insert(2, "event", g["event"].iloc[0])
        plan["avg_day_rostered"] = summarize(plan, p).average_rostered
        parts.append(plan)
    return pd.concat(parts, ignore_index=True)


def run(history_csv: Path, days: int, db_path: str, out: Path | None, params: Params | None = None):
    history = pd.read_csv(history_csv)
    conn = db.connect(db_path)
    db.load_history(conn, history)

    fc = db.forecast(conn, days)
    p = params or Params(aht_minutes=round(db.historical_aht(conn), 1))
    plan = plan_for_days(fc, p)

    model = powerbi.build_model(
        history=history,
        history_days=db.view(conn, "v_daily"),
        plan=plan,
        weekday_factor=db.view(conn, "v_weekday_factor"),
        profile=db.view(conn, "v_intraday_profile"),
        uplift=db.view(conn, "v_event_uplift"),
        params=p,
    )
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(powerbi.to_xlsx_bytes(model))
    return conn, plan, model, p


def report(conn, plan: pd.DataFrame, p: Params) -> str:
    wf = db.view(conn, "v_weekday_factor")
    up = db.view(conn, "v_event_uplift")
    names = powerbi.WEEKDAY_NAMES
    lines = ["Heti napfaktor (normál napokból):"]
    lines += [f"  {names[r.weekday]:<10} {r.factor:5.2f}   átlag {r.avg_offered:6.0f} hívás, {r.days} nap"
              for r in wf.itertuples()]
    lines.append("Eseményszorzó:")
    lines += [f"  {powerbi.EVENT_NAMES.get(r.event, r.event):<15} ×{r.uplift:4.2f}   ({r.days} nap)" for r in up.itertuples()]
    excluded = conn.execute("SELECT date FROM v_daily WHERE exception = 1").fetchall()
    lines.append("Kihagyott kiugró napok: " + (", ".join(d for (d,) in excluded) or "nincs"))
    lines.append(f"Átlagos kezelési idő a múltból: {p.aht_minutes} perc")
    lines.append("")
    lines.append("Előrejelzés és létszámterv:")
    lines.append(f"  {'nap':<11} {'esemény':<15} {'hívás':>6} {'csúcs':>6} {'napi átlag':>11} {'hiány a csúcson':>16}")
    for day, g in plan.groupby("date", sort=True):
        ev = powerbi.EVENT_NAMES.get(g["event"].iloc[0], "") if pd.notna(g["event"].iloc[0]) else ""
        peak, avg = int(g["rostered"].max()), int(g["avg_day_rostered"].iloc[0])
        lines.append(f"  {day:<11} {ev:<15} {int(g['contacts'].sum()):>6} {peak:>6} {avg:>11} {peak - avg:>16}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Előrejelzés historikus adatból + létszámterv + Power BI adatmodell.")
    ap.add_argument("history", nargs="?", default=str(DEFAULT_HISTORY), help="historikus forgalom CSV")
    ap.add_argument("--napok", type=int, default=10, help="hány munkanapra jelezzen előre")
    ap.add_argument("--db", default=":memory:", help="SQLite fájl (alapból memóriában)")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="Power BI adatmodell (.xlsx)")
    a = ap.parse_args(argv)
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        conn, plan, _, p = run(Path(a.history), a.napok, a.db, Path(a.out))
    except (FileNotFoundError, ValueError) as exc:
        print(f"Hiba: {exc}", file=sys.stderr)
        return 1
    print(report(conn, plan, p))
    print(f"\nPower BI adatmodell: {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
