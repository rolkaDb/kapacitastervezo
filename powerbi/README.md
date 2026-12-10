# Power BI riport a Kapacitástervezőhöz

A `kapacitas_adatmodell.xlsx` egy kész csillagséma: két ténytábla, két dimenzió és
három, SQL-ben számolt segédtábla. Újragenerálás:

```bash
python historikus.py      # mintaadat (fél év, áramszolgáltatói ügyfélszolgálat)
python elorejelzes.py     # SQLite -> előrejelzés -> létszámterv -> ez az XLSX
```

Saját adattal: `python elorejelzes.py sajat_forgalom.csv` (oszlopok: `date, interval,
channel, offered, handled, aht_actual, exception`).

## Táblák

| Lap | Szemcse | Mi van benne |
|---|---|---|
| `dim_date` | nap | év, hónap, ISO-hét, nap neve, esemény (számlakiküldés / leolvasás), kiugró nap, tény vagy előrejelzés |
| `dim_interval` | félóra | óra, napszak, rendezési sorszám |
| `fact_traffic` | nap × félóra | múltbeli forgalom: beérkezett, kezelt, tényleges kezelési idő, kiugró nap |
| `fact_plan` | nap × félóra | előrejelzés és létszámterv: Erlang, munkamennyiség-alapú, Erlang C, eltérés, beosztandó, napi átlagos terv |
| `weekday_factor` | hét napja | heti napfaktor normál napokból |
| `intraday_profile` | hét napja × félóra | napon belüli arány |
| `event_uplift` | esemény | eseményszorzó |
| `parameters` | paraméter | a számítás paraméterei és a feltételezett órabér |

## 1. Betöltés

1. **Adatok lekérése → Excel-munkafüzet** → `kapacitas_adatmodell.xlsx`.
2. Jelöld be mind a nyolc lapot → **Betöltés**.
3. Ellenőrizd a típusokat (Power Query): `date` = Dátum, a számok Egész vagy Tizedes szám. Az XLSX miatt
   ez általában magától jó, a gép nyelvi beállításától függetlenül.

## 2. Modell

**Modellnézetben** húzd be a kapcsolatokat (mind több-az-egyhez, egyirányú szűrés):

| Innen | Ide |
|---|---|
| `fact_traffic[date]` | `dim_date[date]` |
| `fact_plan[date]` | `dim_date[date]` |
| `fact_traffic[interval]` | `dim_interval[interval]` |
| `fact_plan[interval]` | `dim_interval[interval]` |

Majd:

- `dim_date` → **Megjelölés dátumtáblaként**, dátumoszlop: `date`.
- `dim_date[weekday_name]` → **Rendezés oszlop szerint**: `weekday_no`.
- `dim_interval[interval]` → **Rendezés oszlop szerint**: `sort`.
- `weekday_factor`, `intraday_profile`, `event_uplift`, `parameters`: kapcsolat nélkül, önálló táblák.

## 3. DAX-mértékek

Hozz létre egy üres `_Mértékek` táblát (Adatok megadása → üres), és vedd fel ide:

```dax
Beérkezett hívás = SUM ( fact_traffic[offered] )

Kezelt hívás = SUM ( fact_traffic[handled] )

Elhagyási arány = 1 - DIVIDE ( [Kezelt hívás], [Beérkezett hívás] )

Átlagos kezelési idő (perc) =
DIVIDE (
    SUMX ( fact_traffic, fact_traffic[aht_actual] * fact_traffic[handled] ),
    [Kezelt hívás]
)

Előrejelzett hívás = SUM ( fact_plan[contacts] )

Csúcsidei létszám = MAX ( fact_plan[rostered] )

Intervallum (óra) =
DIVIDE ( CALCULATE ( MAX ( parameters[value] ), parameters[name] = "interval_minutes" ), 60 )

Órabér (Ft) =
CALCULATE ( MAX ( parameters[value] ), parameters[name] = "hourly_cost_huf" )

Beosztott óra – félórás terv =
SUM ( fact_plan[rostered] ) * [Intervallum (óra)]

Beosztott óra – napi átlagos terv =
SUM ( fact_plan[avg_day_rostered] ) * [Intervallum (óra)]

Hiányzó óra napi átlagos tervnél =
SUMX ( fact_plan, MAX ( fact_plan[rostered] - fact_plan[avg_day_rostered], 0 ) )
    * [Intervallum (óra)]

Felesleges óra napi átlagos tervnél =
SUMX ( fact_plan, MAX ( fact_plan[avg_day_rostered] - fact_plan[rostered], 0 ) )
    * [Intervallum (óra)]

Felesleges óra költsége (Ft) =
[Felesleges óra napi átlagos tervnél] * [Órabér (Ft)]

Excel-képlet eltérése (fő·félóra) = SUM ( fact_plan[difference] )
```

Az `Órabér (Ft)` feltételezés (alapból 4500 Ft/óra munkáltatói költség); a `parameters` lapon
átírható, vagy a riportban egy „mi lenne ha” paraméterre cserélhető.

## 4. Javasolt riport, két oldal

**1. oldal – Jövő heti terv** (szeletelő: `dim_date[kind]` = előrejelzés)

- Négy kártya: *Előrejelzett hívás*, *Csúcsidei létszám*, *Hiányzó óra napi átlagos tervnél*,
  *Felesleges óra költsége (Ft)*.
- **Mátrix hőtérképként**: sorok `dim_date[date]`, oszlopok `dim_interval[interval]`, érték
  *Csúcsidei létszám*. Feltételes formázás → háttérszín, színskála. Egy pillantásra látszik, melyik
  nap melyik félórája a szűk keresztmetszet (a számlakiküldés napjai kiemelkednek).
- **Vonaldiagram**: X tengely `dim_interval[interval]`, érték `fact_plan[rostered]` (maximum) és
  `fact_plan[avg_day_rostered]` (maximum). A kettő közti rés a napi átlagra tervezés hibája.
- **Csoportosított oszlopdiagram**: X `dim_date[date]`, értékek `fact_plan[workload_method]` és
  `fact_plan[erlang_method]` (összeg): a két módszer eltérése naponként.

**2. oldal – Múltbeli forgalom** (szeletelő: `dim_date[kind]` = tény)

- **Vonaldiagram**: X `dim_date[date]`, érték *Beérkezett hívás*; a kiugró napok a
  `dim_date[exception]` jelmagyarázattal külön színt kapnak.
- **Oszlopdiagram**: `weekday_factor[weekday_name]` és `weekday_factor[factor]` (heti napfaktor).
- **Vonaldiagram**: X `intraday_profile[interval]`, érték `intraday_profile[share]`, jelmagyarázat
  `intraday_profile[weekday_name]` (napon belüli profil napok szerint).
- **Táblázat**: `event_uplift` (esemény, szorzó, napok száma), mellette *Elhagyási arány* és
  *Átlagos kezelési idő (perc)* kártya.

## Ami nincs benne

Power Apps alkalmazás és élő adatkapcsolat: a modell fájlból töltődik, frissítéskor a
`python elorejelzes.py` újrafuttatása és a Power BI **Frissítés** gombja elég.
