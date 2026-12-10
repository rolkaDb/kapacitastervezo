"""Az erlang.py tesztjei, köztük publikált Erlang B / C táblákkal való összevetés."""

import math

import pytest

import erlang as e


# --- Forgalmi intenzitás ---------------------------------------------------

def test_traffic_intensity():
    # 100 hívás fél óra alatt, 3 perces kezelési idővel = 10 Erlang
    assert e.traffic_intensity(100, 180, 1800) == pytest.approx(10.0)


def test_traffic_intensity_rejects_negative_and_zero_interval():
    with pytest.raises(ValueError):
        e.traffic_intensity(-1, 180, 1800)
    with pytest.raises(ValueError):
        e.traffic_intensity(10, 180, 0)


# --- Erlang B: publikált táblázati értékek -----------------------------------

@pytest.mark.parametrize(
    "traffic, agents, expected",
    [(1, 1, 0.5000), (2, 2, 0.4000), (5, 5, 0.2849), (10, 10, 0.2146), (20, 20, 0.1589)],
)
def test_erlang_b_table(traffic, agents, expected):
    assert e.erlang_b(traffic, agents) == pytest.approx(expected, abs=1e-4)


def test_erlang_b_large_numbers_do_not_overflow():
    # a zárt képlet itt 600! miatt túlcsordulna
    b = e.erlang_b(500, 600)
    assert 0 < b < 1e-4


# --- Erlang C: publikált táblázati értékek (A = 10 Erlang) -------------------

@pytest.mark.parametrize(
    "agents, expected",
    [(11, 0.6821), (12, 0.4494), (13, 0.2853), (14, 0.1741), (15, 0.1020)],
)
def test_erlang_c_table(agents, expected):
    assert e.erlang_c(10, agents) == pytest.approx(expected, abs=1e-4)


def test_erlang_c_unstable_queue_is_one():
    assert e.erlang_c(10, 10) == 1.0
    assert e.erlang_c(10, 8) == 1.0


def test_erlang_c_no_traffic_is_zero():
    assert e.erlang_c(0, 3) == 0.0


# --- Szolgáltatási szint és várakozás ---------------------------------------

def test_service_level_published_example():
    # 10 Erlang, 180 mp kezelési idő, 20 mp célidő:
    # 13 fő 79,6%, 14 fő 88,8% – a 80/20-hoz 14 fő kell
    assert e.service_level(10, 13, 180, 20) == pytest.approx(0.7956, abs=1e-4)
    assert e.service_level(10, 14, 180, 20) == pytest.approx(0.8884, abs=1e-4)


def test_average_speed_of_answer():
    assert e.average_speed_of_answer(10, 14, 180) == pytest.approx(7.83, abs=0.01)
    assert e.average_speed_of_answer(10, 10, 180) == math.inf


def test_service_level_increases_with_agents():
    levels = [e.service_level(20, n, 360, 20) for n in range(21, 35)]
    assert levels == sorted(levels)


# --- Létszámszámítás ----------------------------------------------------------

def test_agents_for_service_level_published_example():
    assert e.agents_for_service_level(10, 180, 20, 0.8) == 14


def test_agents_for_service_level_zero_traffic():
    assert e.agents_for_service_level(0, 180, 20, 0.8) == 0


def test_agents_for_service_level_rejects_bad_target():
    with pytest.raises(ValueError):
        e.agents_for_service_level(10, 180, 20, 1.0)


def test_agents_workload_rounds_up_without_float_noise():
    assert e.agents_workload(7.8, 0.85) == 10
    assert e.agents_workload(0.85 * 3, 0.85) == 3  # pontosan 3, nem 4


@pytest.mark.parametrize(
    "calls_per_hour, workload, erlang_c",
    [(20, 3, 4), (50, 6, 8), (100, 12, 14), (200, 24, 25),
     (400, 48, 46), (800, 95, 88), (1600, 189, 170)],
)
def test_economies_of_scale(calls_per_hour, workload, erlang_c):
    """README táblázat: kis csapatnál az Erlang többet kér, nagynál kevesebbet."""
    traffic = e.traffic_intensity(calls_per_hour, 360, 3600)
    assert e.agents_workload(traffic, 0.85) == workload
    assert e.agents_for_service_level(traffic, 360, 20, 0.8) == erlang_c
