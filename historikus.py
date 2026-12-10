"""Szintetikus historikus forgalom egy áramszolgáltató ügyfélszolgálatához.

Fél év munkanapjai, félórás bontásban, a specifikáció historikus adatmodelljével:
date, interval, channel, offered, handled, aht_actual, exception.

A minta tudja azokat, amiket egy valódi közműves ügyfélszolgálat adata:
- heti napfaktor: hétfőn a legtöbb, pénteken a legkevesebb hívás;
- naptárhoz kötött csúcsok: számlakiküldés (a hónap 5–8. napja) és
  mérőóra-leolvasás (a hónap 20–24. napja);
- két üzemzavaros nap kiugróan magas forgalommal, `exception = 1` jelöléssel,
  hogy az előrejelzés kihagyhassa.

    python historikus.py              # adatok/historikus_forgalom.csv
"""

from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path

INTERVALS = [f"{h:02d}:{m:02d}" for h in range(8, 19) for m in (0, 30)][:21]  # 08:00–18:00

# a pelda_elorejelzes.csv napon belüli alakja (összesen 2000)
_SHAPE = [39, 62, 98, 126, 140, 145, 138, 124, 108, 96, 102, 112, 118, 110, 100, 90, 84, 72, 60, 47, 29]
PROFILE = [v / sum(_SHAPE) for v in _SHAPE]

WEEKDAY_FACTOR = {0: 1.22, 1: 1.04, 2: 0.98, 3: 0.95, 4: 0.81}  # hétfő=0 … péntek=4
BASE_DAILY = 2000
EVENT_UPLIFT = {"szamlakikuldes": 1.30, "leolvasas": 1.15}
OUTAGE_UPLIFT = 2.6

START = date(2026, 6, 1)   # hétfő
END = date(2026, 11, 27)   # péntek, 26 hét
OUTAGES = {date(2026, 7, 14), date(2026, 10, 6)}


def event_for(d: date) -> str | None:
    """Naptárhoz kötött esemény: ugyanez a szabály kell az előrejelzéshez is."""
    if 5 <= d.day <= 8:
        return "szamlakikuldes"
    if 20 <= d.day <= 24:
        return "leolvasas"
    return None


def workdays(start: date, end: date):
    d = start
    while d <= end:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


def generate(seed: int = 42) -> list[dict]:
    rnd = random.Random(seed)
    rows = []
    for d in workdays(START, END):
        outage = d in OUTAGES
        daily = BASE_DAILY * WEEKDAY_FACTOR[d.weekday()] * rnd.gauss(1.0, 0.04)
        ev = event_for(d)
        if ev:
            daily *= EVENT_UPLIFT[ev]
        if outage:
            daily *= OUTAGE_UPLIFT
        # hétfő reggel kicsit erősebb, péntek délután gyengébb
        tilt = {0: 0.15, 4: -0.10}.get(d.weekday(), 0.0)
        weights = [p * (1 + tilt * (1 - 2 * i / (len(PROFILE) - 1))) for i, p in enumerate(PROFILE)]
        total_w = sum(weights)
        for interval, w in zip(INTERVALS, weights):
            expected = daily * w / total_w
            offered = max(0, round(rnd.gauss(expected, expected ** 0.5)))
            abandon = rnd.uniform(0.10, 0.18) if outage else rnd.uniform(0.02, 0.06)
            rows.append({
                "date": d.isoformat(),
                "interval": interval,
                "channel": "telefon",
                "offered": offered,
                "handled": round(offered * (1 - abandon)),
                "aht_actual": round(rnd.gauss(7.2 if outage else 6.0, 0.25), 2),
                "exception": int(outage),
            })
    return rows


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    out = Path(__file__).with_name("adatok") / "historikus_forgalom.csv"
    rows = generate()
    write_csv(out, rows)
    print(f"{len(rows)} sor -> {out}")
