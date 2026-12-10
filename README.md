# Kapacitástervező ügyfélszolgálathoz

Félórás bontású létszámterv egy ügyfélszolgálati előrejelzésből, két módszerrel
párhuzamosan: a táblázatokban szokásos munkamennyiség-alapú becsléssel, és
Erlang C-vel.

Webes felület (Streamlit) és parancssori eszköz ugyanarra a számítási magra.

Egyoldalas összefoglaló: [promo/Kapacitastervezo_projektlap.pdf](promo/Kapacitastervezo_projektlap.pdf)

## Miért két módszer

A munkamennyiség-alapú számítás egyszerű: a hívásszámot megszorozzuk az átlagos
kezelési idővel, elosztjuk az intervallum hosszával, majd egy feltételezett
kihasználtsággal. Ezt csinálja a legtöbb Excel-tábla.

A baj vele az, hogy a hívások nem egyenletesen érkeznek. Egy sor nem lineárisan
viselkedik: ha kicsit kevesebb ember van bent a kelleténél, a várakozási idő nem
kicsit, hanem sokkal nagyobbat ugrik. Az Erlang C ezt veszi figyelembe.

A kettő eltérése nem állandó, és nem is mindig ugyanabba az irányba mutat:

| Hívás / óra | Munkamennyiség-alapú | Erlang C | Eltérés |
|---:|---:|---:|---:|
| 20 | 3 | 4 | +1 |
| 50 | 6 | 8 | +2 |
| 100 | 12 | 14 | +2 |
| 200 | 24 | 25 | +1 |
| 400 | 48 | 46 | −2 |
| 800 | 95 | 88 | −7 |
| 1600 | 189 | 170 | −19 |

*(6 perces kezelési idő, 80% / 20 másodperc célérték, 85% feltételezett kihasználtság)*

Kis csapatnál a munkamennyiség-alapú becslés **alultervez**, mert a feltételezett
kihasználtság elérhetetlen: néhány fővel nem lehet 85%-on járatni egy sort a
célzott szolgáltatási szint mellett. Nagy csapatnál viszont **túltervez**, mert ott
az érkezések kisimulnak, és magasabb kihasználtság is tartható ugyanazzal a
szolgáltatási szinttel. Ez a sorbanállás méretgazdaságossága.

## Telepítés

```bash
pip install -r requirements.txt
```

## Webes felület

```bash
streamlit run app.py
```

Egy képernyő, három sáv:

- **Bal sáv:** előrejelzés (mintaadat, fájlfeltöltés vagy beillesztés) és a hat
  paraméter, mindegyik mellett rövid magyarázattal.
- **Fő terület:** napi összesítő négy számmal, grafikon (megkeresésszám és
  létszám közös idősoron, opcionálisan a két módszer eltérése sávként), alatta a
  részletes táblázat. Minden paraméterváltozás azonnal újraszámol.
- **Alsó sáv:** export CSV-be és XLSX-be. A fájl fejlécében szerepel a futtatás
  időpontja és minden paraméter, hogy a számítás visszakövethető legyen.

Hibás bemenetnél az alkalmazás nem számol: megmondja, melyik oszlop hiányzik,
vagy melyik sor hibás (negatív, nem szám, nem egész, duplikált intervallum).

## Parancssor

```bash
python kapacitas.py pelda_elorejelzes.csv
```

Paraméterek:

```bash
python kapacitas.py pelda_elorejelzes.csv \
    --aht 7 \          # átlagos kezelési idő, perc
    --target 15 \      # célzott válaszidő, másodperc
    --sl 0.9 \         # célzott szolgáltatási szint
    --occupancy 0.85 \ # kihasználtság a munkamennyiség-alapú módszerhez
    --shrinkage 0.25 \ # a fizetett idő nem elérhető része
    --interval 30 \    # intervallum hossza, perc
    --out terv.xlsx    # mentés CSV-be vagy XLSX-be (opcionális)
```

A bemenet két kötelező oszlopot vár: `interval` és `contacts`. Opcionális:
`channel`, `queue`. Vessző és pontosvessző elválasztó is működik.

## Példa kimenet

```
interval  contacts  erlang  workload_method  erlang_method  difference  rostered
   08:00        39     7.8               10             11           1        15
   10:30       145    29.0               35             35           0        47
   18:00        29     5.8                7              9           2        12

Összes megkeresés:              2000
Csúcsidei létszámigény:           47 fő
Leggyengébb intervallum:          12 fő
Napi átlagra tervezve:            32 fő
Csúcs és átlag különbsége:        15 fő
```

Az utolsó két sor a lényeg. Ha az egész napra egyetlen létszámmal terveznél,
a csúcson tizenöt emberrel lennél kevesebb a szükségesnél. Ezért kell
intervallumonként tervezni, nem napi átlagra.

A „napi átlagra tervezve” az átlagos intervallumterhelésre számolt Erlang C
létszám, shrinkage-dzsel.

## Fájlok

| Fájl | Mi van benne |
|---|---|
| `erlang.py` | A matematika. Függőség nélkül, hogy önmagában tesztelhető legyen. |
| `kapacitas.py` | CSV beolvasás és validálás, a terv, összesítő, export, parancssori felület. |
| `app.py` | Streamlit webes felület. |
| `test_erlang.py` | Az Erlang-mag tesztjei, köztük publikált Erlang B / C táblákkal való összevetés. |
| `test_kapacitas.py` | Validálás, terv, összesítő és export tesztjei. |
| `pelda_elorejelzes.csv` | Minta előrejelzés: egy munkanap, 2000 megkeresés. |

## Tesztek

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

41 teszt. GitHub Actions minden pusholásnál lefuttatja őket (`.github/workflows/tests.yml`).

## Megjegyzés a modellről

Az Erlang C feltételezi, hogy a hívások véletlenszerűen érkeznek, az ügyintézők
egyformák, és aki vár, az nem teszi le. A valóságban az utolsó nem igaz: a
türelmetlen hívók egy része kilép a sorból, ami csökkenti a terhelést. Erre az
Erlang A kiterjesztés való, ami ebben a változatban nincs benne.

A kimenet létszámigény intervallumonként, nem beosztás. Több készségcsoport
esetén a számítást csoportonként kell futtatni.
