"""Erlang B és Erlang C számítás ügyfélszolgálati létszámtervezéshez.

Függőség nélküli modul, hogy önmagában tesztelhető legyen.

Jelölések:
    traffic (A)   forgalmi intenzitás Erlangban: hány ügyintéző lenne
                  folyamatosan elfoglalva
    agents (N)    ügyintézők száma
    aht           átlagos kezelési idő (másodperc)
    target        célzott válaszidő (másodperc)
"""

from __future__ import annotations

import math

__all__ = [
    "traffic_intensity",
    "erlang_b",
    "erlang_c",
    "service_level",
    "average_speed_of_answer",
    "occupancy",
    "agents_for_service_level",
    "agents_workload",
]


def _check_non_negative(name: str, value: float) -> None:
    if value < 0 or math.isnan(value):
        raise ValueError(f"{name} nem lehet negatív (kapott: {value})")


def traffic_intensity(contacts: float, aht_seconds: float, interval_seconds: float) -> float:
    """Forgalmi intenzitás: megkeresésszám × kezelési idő / intervallum hossza."""
    _check_non_negative("contacts", contacts)
    _check_non_negative("aht_seconds", aht_seconds)
    if interval_seconds <= 0:
        raise ValueError("Az intervallum hossza pozitív kell legyen")
    return contacts * aht_seconds / interval_seconds


def erlang_b(traffic: float, agents: int) -> float:
    """Blokkolási valószínűség (Erlang B), rekurzív alakban.

    B(0) = 1,  B(n) = A·B(n-1) / (n + A·B(n-1))

    A zárt képlet faktoriálisa nagy létszámnál túlcsordulna, a rekurzió nem.
    """
    _check_non_negative("traffic", traffic)
    if agents < 0:
        raise ValueError("Az ügyintézők száma nem lehet negatív")
    b = 1.0
    for n in range(1, agents + 1):
        b = traffic * b / (n + traffic * b)
    return b


def erlang_c(traffic: float, agents: int) -> float:
    """A várakozás valószínűsége (Erlang C).

    Ha a forgalom eléri a létszámot, a sor instabil: az érték 1.
    """
    _check_non_negative("traffic", traffic)
    if traffic == 0:
        return 0.0
    if agents <= traffic:
        return 1.0
    b = erlang_b(traffic, agents)
    return agents * b / (agents - traffic * (1 - b))


def service_level(traffic: float, agents: int, aht_seconds: float, target_seconds: float) -> float:
    """A célzott időn belül felvett megkeresések aránya adott létszám mellett."""
    _check_non_negative("target_seconds", target_seconds)
    if traffic == 0:
        return 1.0
    if agents <= traffic:
        return 0.0
    if aht_seconds <= 0:
        raise ValueError("A kezelési idő pozitív kell legyen")
    c = erlang_c(traffic, agents)
    return 1.0 - c * math.exp(-(agents - traffic) * target_seconds / aht_seconds)


def average_speed_of_answer(traffic: float, agents: int, aht_seconds: float) -> float:
    """Átlagos várakozási idő (másodperc). Instabil sornál végtelen."""
    if traffic == 0:
        return 0.0
    if agents <= traffic:
        return math.inf
    return erlang_c(traffic, agents) * aht_seconds / (agents - traffic)


def occupancy(traffic: float, agents: int) -> float:
    """Ügyintézői kihasználtság: A / N."""
    if agents <= 0:
        return 0.0
    return min(traffic / agents, 1.0)


def agents_for_service_level(
    traffic: float,
    aht_seconds: float,
    target_seconds: float,
    target_sl: float,
    max_agents: int = 100_000,
) -> int:
    """A legkisebb létszám, amivel a célzott szolgáltatási szint teljesül."""
    if not 0 < target_sl < 1:
        raise ValueError("A célzott szolgáltatási szint 0 és 1 között kell legyen")
    _check_non_negative("traffic", traffic)
    if traffic == 0:
        return 0
    n = max(1, math.floor(traffic) + 1)
    while n <= max_agents:
        if service_level(traffic, n, aht_seconds, target_seconds) >= target_sl:
            return n
        n += 1
    raise ValueError("Nem található létszám a megadott határon belül")


def agents_workload(traffic: float, assumed_occupancy: float) -> int:
    """Munkamennyiség-alapú létszám: forgalom / kihasználtság, felfelé kerekítve."""
    if not 0 < assumed_occupancy <= 1:
        raise ValueError("A kihasználtság 0 és 1 között kell legyen")
    _check_non_negative("traffic", traffic)
    # kis tolerancia, hogy a lebegőpontos zaj (pl. 3.0000000001) ne kerekítsen fel
    return math.ceil(traffic / assumed_occupancy - 1e-9)
