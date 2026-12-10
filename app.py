"""Kapacitástervező – Streamlit felület.

    streamlit run app.py
"""

from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from kapacitas import ForecastError, Params, build_plan, load_forecast, summarize, to_csv_bytes, to_xlsx_bytes

SAMPLE = Path(__file__).with_name("pelda_elorejelzes.csv")
D = Params()

COLUMN_LABELS = {
    "interval": "Intervallum",
    "channel": "Csatorna",
    "queue": "Sor",
    "contacts": "Megkeresés",
    "erlang": "Forgalom (Erlang)",
    "workload_method": "Munkamennyiség-alapú",
    "erlang_method": "Erlang C",
    "difference": "Eltérés",
    "rostered": "Beosztandó",
}

st.set_page_config(page_title="Kapacitástervező", page_icon="📞", layout="wide")

# ---------------------------------------------------------------- bal sáv
with st.sidebar:
    st.header("Előrejelzés")
    source = st.radio("Forrás", ["Mintaadat", "Fájl feltöltése", "Beillesztés"], horizontal=True,
                      label_visibility="collapsed")
    data = None
    if source == "Mintaadat":
        data = SAMPLE
        st.caption("Egy munkanap, 08:00–18:00, összesen 2000 megkeresés.")
    elif source == "Fájl feltöltése":
        data = st.file_uploader("CSV fájl", type=["csv", "txt"],
                                help="Kötelező oszlopok: interval, contacts. Opcionális: channel, queue.")
    else:
        text = st.text_area("CSV szöveg", height=160, placeholder="interval,contacts\n08:00,39\n08:30,62")
        data = io.StringIO(text) if text.strip() else None

    st.header("Paraméterek")
    aht = st.number_input("Átlagos kezelési idő (perc)", 0.5, 60.0, D.aht_minutes, 0.5,
                          help="Egy megkeresés teljes ideje: beszélgetés, tartás és utómunka együtt.")
    target = st.number_input("Célzott válaszidő (mp)", 0, 600, D.target_seconds, 5,
                             help="Ennyi időn belül kell felvenni a hívást, hogy a szolgáltatási szintbe beszámítson.")
    sl = st.slider("Célzott szolgáltatási szint", 50, 99, int(D.target_sl * 100), format="%d%%",
                   help="A hívások ekkora része legyen felvéve a célzott válaszidőn belül. "
                        "A 80/20 azt jelenti: 80% 20 másodpercen belül.")
    occ = st.slider("Feltételezett kihasználtság", 50, 100, int(D.occupancy * 100), format="%d%%",
                    help="Csak a munkamennyiség-alapú módszer használja: a munkaidő mekkora részében "
                         "beszél egy ügyintéző. Az Erlang C ezt nem feltételezi, hanem kiszámolja.")
    shrink = st.slider("Shrinkage", 0, 60, int(D.shrinkage * 100), format="%d%%",
                       help="A fizetett idő az a része, amikor az ügyintéző nem tud hívást fogadni: "
                            "szünet, képzés, megbeszélés, betegség, szabadság.")
    interval = st.selectbox("Intervallum hossza (perc)", [15, 30, 60], index=1,
                            help="Az előrejelzés egy sora ennyi időt fed le.")

params = Params(aht, int(target), sl / 100, occ / 100, shrink / 100, int(interval))

# ---------------------------------------------------------------- fő terület
st.title("Kapacitástervező")
st.caption("Létszámigény intervallumonként, két módszerrel: munkamennyiség-alapon és Erlang C-vel.")

if data is None:
    st.info("Tölts fel egy előrejelzést, vagy válaszd a mintaadatot a bal oldalon.")
    st.stop()

try:
    forecast = load_forecast(data)
except ForecastError as exc:
    st.error(str(exc).replace("\n", "  \n"))
    st.stop()

plan = build_plan(forecast, params)
grouped = any(c in plan.columns and plan[c].nunique() > 1 for c in ("channel", "queue"))
if grouped:
    st.warning("Az előrejelzésben több csatorna vagy sor van. A számítás soronként külön történik, "
               "az összesítő viszont az összes sort együtt kezeli. Pontos képhez csoportonként futtasd.")

s = summarize(plan, params)

c1, c2, c3, c4 = st.columns(4)
c1.metric("Összes megkeresés", f"{s.total_contacts:,}".replace(",", " "))
c2.metric("Csúcsidei létszám", f"{s.peak_rostered} fő", help=f"{s.peak_interval}-kor")
c3.metric("Leggyengébb intervallum", f"{s.min_rostered} fő", help=f"{s.min_interval}-kor")
c4.metric("Napi átlagra tervezve", f"{s.average_rostered} fő",
          delta=f"-{s.peak_gap} fő a csúcson" if s.peak_gap > 0 else None, delta_color="normal")

if s.peak_gap > 0:
    st.markdown(
        f"Ha egész napra egyetlen létszámmal terveznél ({s.average_rostered} fő), "
        f"**{s.peak_interval}-kor {s.peak_gap} emberrel lennél kevesebb** a szükségesnél, "
        f"a leggyengébb intervallumban pedig {s.average_rostered - s.min_rostered} ember ülne feleslegesen. "
        "Ezért kell intervallumonként tervezni."
    )

# grafikon
show_diff = st.toggle("A két módszer eltérése külön sávként", value=False)
x = plan["interval"]
fig = make_subplots(specs=[[{"secondary_y": True}]])
fig.add_trace(go.Scatter(x=x, y=plan["contacts"], name="Megkeresés", mode="lines",
                         line=dict(color="#9aa4b2", width=2, dash="dot")), secondary_y=True)
fig.add_trace(go.Scatter(x=x, y=plan["rostered"], name="Beosztandó (shrinkage-dzsel)", mode="lines+markers",
                         line=dict(color="#2563eb", width=3)), secondary_y=False)
fig.add_trace(go.Scatter(x=x, y=plan["erlang_method"], name="Erlang C", mode="lines",
                         line=dict(color="#16a34a", width=2)), secondary_y=False)
fig.add_trace(go.Scatter(x=x, y=plan["workload_method"], name="Munkamennyiség-alapú", mode="lines",
                         line=dict(color="#ea580c", width=2)), secondary_y=False)
if show_diff:
    fig.add_trace(go.Bar(x=x, y=plan["difference"], name="Eltérés (Erlang − munkamennyiség)",
                         marker_color=["#16a34a" if d >= 0 else "#dc2626" for d in plan["difference"]],
                         opacity=0.5), secondary_y=False)
fig.add_hline(y=s.average_rostered, line=dict(color="#2563eb", width=1, dash="dash"),
              annotation_text="napi átlagra tervezve", annotation_position="top left")
fig.update_layout(height=420, margin=dict(l=10, r=10, t=30, b=10), hovermode="x unified",
                  legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0))
fig.update_yaxes(title_text="Létszám (fő)", secondary_y=False, rangemode="tozero")
fig.update_yaxes(title_text="Megkeresés", secondary_y=True, rangemode="tozero", showgrid=False,
                 tickmode="auto", tickformat=",d")
st.plotly_chart(fig, width="stretch")

# táblázat
st.subheader("Részletes terv")
st.dataframe(plan.rename(columns=COLUMN_LABELS), hide_index=True, width="stretch",
             height=min(38 + 35 * len(plan), 600))

# ---------------------------------------------------------------- alsó sáv: export
st.divider()
run_at = datetime.now()
stamp = run_at.strftime("%Y%m%d_%H%M")
e1, e2, _ = st.columns([1, 1, 4])
e1.download_button("Letöltés CSV", to_csv_bytes(plan, params, run_at),
                   file_name=f"kapacitasterv_{stamp}.csv", mime="text/csv", width="stretch")
e2.download_button("Letöltés XLSX", to_xlsx_bytes(plan, params, run_at),
                   file_name=f"kapacitasterv_{stamp}.xlsx",
                   mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", width="stretch")
st.caption("A letöltött fájl fejlécében szerepel a futtatás időpontja és minden paraméter, "
           "hogy a számítás visszakövethető legyen.")

with st.expander("A modell korlátai"):
    st.markdown(
        "- Az Erlang C feltételezi, hogy a hívások véletlenszerűen érkeznek, az ügyintézők egyformák, "
        "és aki vár, az nem teszi le. A türelmetlen hívók miatt a modell enyhén felülbecsli a létszámot "
        "(erre az Erlang A való, ez a változat nem tartalmazza).\n"
        "- A kimenet létszámigény, nem beosztás: konkrét műszakokat nem készít.\n"
        "- Több készségcsoport esetén csoportonként kell futtatni."
    )
