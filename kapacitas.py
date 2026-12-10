"""Kapacitásterv ügyfélszolgálati előrejelzésből.

CSV beolvasás és validálás, a létszámterv összeállítása mindkét módszerrel,
napi összesítő, export, és parancssori felület.

    python kapacitas.py pelda_elorejelzes.csv --aht 7 --sl 0.9
"""

from __future__ import annotations

import argparse
import io
import math
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd

import erlang

REQUIRED_COLUMNS = ("interval", "contacts")
OPTIONAL_COLUMNS = ("channel", "queue")


class ForecastError(ValueError):
    """Hibás előrejelzés. Az üzenet a felhasználónak szól."""


@dataclass(frozen=True)
class Params:
    aht_minutes: float = 6.0
    target_seconds: int = 20
    target_sl: float = 0.8
    occupancy: float = 0.85
    shrinkage: float = 0.25
    interval_minutes: int = 30

    def validate(self) -> None:
        errors = []
        if self.aht_minutes <= 0:
            errors.append("Az átlagos kezelési idő pozitív kell legyen.")
        if self.target_seconds < 0:
            errors.append("A célzott válaszidő nem lehet negatív.")
        if not 0 < self.target_sl < 1:
            errors.append("A célzott szolgáltatási szint 0 és 1 között kell legyen.")
        if not 0 < self.occupancy <= 1:
            errors.append("A kihasználtság 0 és 1 között kell legyen.")
        if not 0 <= self.shrinkage < 1:
            errors.append("A shrinkage 0 és 1 között kell legyen (1 nem lehet).")
        if self.interval_minutes <= 0:
            errors.append("Az intervallum hossza pozitív kell legyen.")
        if errors:
            raise ValueError(" ".join(errors))

    # magyar címkék exporthoz és felülethez
    LABELS = {
        "aht_minutes": "Átlagos kezelési idő (perc)",
        "target_seconds": "Célzott válaszidő (mp)",
        "target_sl": "Célzott szolgáltatási szint",
        "occupancy": "Feltételezett kihasználtság",
        "shrinkage": "Shrinkage",
        "interval_minutes": "Intervallum hossza (perc)",
    }


# --------------------------------------------------------------------------
# Beolvasás és validálás
# --------------------------------------------------------------------------

def load_forecast(source) -> pd.DataFrame:
    """Előrejelzés beolvasása fájlútvonalból, fájlobjektumból vagy CSV szövegből.

    Hibás bemenetnél ForecastError-t dob, érthető üzenettel. Soha nem ad
    vissza részleges adatot.
    """
    if isinstance(source, str) and "\n" in source:
        source = io.StringIO(source)
    try:
        # sep=None: vesszőt és pontosvesszőt is felismer (magyar Excel-export)
        df = pd.read_csv(source, sep=None, engine="python", dtype=str,
                         skipinitialspace=True, comment="#")
    except FileNotFoundError:
        raise ForecastError(f"A fájl nem található: {source}") from None
    except pd.errors.EmptyDataError:
        raise ForecastError("A fájl üres.") from None
    except (pd.errors.ParserError, UnicodeDecodeError, ValueError) as exc:
        raise ForecastError(f"A fájl nem olvasható CSV-ként: {exc}") from None

    df.columns = [str(c).strip().lower().lstrip("\ufeff") for c in df.columns]
    return validate_forecast(df)


def validate_forecast(df: pd.DataFrame) -> pd.DataFrame:
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        found = ", ".join(df.columns) or "nincs oszlop"
        raise ForecastError(
            f"Hiányzó kötelező oszlop: {', '.join(missing)}. "
            f"Kötelező: interval, contacts. A fájlban talált oszlopok: {found}."
        )
    if df.empty:
        raise ForecastError("A fájlban nincs adatsor, csak fejléc.")

    df = df.copy()
    errors: list[str] = []

    def line(i: int) -> int:  # a CSV sora: 1-es a fejléc
        return int(i) + 2

    interval = df["interval"].fillna("").astype(str).str.strip()
    for i in interval.index[interval == ""]:
        errors.append(f"{line(i)}. sor: hiányzik az intervallum.")

    raw = df["contacts"].fillna("").astype(str).str.strip().str.replace(",", ".", regex=False)
    contacts = pd.to_numeric(raw, errors="coerce")
    for i in contacts.index:
        v = contacts[i]
        if raw[i] == "":
            errors.append(f"{line(i)}. sor: hiányzik a megkeresésszám.")
        elif pd.isna(v):
            errors.append(f"{line(i)}. sor: a megkeresésszám nem szám ({df['contacts'][i]!r}).")
        elif v < 0:
            errors.append(f"{line(i)}. sor: a megkeresésszám nem lehet negatív ({raw[i]}).")
        elif v != math.floor(v):
            errors.append(f"{line(i)}. sor: a megkeresésszám egész szám kell legyen ({raw[i]}).")

    keys = ["interval"] + [c for c in OPTIONAL_COLUMNS if c in df.columns]
    key_frame = df[keys].fillna("").astype(str).apply(lambda s: s.str.strip())
    key_frame["interval"] = interval
    dup = key_frame.duplicated(keep="first")
    for i in dup.index[dup]:
        errors.append(f"{line(i)}. sor: az intervallum ({interval[i]}) többször szerepel.")

    if errors:
        shown = errors[:10]
        more = f" (és még {len(errors) - 10} hiba)" if len(errors) > 10 else ""
        raise ForecastError("Hibás előrejelzés:\n" + "\n".join(shown) + more)

    out = pd.DataFrame({"interval": interval, "contacts": contacts.astype(int)})
    for c in OPTIONAL_COLUMNS:
        if c in df.columns:
            out[c] = df[c].fillna("").astype(str).str.strip()
    return out.reset_index(drop=True)


# --------------------------------------------------------------------------
# Számítás
# --------------------------------------------------------------------------

def rostered(required: int, shrinkage: float) -> int:
    """Beosztandó létszám: a szükséges létszám a fizetett idő elérhető részére vetítve."""
    return math.ceil(required / (1 - shrinkage) - 1e-9)


def staff_for(contacts: float, p: Params) -> dict:
    aht_s = p.aht_minutes * 60
    traffic = erlang.traffic_intensity(contacts, aht_s, p.interval_minutes * 60)
    workload = erlang.agents_workload(traffic, p.occupancy)
    erl = erlang.agents_for_service_level(traffic, aht_s, p.target_seconds, p.target_sl)
    return {
        "erlang": round(traffic, 2),
        "workload_method": workload,
        "erlang_method": erl,
        "difference": erl - workload,
        "rostered": rostered(erl, p.shrinkage),
    }


def build_plan(forecast: pd.DataFrame, p: Params) -> pd.DataFrame:
    """Létszámterv intervallumonként, mindkét módszerrel."""
    p.validate()
    rows = [staff_for(c, p) for c in forecast["contacts"]]
    plan = pd.concat([forecast.reset_index(drop=True), pd.DataFrame(rows)], axis=1)
    cols = (["interval"] + [c for c in OPTIONAL_COLUMNS if c in plan.columns]
            + ["contacts", "erlang", "workload_method", "erlang_method", "difference", "rostered"])
    return plan[cols]


@dataclass(frozen=True)
class Summary:
    total_contacts: int
    peak_rostered: int
    peak_interval: str
    min_rostered: int
    min_interval: str
    average_rostered: int

    @property
    def peak_gap(self) -> int:
        """Ennyivel lennénk kevesebben a csúcson, ha napi átlagra terveznénk."""
        return self.peak_rostered - self.average_rostered


def summarize(plan: pd.DataFrame, p: Params) -> Summary:
    """Napi összesítő. A napi átlag: az átlagos intervallumterhelésre számolt létszám."""
    peak_i = plan["rostered"].idxmax()
    min_i = plan["rostered"].idxmin()
    avg = staff_for(plan["contacts"].mean(), p)["rostered"]
    return Summary(
        total_contacts=int(plan["contacts"].sum()),
        peak_rostered=int(plan.loc[peak_i, "rostered"]),
        peak_interval=str(plan.loc[peak_i, "interval"]),
        min_rostered=int(plan.loc[min_i, "rostered"]),
        min_interval=str(plan.loc[min_i, "interval"]),
        average_rostered=int(avg),
    )


# --------------------------------------------------------------------------
# Export
# --------------------------------------------------------------------------

def _header_rows(p: Params, run_at: datetime) -> list[tuple[str, object]]:
    rows: list[tuple[str, object]] = [("Futtatás időpontja", run_at.strftime("%Y-%m-%d %H:%M:%S"))]
    for key, value in asdict(p).items():
        rows.append((Params.LABELS[key], value))
    return rows


def to_csv_bytes(plan: pd.DataFrame, p: Params, run_at: datetime | None = None) -> bytes:
    """CSV, a fejlécben megjegyzéssorként a futtatás időpontja és a paraméterek."""
    run_at = run_at or datetime.now()
    buf = io.StringIO()
    for label, value in _header_rows(p, run_at):
        buf.write(f"# {label}: {value}\n")
    plan.to_csv(buf, index=False)
    return buf.getvalue().encode("utf-8-sig")  # BOM: az Excel így ismeri fel az ékezeteket


def to_xlsx_bytes(plan: pd.DataFrame, p: Params, run_at: datetime | None = None) -> bytes:
    """XLSX: a „Terv” lap tetején a paraméterek, alatta a táblázat."""
    run_at = run_at or datetime.now()
    header = pd.DataFrame(_header_rows(p, run_at), columns=["Paraméter", "Érték"])
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        header.to_excel(xw, sheet_name="Terv", index=False, startrow=0)
        plan.to_excel(xw, sheet_name="Terv", index=False, startrow=len(header) + 2)
        ws = xw.sheets["Terv"]
        ws.column_dimensions["A"].width = 30
        for col in "BCDEFGHI":
            ws.column_dimensions[col].width = 16
    return buf.getvalue()


# --------------------------------------------------------------------------
# Parancssor
# --------------------------------------------------------------------------

def format_report(plan: pd.DataFrame, s: Summary) -> str:
    lines = [plan.to_string(index=False), ""]
    rows = [
        ("Összes megkeresés:", s.total_contacts, ""),
        ("Csúcsidei létszámigény:", s.peak_rostered, " fő"),
        ("Leggyengébb intervallum:", s.min_rostered, " fő"),
        ("Napi átlagra tervezve:", s.average_rostered, " fő"),
        ("Csúcs és átlag különbsége:", s.peak_gap, " fő"),
    ]
    for label, value, unit in rows:
        lines.append(f"{label:<28}{value:>8}{unit}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    d = Params()
    ap = argparse.ArgumentParser(description="Félórás létszámterv munkamennyiség-alapon és Erlang C-vel.")
    ap.add_argument("forecast", help="előrejelzés CSV (oszlopok: interval, contacts)")
    ap.add_argument("--aht", type=float, default=d.aht_minutes, help="átlagos kezelési idő, perc")
    ap.add_argument("--target", type=int, default=d.target_seconds, help="célzott válaszidő, másodperc")
    ap.add_argument("--sl", type=float, default=d.target_sl, help="célzott szolgáltatási szint (0-1)")
    ap.add_argument("--occupancy", type=float, default=d.occupancy, help="kihasználtság a munkamennyiség-alapú módszerhez")
    ap.add_argument("--shrinkage", type=float, default=d.shrinkage, help="a fizetett idő nem elérhető része")
    ap.add_argument("--interval", type=int, default=d.interval_minutes, help="intervallum hossza, perc")
    ap.add_argument("--out", help="terv mentése ide (.csv vagy .xlsx)")
    a = ap.parse_args(argv)
    if not sys.stdout.isatty():  # pipe vagy fájl: UTF-8, hogy az ékezetek ne törjenek el
        sys.stdout.reconfigure(encoding="utf-8")

    p = Params(a.aht, a.target, a.sl, a.occupancy, a.shrinkage, a.interval)
    try:
        p.validate()
        forecast = load_forecast(a.forecast)
    except (ForecastError, ValueError) as exc:
        print(f"Hiba: {exc}", file=sys.stderr)
        return 1

    plan = build_plan(forecast, p)
    print(format_report(plan, summarize(plan, p)))

    if a.out:
        out = Path(a.out)
        data = to_xlsx_bytes(plan, p) if out.suffix.lower() == ".xlsx" else to_csv_bytes(plan, p)
        out.write_bytes(data)
        print(f"\nMentve: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
