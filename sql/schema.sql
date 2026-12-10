-- Kapacitástervező: historikus forgalom és előrejelzés (SQLite)
--
-- Két alaptábla:
--   traffic   a múltbeli forgalom félórás bontásban (a specifikáció historikus adatmodellje)
--   calendar  minden munkanap, múltbeli és jövőbeli is, a naptárhoz kötött eseménnyel
-- Minden más nézet, így az előrejelzés mindig a friss adatból számol.

CREATE TABLE IF NOT EXISTS traffic (
    date        TEXT    NOT NULL,              -- ÉÉÉÉ-HH-NN
    interval    TEXT    NOT NULL,              -- az intervallum kezdete, ÓÓ:PP
    channel     TEXT    NOT NULL DEFAULT 'telefon',
    offered     INTEGER NOT NULL CHECK (offered >= 0),
    handled     INTEGER NOT NULL CHECK (handled >= 0),
    aht_actual  REAL    NOT NULL CHECK (aht_actual > 0),   -- perc
    exception   INTEGER NOT NULL DEFAULT 0 CHECK (exception IN (0, 1)),
    PRIMARY KEY (date, interval, channel)
);

CREATE TABLE IF NOT EXISTS calendar (
    date   TEXT PRIMARY KEY,
    event  TEXT                                -- szamlakikuldes / leolvasas / NULL
);

CREATE INDEX IF NOT EXISTS ix_traffic_date ON traffic (date);

-- Napi összesítő. A kiugró (üzemzavaros) nap egész napra kiugró.
CREATE VIEW IF NOT EXISTS v_daily AS
SELECT t.date,
       CAST(strftime('%w', t.date) AS INTEGER) AS weekday,      -- 0 = vasárnap, 1 = hétfő …
       c.event,
       MAX(t.exception)                         AS exception,
       SUM(t.offered)                           AS offered,
       SUM(t.handled)                           AS handled
FROM traffic t
LEFT JOIN calendar c ON c.date = t.date
GROUP BY t.date;

-- Átlagos napi forgalom hét napjai szerint, csak "normál" napokból:
-- se esemény, se üzemzavar. Ebből számol az előrejelzés.
CREATE VIEW IF NOT EXISTS v_weekday_base AS
SELECT weekday,
       AVG(offered) AS avg_offered,
       COUNT(*)     AS days
FROM v_daily
WHERE exception = 0 AND event IS NULL
GROUP BY weekday;

-- Heti napfaktor: az adott nap átlaga a hétköznapok átlagához képest.
CREATE VIEW IF NOT EXISTS v_weekday_factor AS
SELECT weekday,
       avg_offered / (SELECT AVG(avg_offered) FROM v_weekday_base) AS factor,
       avg_offered,
       days
FROM v_weekday_base;

-- Eseményszorzó: az eseménynapok forgalma ugyanannak a hétnapnak a normál átlagához képest.
CREATE VIEW IF NOT EXISTS v_event_uplift AS
SELECT d.event,
       AVG(d.offered * 1.0 / b.avg_offered) AS uplift,
       COUNT(*)                            AS days
FROM v_daily d
JOIN v_weekday_base b ON b.weekday = d.weekday
WHERE d.exception = 0 AND d.event IS NOT NULL
GROUP BY d.event;

-- Napon belüli profil hét napjai szerint: az egyes félórák aránya a napi forgalomban.
-- A kiugró napok kimaradnak, különben egy üzemzavar alakja is beárazódna.
CREATE VIEW IF NOT EXISTS v_intraday_profile AS
WITH s AS (
    SELECT CAST(strftime('%w', t.date) AS INTEGER) AS weekday,
           t.interval,
           SUM(t.offered) AS offered
    FROM traffic t
    WHERE t.date NOT IN (SELECT date FROM v_daily WHERE exception = 1)
    GROUP BY 1, 2
)
SELECT weekday,
       interval,
       offered * 1.0 / SUM(offered) OVER (PARTITION BY weekday) AS share
FROM s;

-- Átlagos kezelési idő intervallumonként, kiugró napok nélkül.
CREATE VIEW IF NOT EXISTS v_aht_by_interval AS
SELECT interval,
       SUM(aht_actual * handled) / SUM(handled) AS aht_minutes
FROM traffic
WHERE exception = 0
GROUP BY interval;

-- Előrejelzés minden naptári napra, amelyhez van hétnap-alap:
-- normál napi átlag × eseményszorzó × napon belüli arány.
CREATE VIEW IF NOT EXISTS v_forecast AS
SELECT c.date,
       p.interval,
       c.event,
       b.avg_offered * COALESCE(u.uplift, 1.0) * p.share AS contacts_exact,
       CAST(ROUND(b.avg_offered * COALESCE(u.uplift, 1.0) * p.share) AS INTEGER) AS contacts
FROM calendar c
JOIN v_weekday_base b     ON b.weekday = CAST(strftime('%w', c.date) AS INTEGER)
JOIN v_intraday_profile p ON p.weekday = b.weekday
LEFT JOIN v_event_uplift u ON u.event = c.event;
