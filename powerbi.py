"""Power BI-ra kész adatmodell (csillagséma) egyetlen XLSX-ben.

Lapok:
    dim_date           naptár: év, hónap, hét, nap neve, esemény, kiugró nap, tény/előrejelzés
    dim_interval       félórák: óra, napszak
    fact_traffic       historikus forgalom félóránként
    fact_plan          előrejelzés és létszámterv félóránként, mindkét módszerrel
    weekday_factor     heti napfaktor (SQL-nézetből)
    intraday_profile   napon belüli profil (SQL-nézetből)
    event_uplift       eseményszorzók (SQL-nézetből)
    parameters         a számítás paraméterei, a feltételezett órabérrel együtt

XLSX, nem CSV: így a Power BI a számokat a gép nyelvi beállításától
függetlenül helyesen olvassa (tizedespont vs. tizedesvessző).
"""

from __future__ import annotations

import io
from dataclasses import asdict

import pandas as pd

from kapacitas import Params

WEEKDAY_NAMES = {0: "vasárnap", 1: "hétfő", 2: "kedd", 3: "szerda", 4: "csütörtök", 5: "péntek", 6: "szombat"}
EVENT_NAMES = {"szamlakikuldes": "számlakiküldés", "leolvasas": "leolvasás"}

# Feltételezés, nem adat: egy beosztott óra teljes munkáltatói költsége.
DEFAULT_HOURLY_COST_HUF = 4500


def dim_date(history_days: pd.DataFrame, plan: pd.DataFrame) -> pd.DataFrame:
    hist = history_days[["date", "event", "exception"]].assign(kind="tény")
    fut = plan[["date", "event"]].drop_duplicates().assign(exception=0, kind="előrejelzés")
    d = pd.concat([hist, fut], ignore_index=True).drop_duplicates("date", keep="last")
    dt = pd.to_datetime(d["date"])
    return pd.DataFrame({
        "date": dt.dt.date,
        "year": dt.dt.year,
        "month": dt.dt.month,
        "iso_week": dt.dt.isocalendar().week.astype(int),
        "weekday_no": dt.dt.weekday + 1,                       # hétfő = 1, rendezéshez
        "weekday_name": [WEEKDAY_NAMES[(x + 1) % 7] for x in dt.dt.weekday],
        "event": d["event"].map(EVENT_NAMES).fillna("nincs"),
        "exception": d["exception"].astype(bool),
        "kind": d["kind"],
    }).sort_values("date").reset_index(drop=True)


def dim_interval(intervals) -> pd.DataFrame:
    iv = sorted(set(intervals))
    hours = [int(x[:2]) for x in iv]
    return pd.DataFrame({
        "interval": iv,
        "hour": hours,
        "daypart": ["délelőtt" if h < 12 else "délután" for h in hours],
        "sort": range(len(iv)),
    })


def build_model(history: pd.DataFrame, history_days: pd.DataFrame, plan: pd.DataFrame,
                weekday_factor: pd.DataFrame, profile: pd.DataFrame, uplift: pd.DataFrame,
                params: Params, hourly_cost: float = DEFAULT_HOURLY_COST_HUF) -> dict[str, pd.DataFrame]:
    fact_plan = plan.copy()
    fact_plan["date"] = pd.to_datetime(fact_plan["date"]).dt.date
    fact_plan["event"] = fact_plan["event"].map(EVENT_NAMES).fillna("nincs")
    fact_traffic = history.copy()
    fact_traffic["date"] = pd.to_datetime(fact_traffic["date"]).dt.date
    fact_traffic["exception"] = fact_traffic["exception"].astype(bool)

    param_rows = [(Params.LABELS[k], k, v) for k, v in asdict(params).items()]
    param_rows.append(("Órabér, munkáltatói költség (Ft/óra) – feltételezés", "hourly_cost_huf", hourly_cost))

    return {
        "dim_date": dim_date(history_days, plan),
        "dim_interval": dim_interval(list(history["interval"]) + list(plan["interval"])),
        "fact_traffic": fact_traffic,
        "fact_plan": fact_plan,
        "weekday_factor": weekday_factor.assign(
            weekday_name=weekday_factor["weekday"].map(WEEKDAY_NAMES)).round({"factor": 4, "avg_offered": 1}),
        "intraday_profile": profile.assign(
            weekday_name=profile["weekday"].map(WEEKDAY_NAMES)).round({"share": 5}),
        "event_uplift": uplift.assign(event=uplift["event"].map(EVENT_NAMES)).round({"uplift": 4}),
        "parameters": pd.DataFrame(param_rows, columns=["label", "name", "value"]),
    }


def to_xlsx_bytes(model: dict[str, pd.DataFrame]) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for name, df in model.items():
            df.to_excel(xw, sheet_name=name, index=False)
            ws = xw.sheets[name]
            for i, col in enumerate(df.columns):
                width = max(len(str(col)), *(len(str(v)) for v in df[col].head(200))) + 2
                ws.column_dimensions[ws.cell(1, i + 1).column_letter].width = min(width, 60)
            ws.freeze_panes = "A2"
    return buf.getvalue()
