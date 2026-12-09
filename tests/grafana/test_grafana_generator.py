"""Generator dashboardów (G7-b): zgodność JSON w repo, kody statusów z dokumentu, zasada 8, opisy paneli."""
from __future__ import annotations

import json
import re

from collector.status import ERROR_CODE_NAMES, LinkStatus, MeterStatus
from grafana_support import dashboards, load_generator, targets

FORBIDDEN = re.compile(r"przewidywani\w* awari|predykcj\w* awari|predict", re.IGNORECASE)


def test_json_in_repo_equals_generator_output():
    generator = load_generator()
    for name, text in generator.render().items():
        assert (generator.OUT / f"{name}.json").read_text(encoding="utf-8") == text, f"{name}.json różni się od generatora"


def test_nine_dashboards_with_stable_uids_and_device_variables():
    dashes = dashboards()
    assert {d["uid"] for d in dashes.values()} == {"aip-przeglad", "aip-na-zywo", "aip-jakosc", "aip-energia", "aip-diagnostyka",
                                                   "aip-flota", "aip-pompa", "aip-koszty", "aip-alarmy"}
    for name, dash in dashes.items():
        names = [v["name"] for v in dash["templating"]["list"]]
        if name == "alarmy":                                         # E5-k6: wszystkie urządzenia, bez zmiennych
            assert names == [], names
        else:
            assert names[0] == {"flota": "stale_s", "pompa": "pump", "koszty": "meters"}.get(name, "device"), name
        # E5-k6: link do „Alarmy” na każdym pulpicie; E6-k8: po nim dwa linki czatu (test_chat_dashboard.py)
        assert len(dash["links"]) == 11, name
        assert dash["links"][-3]["url"] == "/d/aip-alarmy", name
        assert dash["timezone"] == "Europe/Warsaw"
        assert dash["annotations"]["list"], "brak adnotacji okien testów i przerw"


def test_status_mappings_equal_the_documented_codes():
    generator = load_generator()
    assert set(generator.CODES["link"]) == {int(s) for s in LinkStatus}
    assert set(generator.CODES["meter"]) == {int(s) for s in MeterStatus}
    assert generator.CODES["errors"] == ERROR_CODE_NAMES
    states = {p["title"]: p for d in dashboards().values() for p in d["panels"] if p["type"] == "state-timeline"}
    link = states["Łącze z PLC (link_status)"]["fieldConfig"]["defaults"]["mappings"][0]["options"]
    assert {k: v["text"] for k, v in link.items() if k != "100"} == {str(k): v for k, v in generator.CODES["link"].items()}
    error = states["Kod błędu komunikacji PLC–licznik (meter_error_code)"]["fieldConfig"]["defaults"]["mappings"][0]["options"]
    for code, name in ERROR_CODE_NAMES.items():
        assert error[str(code)]["text"] == f"{code} {name}"


def test_no_failure_prediction_wording_and_every_panel_is_described():
    for name, dash in dashboards().items():
        assert not FORBIDDEN.search(dash["title"] + dash["description"]), name
        for panel in dash["panels"]:
            assert panel["description"].strip(), f"{name}: panel bez opisu: {panel['title']}"
            assert not FORBIDDEN.search(panel["title"] + panel["description"]), panel["title"]


def test_queries_use_only_allowed_sources_and_never_write():
    forbidden = re.compile(r"\b(insert|update|delete|drop|create|alter|truncate)\b", re.IGNORECASE)
    for name, dash in dashboards().items():
        for title, target in targets(dash):
            sql = target["rawSql"]
            assert not forbidden.search(sql), f"{name}/{title}: zapytanie zmieniające dane"
            assert target["datasource"]["uid"] == "aip-timescaledb"


def test_long_ranges_use_aggregates_not_raw_measurements():
    """Panele zakresów dłuższych niż doba nie czytają `measurements` bez ograniczenia zakresu (K6-U4, plan k7)."""
    for name, dash in dashboards().items():
        if name in ("jakosc", "energia"):
            for title, target in targets(dash):
                assert "FROM measurements" not in target["rawSql"], f"{name}/{title}"


# --- poprawki wyglądu K7-V1…V15 (k7b) ----------------------------------------------------------------------------------------

def _panels():
    return {(name, p["title"]): p for name, d in dashboards().items() for p in d["panels"]}


def test_every_row_of_every_dashboard_spans_the_full_grid_width():
    """K7-V14: bez pustych miejsc po prawej."""
    for name, dash in dashboards().items():
        rows: dict[int, int] = {}
        for panel in dash["panels"]:
            pos = panel["gridPos"]
            rows[pos["y"]] = rows.get(pos["y"], 0) + pos["w"]
        assert set(rows.values()) == {24}, f"{name}: wiersze o szerokości {rows}"


def test_heatmap_uses_one_value_scale_and_its_own_time_range():
    """K7-V1: wspólna skala 0–100% dla wszystkich komórek, ciągły schemat kolorów, własny zakres czasu."""
    panel = next(p for (n, t), p in _panels().items() if t.startswith("Profil: godzina"))
    defaults = panel["fieldConfig"]["defaults"]
    assert defaults["color"]["mode"] == "continuous-blues" and defaults["min"] == 0 and defaults["max"] == 100
    assert defaults["custom"]["cellOptions"]["type"] == "color-background"
    assert "28" in panel["title"]


def test_panels_with_their_own_range_do_not_depend_on_the_dashboard_range():
    """K7C-V1 (k7d): własny zakres liczony w SQL od „teraz”. Nadpisanie `timeFrom` Grafana ignoruje przy bezwzględnym zakresie pulpitu."""
    generator = load_generator()
    panels = _panels()
    assert set(generator.OWN_RANGE_PANELS) == {
        ("energia", "Zużycie na dobę (ostatnie 14d)"), ("energia", "Profil: godzina × dzień tygodnia (ostatnie 28d)"),
        ("energia", "Moc maks. profilu"), ("energia", "Kontrola całki mocy a licznik wzorcowy (doby, ostatnie 14d)"),
        ("energia", "Energia bierna na dobę: całka i licznik (ostatnie 14d)"), ("energia", "Moc bazowa (5. percentyl nocą, ostatnie 14 nocy)")}
    for key, marker in generator.OWN_RANGE_PANELS.items():
        panel = panels[key]
        for target in panel["targets"]:
            sql = target["rawSql"]
            assert generator.OWN_RANGE_MARKER[marker] in sql, key
            assert "$__timeFilter" not in sql and "$__timeFrom" not in sql and "$__timeTo" not in sql, f"{key}: zależy od zakresu pulpitu"
        assert "timeFrom" not in panel, f"{key}: nadpisanie timeFrom jest zawodne i zbędne"
        assert "niezależnie od zakresu pulpitu" in panel["description"], key
    assert panels[("energia", "Zużycie na dobę (ostatnie 14d)")]["type"] == "barchart"      # oś kategorii, nie czasu


def test_in_progress_buckets_are_marked_and_not_counted_as_gaps():
    """K7-V3, V5, V6: wiaderko w toku liczone względem upłyniętej części; osie od zera; słupki od początku wiaderka."""
    panels = _panels()
    seconds = panels[("diagnostyka", "Sekundy bez pomiaru mocy na godzinę")]
    sql = seconds["targets"][0]["rawSql"]
    assert "least(now()" in sql and "Godzina w toku" in sql
    for key in (("energia", "Zużycie na minutę"), ("energia", "Zużycie na godzinę")):
        panel = panels[key]
        assert panel["fieldConfig"]["defaults"]["min"] == 0
        overrides = {o["matcher"]["options"]: o for o in panel["fieldConfig"]["overrides"]}
        assert any("w toku" in name or "bieżącej" in name for name in overrides)
        assert overrides["Pokrycie"]["properties"][4] == {"id": "min", "value": 0} or {"id": "min", "value": 0} in overrides["Pokrycie"]["properties"]
    hours = panels[("energia", "Zużycie na godzinę")]
    assert hours["fieldConfig"]["defaults"]["custom"]["barAlignment"] == 1


def test_empty_error_code_panel_has_a_time_field_and_a_friendly_message():
    """K7-V4: wiersz-wartownik daje pole czasu; komunikat „Brak błędów w zakresie”."""
    panel = _panels()[("diagnostyka", "Kod błędu komunikacji PLC–licznik (meter_error_code)")]
    assert "UNION ALL SELECT $__timeFrom()::timestamptz, 0" in panel["targets"][0]["rawSql"]
    assert panel["fieldConfig"]["defaults"]["noValue"] == "Brak błędów w zakresie"


def test_units_titles_and_formats_are_readable():
    """K7-V7 (jednostka var), V8 (krótkie tytuły kafelków), V9 (data bez godziny), V10, V11, V13, V15."""
    panels = _panels()
    assert "reactivevoltamp" not in json_text()
    assert panels[("na-zywo", "Moc bierna Q")]["fieldConfig"]["defaults"]["unit"] == "suffix: var"
    for (name, title), panel in panels.items():
        if panel["type"] == "stat" and panel["gridPos"]["w"] <= 6:
            assert len(title) <= 28, f"{name}/{title}: tytuł kafelka może się obcinać"
    table = panels[("przeglad", "Zużycie dziś i wczoraj")]
    assert "to_char(day" in table["targets"][0]["rawSql"]
    assert [c for c in ("Z pomiarów", "Pokrycie", "Ekstrapolacja", "Licznik") if c in table["targets"][0]["rawSql"]] == [
        "Z pomiarów", "Pokrycie", "Ekstrapolacja", "Licznik"]
    pf = panels[("na-zywo", "Współczynnik mocy PF")]["fieldConfig"]["defaults"]
    assert pf["min"] == 0 and pf["max"] == 1
    assert ("jakosc", "Współczynnik mocy PF") in panels and ("jakosc", "Stosunek mocy biernej do czynnej (Q/P)") in panels
    assert panels[("jakosc", "Odchyłka częstotliwości od znamionowej")]["fieldConfig"]["defaults"]["unit"] == "suffix: Hz"
    assert "date_trunc('minute', now())" in panels[("diagnostyka", "Wiersze na minutę w bazie")]["targets"][0]["rawSql"]


def test_line_panels_have_no_fill_so_bands_do_not_tint_the_chart():
    """K7-V11, V12: tła i wypełnienia usunięte; granice pasma jako czerwone przerywane linie."""
    for (name, title), panel in _panels().items():
        if panel["type"] == "timeseries" and panel["fieldConfig"]["defaults"]["custom"]["drawStyle"] == "line":
            assert panel["fieldConfig"]["defaults"]["custom"]["fillOpacity"] == 0, f"{name}/{title}"
    voltage = _panels()[("jakosc", "Napięcie (min, średnia, maks.)")]
    assert voltage["fieldConfig"]["overrides"][0]["properties"][1]["value"]["fixedColor"] == "red"


def json_text() -> str:
    import json

    return json.dumps(dashboards())


# --- k7c: W-1…W-9 ---------------------------------------------------------------------------------------------------------

def test_heatmap_is_single_hue_and_missing_cells_are_transparent():
    """W-1: skala sekwencyjna (bez zieleni i czerwieni), brak danych = przezroczysta komórka bez liczby."""
    panel = next(p for (n, t), p in _panels().items() if t.startswith("Profil: godzina"))
    defaults = panel["fieldConfig"]["defaults"]
    assert defaults["color"]["mode"] == "continuous-blues"
    special = defaults["mappings"][0]
    assert special["type"] == "special" and special["options"]["match"] == "null+nan"
    assert special["options"]["result"]["text"] == "" and special["options"]["result"]["color"] == "transparent"


def test_error_code_panel_shows_codes_only_during_errors_with_distinct_colours():
    """W-2: poza błędem „Brak błędu”, trzy kody w trzech kolorach."""
    panel = _panels()[("diagnostyka", "Kod błędu komunikacji PLC–licznik (meter_error_code)")]
    options = panel["fieldConfig"]["defaults"]["mappings"][0]["options"]
    assert options["0"]["text"] == "Brak błędu" and options["0"]["color"] == "green"
    colours = {options[c]["color"] for c in ("161", "162", "163")}
    assert len(colours) == 3
    sql = panel["targets"][0]["rawSql"]
    assert "interval '1 second', 0" in sql and "$__timeFrom()::timestamptz, 0" in sql


STATUS_PANELS = {"Łącze z PLC (link_status)": "wartość nieznana", "Stan licznika (meter_status)": "wartość nieznana",
                 "Kod błędu komunikacji PLC–licznik (meter_error_code)": "kod nieznany"}


def test_value_outside_the_mapping_is_red_and_named_unknown_in_every_state_panel():
    """E5-k7b (K7aV-U1, K7b-U2): kod 166 bez mapowania był zielony jak „Brak błędu”. Każdy panel stanu: za mapowaniem wartości
    czerwony zakres „wartość nieznana” / „kod nieznany” i stały czerwony kolor pola; żaden kod ≠ 0 nie ma koloru „Brak błędu”."""
    generator = load_generator()
    states = {(name, p["title"]): p for name, d in dashboards().items() for p in d["panels"] if p["type"] == "state-timeline"}
    assert {title for _, title in states} >= set(STATUS_PANELS)
    for (name, title), panel in states.items():
        defaults = panel["fieldConfig"]["defaults"]
        mappings = defaults["mappings"]
        assert mappings[0]["type"] == "value", (name, title)                 # znane wartości mają pierwszeństwo
        unknown = mappings[-1]
        assert unknown["type"] == "range", (name, title)
        low, high = unknown["options"]["from"], unknown["options"]["to"]
        assert low < 0 and high >= 65535, (name, title)                     # UINT z PLC i ujemne wartości wartowników
        assert unknown["options"]["result"]["color"] == "red", (name, title)
        assert unknown["options"]["result"]["text"] == STATUS_PANELS.get(title, generator.UNKNOWN_VALUE_TEXT), (name, title)
        assert defaults["color"] == {"mode": "fixed", "fixedColor": "red"}, (name, title)
        indexes = [o["index"] for m in mappings for o in (m["options"].values() if m["type"] == "value" else [m["options"]["result"]])]
        assert len(indexes) == len(set(indexes)), (name, title)             # review k7b C3: kolejność legendy bez kolizji
    for title in STATUS_PANELS:
        (panel,) = [p for (_, t), p in states.items() if t == title]
        options = panel["fieldConfig"]["defaults"]["mappings"][0]["options"]
        green = options["0"]["color"]
        assert green == "green", title
        assert all(o["color"] != green for code, o in options.items() if code != "0"), title
    error = states[("diagnostyka", "Kod błędu komunikacji PLC–licznik (meter_error_code)")]
    options = error["fieldConfig"]["defaults"]["mappings"][0]["options"]
    assert options["166"] == {"text": "166 kod nieznany", "color": "red", "index": options["166"]["index"]}
    assert 166 not in generator.CODES["errors"]                              # nazwa dopiero po potwierdzeniu (K7b-U3)


def test_incomplete_minute_is_not_drawn_in_the_energy_line_and_coverage_series_are_named_alike():
    """W-3, W-4: jedna nazwa i definicja pokrycia upłynionej części dla minuty, godziny i doby."""
    generator = load_generator()
    for key in (("energia", "Zużycie na minutę"), ("energia", "Zużycie na godzinę")):
        panel = _panels()[key]
        assert generator.PART in panel["targets"][0]["rawSql"] and generator.PART in panel["description"], key
    daily = _panels()[("energia", "Zużycie na dobę (ostatnie 14d)")]        # doba: pokrycie w etykiecie słupka
    assert "w toku" in daily["targets"][0]["rawSql"] and generator.PART.lower() in daily["description"]
    minute = _panels()[("energia", "Zużycie na minutę")]
    assert "THEN active_power_sum" in minute["targets"][0]["rawSql"]          # energia tylko dla pełnych minut
    assert minute["fieldConfig"]["defaults"]["unit"] == "suffix: Wh"           # bez mieszania mWh i Wh
    assert "Pokrycie doby" in _panels()[("przeglad", "Zużycie dziś i wczoraj")]["targets"][0]["rawSql"]


def test_k7c_formatting_fixes():
    """W-5 (decimals 2), W-6 (słupki), W-7 (krótkie nagłówki), W-8 (wysokość), W-9 (kolor i zapas osi pasm)."""
    panels = _panels()
    for key in (("energia", "Moc: bieżący zakres a poprzednia doba"), ("energia", "Moc: bieżący zakres a poprzedni tydzień"),
                ("energia", "Moc bazowa (5. percentyl nocą, ostatnie 14 nocy)")):
        assert panels[key]["fieldConfig"]["defaults"]["decimals"] == 2, key
    assert panels[("energia", "Moc bazowa (5. percentyl nocą, ostatnie 14 nocy)")]["type"] == "barchart"             # K8-V6: oś kategorii (nocy), nie czasu pulpitu
    control = next(p for (n, t), p in panels.items() if t.startswith("Kontrola całki mocy"))
    for header in ("Licznik [Wh]", "Ekstrap. [Wh]", "W rozdz.", "Rozdz. [Wh]", "Luki"):
        assert header in control["targets"][0]["rawSql"]
    assert panels[("na-zywo", "Wartości w oknie")]["gridPos"]["h"] >= 14
    assert panels[("jakosc", "Poza pasmem U [min]")] and panels[("energia", "Moc maks. profilu")]["gridPos"]["w"] >= 6
    for key, band in ((("jakosc", "Napięcie (min, średnia, maks.)"), "granica pasma"), (("jakosc", "Odchyłka częstotliwości od znamionowej"), "granica")):
        panel = panels[key]
        overrides = {o["matcher"]["options"]: {p["id"]: p["value"] for p in o["properties"]} for o in panel["fieldConfig"]["overrides"]}
        band_props = next(v for k, v in overrides.items() if k.startswith(".*") and band in k)
        assert band_props["color"]["fixedColor"] == "red" and band_props["custom.lineWidth"] == 2
        hidden = overrides["Zakres osi.*"]
        assert hidden["custom.hideFrom"] == {"legend": True, "tooltip": True, "viz": False} and hidden["custom.lineWidth"] == 0
        assert "Zakres osi (góra)" in panel["targets"][0]["rawSql"] and "Zakres osi (dół)" in panel["targets"][0]["rawSql"]


# --- E2-PLC2, krok 2: panele mapy v2 ---------------------------------------------------------------------------------------

V2_PANELS = [
    ("na-zywo", "THD napięcia"), ("na-zywo", "THD prądu"), ("na-zywo", "Kąt U–I"), ("na-zywo", "Temperatura licznika"),
    ("na-zywo", "THD napięcia (THD U)"), ("na-zywo", "THD prądu (THD I)"),
    ("jakosc", "THD napięcia (THD U)"), ("jakosc", "THD prądu (THD I)"), ("jakosc", "Kąt U–I"),
    ("diagnostyka", "Temperatura licznika"), ("diagnostyka", "Temperatura licznika [°C]"),
    ("diagnostyka", "Czas pracy licznika"), ("diagnostyka", "Czas pracy licznika [dni]"),
]


def test_v2_panels_exist_and_show_no_data_before_v2_instead_of_zero():
    """Brak wartości przed mapą v2 = brak danych: zapytania bez COALESCE i filtr po liczności, komunikat dla pustych paneli."""
    panels = _panels()
    for key in V2_PANELS:
        panel = panels[key]
        expected = "Brak danych (mapa v1) albo wielkość nie symulowana" if panel["type"] == "timeseries" and key[0] == "na-zywo" \
            else "Brak danych (mapa v1)"                                     # E3-k8 W3: wykresy „Licznika na żywo” – oba powody
        assert panel["fieldConfig"]["defaults"].get("noValue") == expected, key
        for target in panel["targets"]:
            assert "COALESCE" not in target["rawSql"].upper(), key
    for key in (("jakosc", "THD napięcia (THD U)"), ("jakosc", "THD prądu (THD I)"), ("jakosc", "Kąt U–I"), ("diagnostyka", "Temperatura licznika [°C]")):
        assert "_n > 0" in panels[key]["targets"][0]["rawSql"], key


def test_pf_panel_has_the_cos_phi_series_and_explains_the_difference():
    panel = _panels()[("jakosc", "Współczynnik mocy PF")]
    assert "phase_cos_sum" in panel["targets"][1]["rawSql"] and 'AS "cos φ"' in panel["targets"][1]["rawSql"]
    assert "PF = cos φ / √(1 + THD_I²)" in panel["description"] and "0,37" in panel["description"] and "0,64" in panel["description"]


def test_angle_description_states_only_what_was_measured():
    """U-1 z review: bez ogólnego „ujemny = pojemnościowy” jako cechy licznika."""
    for key in (("jakosc", "Kąt U–I"), ("na-zywo", "Kąt U–I")):
        description = _panels()[key]["description"]
        assert "Q < 0" in description and "25.11.2026" in description and "nie jest potwierdzona" in description
        assert "ujemny = pojemnościowy" not in description


def test_thd_current_has_no_thresholds_and_warns_about_small_current():
    panel = _panels()[("jakosc", "THD prądu (THD I)")]
    assert "niepewna" in panel["description"] and "thresholds" not in panel["fieldConfig"]["defaults"]
    assert "thresholds" not in _panels()[("diagnostyka", "Temperatura licznika")]["fieldConfig"]["defaults"]


def test_reactive_energy_panels_describe_the_resolution_and_use_the_view():
    panels = _panels()
    hourly = panels[("energia", "Energia bierna z mocy (całka Q, godziny)")]
    daily = panels[("energia", "Energia bierna na dobę: całka i licznik (ostatnie 14d)")]
    # panele czytają agregat godzinny wprost (dawny widok reactive_1h_calc usunięty w 018, E4-k6): zapytania bez przeglądania całej historii
    assert "energy_ext_1h" in hourly["targets"][0]["rawSql"] and "energy_ext_1h" in daily["targets"][0]["rawSql"]
    assert "reactive_1h_calc" not in hourly["targets"][0]["rawSql"] and "reactive_1h_calc" not in daily["targets"][0]["rawSql"]
    assert "interval '17 days'" in daily["targets"][0]["rawSql"]                    # zapas 3 dni na poprzednie wiaderko licznika
    assert "100 varh" in daily["description"] and "11 godzin" in daily["description"] and "Q < 0" in daily["description"]
    assert daily["type"] == "barchart"


def test_rows_per_minute_description_uses_the_v2_model():
    description = _panels()[("diagnostyka", "Wiersze na minutę w bazie")]["description"]
    assert "13 wierszy na sekundę przy mapie v1" in description and "20 przy mapie v2" in description and "1 200 na minutę" in description


# --- k8c: K8-V1 (oś stanów po luce), K8-V2 (pełne nazwy kafelków), K8-V3 (tabela bez przewijania) ------------------------------

# K6-U4: najpierw wielkości symulowane (U, I, P, Q, PF), potem w wierszu zwiniętym S, f i mapa v2
LIVE_TILE_TITLES = ["Napięcie U", "Prąd I", "Moc czynna P", "Moc bierna Q", "Współczynnik mocy PF", "Moc pozorna S", "Częstotliwość f",
                    "THD napięcia", "THD prądu", "Kąt U–I", "Temperatura licznika"]


def test_live_tiles_have_full_names_and_fit_their_width():
    """K8-V2: tytuły kafelków to pełne nazwy z symbolem; długość mieści się w najwęższym kafelku (3 z 24 kolumn)."""
    dash = dashboards()["na-zywo"]
    tiles = [p for p in dash["panels"] if p["type"] == "stat"]
    assert [p["title"] for p in tiles] == LIVE_TILE_TITLES
    for tile in tiles:
        width_cols = tile["gridPos"]["w"]
        assert len(tile["title"]) <= 4 + width_cols * 6, f"{tile['title']}: za długi dla {width_cols} kolumn"


def test_live_values_table_height_fits_all_rows_without_scrolling():
    """K8-V3: wysokość panelu dobrana do liczby wierszy (nagłówek + wiersze po 36 px + tytuł i marginesy)."""
    import re

    panel = _panels()[("na-zywo", "Wartości w oknie")]
    sql = panel["targets"][0]["rawSql"]
    metrics = re.search(r"metric IN \(([^)]*)\)", sql).group(1).split(",")
    needed_px = (len(metrics) + 1) * 36 + 56
    height_px = panel["gridPos"]["h"] * 30 + (panel["gridPos"]["h"] - 1) * 8
    assert len(metrics) == 11 and height_px >= needed_px, (len(metrics), height_px, needed_px)


def test_state_timeline_query_returns_to_the_state_after_a_gap():
    """K8-V1: wiersz stanu także dla pierwszego wiersza po luce, gdy wartość się nie zmieniła (0 -> 0)."""
    for title in ("Łącze z PLC (link_status)", "Stan licznika (meter_status)"):
        sql = _panels()[("diagnostyka", title)]["targets"][0]["rawSql"]
        assert "time - prev_time > make_interval(secs => $stale_s)" in sql and "prev IS DISTINCT FROM value" in sql, title


# --- k8c: K8-V5 (etykiety osi energii biernej), K8-V6 (moc bazowa z własnym zakresem), K8-V7 (profil bez przewijania) ------------

def test_reactive_daily_axis_labels_are_text_and_the_meter_series_is_explained():
    """K8-V5: etykieta doby nie może wyglądać jak liczba („23.11” -> „23.1 varh”); opis wyjaśnia pustą serię licznika."""
    panel = _panels()[("energia", "Energia bierna na dobę: całka i licznik (ostatnie 14d)")]
    sql = panel["targets"][0]["rawSql"]
    assert "|| ' ' || CASE extract(isodow FROM day)" in sql and "to_char(day, 'DD.MM')" in sql
    assert "10:43 UTC" in panel["description"] and "n4" in panel["description"] and "pusta" in panel["description"]
    assert panel["fieldConfig"]["defaults"]["unit"] == "suffix: varh"                  # jednostka na osi wartości, nie kategorii


def test_base_power_is_a_barchart_over_the_last_nights_independent_of_the_dashboard_range():
    """K8-V6: tytuł z zakresem, SQL od „teraz”, etykiety tekstowe (dzień tygodnia)."""
    panel = _panels()[("energia", "Moc bazowa (5. percentyl nocą, ostatnie 14 nocy)")]
    sql = panel["targets"][0]["rawSql"]
    assert panel["type"] == "barchart" and "ostatnie 14 nocy" in panel["title"]
    assert "$__timeFilter" not in sql and "extract(hour FROM bucket AT TIME ZONE 'Europe/Warsaw') < 5" in sql
    assert "niezależnie od zakresu pulpitu" in panel["description"]


def test_profile_table_fits_all_seven_days_without_horizontal_scrolling():
    """K8-V7: wąskie kolumny (8 kolumn: godzina + 7 dni): minWidth <= 60 px, łącznie <= 480 px, mieści się w panelu 18 z 24 kolumn."""
    panel = next(p for (n, t), p in _panels().items() if t.startswith("Profil: godzina"))
    custom = panel["fieldConfig"]["defaults"]["custom"]
    assert custom["minWidth"] <= 60 and custom["minWidth"] * 8 <= 480
    sql = panel["targets"][0]["rawSql"]
    assert all(f'AS "{name}"' in sql for name in ("Pon", "Wt", "Śr", "Czw", "Pt", "Sob", "Niedz"))


# --- E3-k6: Flota i Pompa ------------------------------------------------------------------------------------------------------

# Odcisk paneli, zmiennych (bez $device) i adnotacji dashboardów etapu 2 przed k6 (8228332): k6 zmienia w nich tylko etykietę
# listy $device i linki nawigacji (K6-U2), więc zapytania i wyniki dla Findera i PLC są bez zmian.
# E3-k8 W3: „Przegląd” i „Licznik na żywo” zmienione celowo (gałęzie dla liczników sim; wyniki Findera bez zmian – test paneli
# test_k8_w3_finder_results_are_unchanged_by_the_simulator_branches). Pozostałe trzy bez zmian od etapu 2.
# Odcisk zapytań „Przeglądu” i „Licznika na żywo” sprzed W3 (rawSql paneli z 169bee7, 15 zapytań): część „real” po W3 musi się z nim zgadzać.
PRE_W3_REAL_SQL = "eed24a0999c8dcf4"
# E4-k6: energia – tylko opis panelu energii biernej (widok reactive_1h_calc usunięty, 018); na-zywo – K6-U4 (wiersz zwinięty,
# kolejność kafelków; zapytania bez zmian – test SIM_AWARE niżej). Odcisk liczony po spłaszczeniu wierszy (grafana_support.dashboards).
STAGE2_FINGERPRINTS = {"diagnostyka": "59a7368a9320a257", "energia": "b9c41b0459c10263", "jakosc": "da5fcdfc957c9cf5",
                       "na-zywo": "40d0237f8f2df634", "przeglad": "6e6a44fe63b6eb5f"}


def test_stage2_dashboards_change_only_the_device_label_and_links():
    import hashlib
    import json

    generator = load_generator()
    recoloured = []
    for name, expected in STAGE2_FINGERPRINTS.items():
        dash = dashboards()[name]
        rest = [v for v in dash["templating"]["list"] if v["name"] != "device"]
        # E5-k6c: kafelki z kilkoma progami mają kolor z progów (wcześniej palette-classic ignorował progi). Odcisk liczony po
        # cofnięciu TYLKO tej zmiany – zgodność z odciskiem sprzed k6c = zapytania, progi i reszta paneli bez zmian.
        panels = json.loads(json.dumps(dash["panels"]))
        for panel in panels:
            defaults = panel.get("fieldConfig", {}).get("defaults", {})
            if (panel.get("type") == "stat" and defaults.get("color") == {"mode": "thresholds"}
                    and len((defaults.get("thresholds") or {}).get("steps") or []) > 1):
                defaults["color"] = {"mode": "palette-classic"}
                recoloured.append((name, panel["title"]))
                if defaults.get("mappings") == generator.NO_READING_MAP:      # k6c W1: brak odczytu > 1 h na czerwono
                    del defaults["mappings"]
                    recoloured.append((name, "brak odczytu: " + panel["title"]))
            # E5-k7a: D1 – kolory w opisie „Wieku”; S3 – tekst zamiast „Brak danych” przy zakresie > 24 h (zapytanie bez zmian)
            if panel.get("description", "").endswith(generator.AGE_COLOURS_NOTE):
                panel["description"] = panel["description"][:-len(generator.AGE_COLOURS_NOTE)]
                recoloured.append((name, "opis: " + panel["title"]))
            if defaults.get("noValue") == generator.ONLY_24H:
                del defaults["noValue"]
                recoloured.append((name, "brak wartości: " + panel["title"]))
            # E5-k7b (K7b-U2, review k7b W1 – także kafelki stanu „Przeglądu”): panele stanu – czerwona „wartość nieznana” za mapowaniem wartości i stały czerwony kolor pola;
            # kod błędu: „166 kod nieznany” i zdanie w opisie. Cofnięte tylko te zmiany – reszta jak przed k7b.
            if panel.get("type") in ("state-timeline", "stat") and defaults.get("color") == {"mode": "fixed", "fixedColor": "red"}:
                unknown = defaults["mappings"].pop()
                assert unknown["type"] == "range" and unknown["options"]["result"]["color"] == "red", panel["title"]
                defaults["color"] = {"mode": "palette-classic"}
                recoloured.append((name, "wartość nieznana: " + panel["title"]))
                if generator.UNKNOWN_CODE_NOTE in panel["description"]:
                    panel["description"] = panel["description"].replace(generator.UNKNOWN_CODE_NOTE, "", 1)
                    for code in generator.UNNAMED_ERROR_CODES:
                        del defaults["mappings"][0]["options"][str(code)]
                    recoloured.append((name, "kod nieznany: " + panel["title"]))
        digest = hashlib.sha256(json.dumps([panels, rest, dash["annotations"]], sort_keys=True, ensure_ascii=False)
                                .encode()).hexdigest()[:16]
        assert digest == expected, f"{name}: zmieniły się panele etapu 2"
    assert set(recoloured) == {("jakosc", "Poza pasmem U [min]"), ("przeglad", "Epizody błędu licznika dziś"),
                               ("przeglad", "Pokrycie danych od północy"), ("przeglad", "Wiek ostatniego odczytu"),
                               ("przeglad", "brak odczytu: Wiek ostatniego odczytu"), ("przeglad", "opis: Wiek ostatniego odczytu"),
                               ("diagnostyka", "brak wartości: Wiersze na minutę w bazie"),
                               ("diagnostyka", "wartość nieznana: Łącze z PLC (link_status)"),
                               ("diagnostyka", "wartość nieznana: Stan licznika (meter_status)"),
                               ("przeglad", "wartość nieznana: Stan licznika"), ("przeglad", "wartość nieznana: Stan PLC"),
                               ("diagnostyka", "wartość nieznana: Kod błędu komunikacji PLC–licznik (meter_error_code)"),
                               ("diagnostyka", "kod nieznany: Kod błędu komunikacji PLC–licznik (meter_error_code)")} \
        and len(recoloured) == 13
    for name in STAGE2_FINGERPRINTS:
        device = dashboards()[name]["templating"]["list"][0]
        assert device["query"].startswith("SELECT device_id AS __value, " + generator.SIM_LABEL + " AS __text"), name


def test_simulation_mark_comes_from_the_source_column_not_from_device_names():
    """S10, zasada 3: dopisek SYMULACJA tylko z devices.source; generator nie zna żadnych identyfikatorów ani nazw urządzeń."""
    generator = load_generator()
    text = (generator.ROOT / "generate.py").read_text(encoding="utf-8")
    # E5-k7a: rodzaje okien `data_windows` z migracji (tabela „Okna danych w zakresie”) to nie identyfikatory urządzeń
    for kind in ("sim_reset", "sim_backfill"):
        assert f'"{kind}":' in text, kind
        text = text.replace(f'"{kind}":', '"":')
    for word in ("sim_", "finder", "Pasteryzator", "P-101", "Pompa P"):
        assert word not in text, word
    assert "source = 'sim'" in generator.SIM_LABEL
    for name in ("flota", "pompa"):
        dash = dashboards()[name]
        assert dash["panels"][0]["type"] == "text" and generator.SIM_MARK in dash["panels"][0]["options"]["content"]
    fleet = dashboards()["flota"]
    for title, target in targets(fleet):
        if "metric" in target["rawSql"] or "Urządzenie" in target["rawSql"]:
            assert "d.source = 'sim'" in target["rawSql"], title


def test_pump_panels_use_the_minute_aggregate_and_running_minutes_for_vibration():
    generator = load_generator()
    pump = dashboards()["pompa"]
    for title, target in targets(pump):
        sql = target["rawSql"]
        assert "measurements" not in sql, title
        if re.search(r"\b(events|trend_daily|anomaly_scores)\b", sql):      # E5-k6: wyniki oceny stanu (test_grafana_alarms.py)
            assert "'$pump'" in sql, title
            continue
        assert "FROM pump_1m_calc" in sql, title
        assert "'$pump'" in sql, title
        if "vibration" in sql:
            assert "running" in sql, f"{title}: drgania tylko z minut pracy (K4-D2)"
    trend = next(p for p in pump["panels"] if p["title"].startswith("Trend drgań"))
    sql = trend["targets"][0]["rawSql"]
    assert generator.TREND_MARKER in sql and "$__timeFilter" not in sql and "niezależnie od zakresu pulpitu" in trend["description"]
    # E5-k6: progi i szacowana liczba dni są już na pulpicie (D11) – sprawdza je test_grafana_alarms.py


def test_fleet_long_ranges_read_aggregates():
    for title, target in targets(dashboards()["flota"]):
        sql = target["rawSql"]
        if "FROM measurements" in sql:
            assert "interval '1 hour'" in sql and "$__timeFilter" not in sql, f"{title}: surowe dane tylko z ostatniej godziny"


def test_k6b_visual_fixes():
    """K6R-V1, V2, V4, V5, V6 (przegląd zrzutów k6)."""
    generator = load_generator()
    fleet, pump = dashboards()["flota"], dashboards()["pompa"]
    trend = next(p for p in pump["panels"] if p["title"].startswith("Trend drgań"))
    # V1: oś 90 dni; od k7a (S2) z danych (panel „trend”), bo `timeFrom` przy zakresie bezwzględnym nie działał (zrzut 04)
    assert trend["type"] == "trend" and "timeFrom" not in trend and generator.TREND_MARKER in trend["targets"][0]["rawSql"]
    assert "także po zaznaczeniu fragmentu wykresu" in trend["description"]
    fresh = next(p for p in fleet["panels"] if p["title"] == "Świeżość danych w czasie")["targets"][0]["rawSql"]
    assert "(SELECT min(x.bucket) FROM energy_1h x WHERE x.device_id = d.device_id) AS first_h" in fresh   # V2: raz na urządzenie
    assert "WHEN f.first IS NULL OR b.t + s.step <= f.first THEN NULL" in fresh and "f AS MATERIALIZED" in fresh   # raz, nie w każdym wierszu osi
    for dash in (fleet, pump):
        banner = next(p for p in dash["panels"] if p["type"] == "text")
        assert banner["gridPos"]["h"] >= 3 and len(banner["options"]["content"]) <= 130                      # V4: bez przewijania
    units = {json.dumps(p["fieldConfig"], ensure_ascii=False) for p in pump["panels"] + fleet["panels"]}
    assert not any('"rpm"' in u or '"kwatth"' in u for u in units)                                         # V5, V6
    speed = [p for p in pump["panels"] if p["title"] in ("Obroty", "Obroty teraz")]
    assert len(speed) == 2 and all(p["fieldConfig"]["defaults"]["unit"] == "suffix: obr/min" for p in speed)
    table = next(p for p in fleet["panels"] if p["title"] == "Liczniki floty")
    energy = next(o for o in table["fieldConfig"]["overrides"] if o["matcher"]["options"] == "Energia od północy")
    assert {"id": "unit", "value": "suffix: kWh"} in energy["properties"] and {"id": "decimals", "value": 3} in energy["properties"]
    for title in ("Udział w energii zakresu", "Świeżość danych w czasie"):                                  # V3: etykiety osi z odstępem
        sql = next(p for p in fleet["panels"] if p["title"] == title)["targets"][0]["rawSql"]
        assert generator.D_AXIS_LABEL in sql, title


# --- E3-k8: W1 (wysokość tabeli floty z configu), W2 (skala pompy przy postoju, tekst bez minut pracy) --------------------------

def test_k8_fleet_table_height_follows_the_meter_count_in_the_config():
    """W1: nagłówek + jeden wiersz na licznik z config/devices.yaml, bez przewijania (36 px na wiersz, 56 px tytuł i marginesy)."""
    generator = load_generator()
    meters = generator.meter_count(generator.load_devices())
    table = next(p for p in dashboards()["flota"]["panels"] if p["title"] == "Liczniki floty")
    h = table["gridPos"]["h"]
    assert meters == 5 and h == generator.table_height(meters)
    assert h * 30 + (h - 1) * 8 >= (meters + 1) * 36 + 56 > (h - 1) * 30 + (h - 2) * 8      # mieści się i nie jest za wysoka
    assert generator.table_height(10) > generator.table_height(5)


def test_k8_pump_axis_scales_come_from_the_pump_model_in_the_config():
    """W2: softMax osi z parametrów modelu pompy (zasada 3), zaokrąglony w górę do „ładnej” wartości."""
    generator = load_generator()
    assert [generator.nice_ceil(v) for v in (2950, 21, 40, 7.0, 3000)] == [3000, 25, 45, 7.5, 3500]
    scales = generator.pump_scales(generator.load_devices())
    assert scales == {"speed": 3000, "current": 25, "flow": 45, "vibration": 7.5}
    assert generator.pump_scales([{"kind": "pump", "id": "real_pump"}]) == {}               # pompa bez modelu: oś z danych
    assert generator.pump_scales([{"kind": "pump", "model": {"speed_rpm": 0, "current_a": -1}}]) == {}   # ≤ 0: bez skali, bez błędu
    two = generator.pump_scales([{"kind": "pump", "model": {"speed_rpm": 1450}}, {"kind": "pump", "model": {"speed_rpm": 2950}}])
    assert two == {"speed": 3000}                                                           # kilka pomp: największa skala
    pump = {p["title"]: p for p in dashboards()["pompa"]["panels"]}
    expected = {"Drgania – minuty pracy": 7.5, "Obroty": 3000, "Prąd silnika": 25, "Przepływ": 45}
    for title, soft_max in expected.items():
        assert pump[title]["fieldConfig"]["defaults"]["custom"]["axisSoftMax"] == soft_max, title
    # E5-k6: oś temperatury sięga linii alarmu krytycznego (85 °C z bloku `condition`), nie skali modelu
    assert pump["Temperatura łożyska"]["fieldConfig"]["defaults"]["custom"]["axisSoftMax"] == generator.nice_ceil(85 * 1.1)


def test_k8_minute_vibration_shows_a_text_instead_of_an_empty_grid_without_running_minutes():
    """W2: bez minuty pracy w zakresie zapytanie nie zwraca wierszy (EXISTS), panel pokazuje noValue."""
    generator = load_generator()
    panel = next(p for p in dashboards()["pompa"]["panels"] if p["title"] == "Drgania – minuty pracy")
    sql = panel["targets"][0]["rawSql"]
    assert "AND EXISTS (SELECT 1 FROM pump_1m_calc r WHERE $__timeFilter(r.bucket) AND r.device_id = '$pump' AND r.running)" in sql
    assert panel["fieldConfig"]["defaults"]["noValue"] == generator.NO_RUN_TEXT == "Brak minut pracy w zakresie"
    assert generator.NO_RUN_TEXT in panel["description"]


# --- E3-k8 W3: dashboardy etapu 2 dla urządzeń symulatora ------------------------------------------------------------------------

def test_k8_w3_real_only_lists_and_sim_states_in_overview_and_live():
    generator = load_generator()
    dashes = dashboards()
    for name in ("jakosc", "diagnostyka"):                                         # tylko pomiary prawdziwe
        assert dashes[name]["templating"]["list"][0]["query"].endswith("AND enabled AND source = 'real' ORDER BY 1"), name
    for name in ("przeglad", "na-zywo", "energia"):
        assert "source = 'real'" not in dashes[name]["templating"]["list"][0]["query"], name
    overview = {p["title"]: p for p in dashes["przeglad"]["panels"]}
    tile = overview["Stan licznika"]["fieldConfig"]["defaults"]["mappings"][0]["options"]
    assert tile["102"]["text"] == "Aktualne (SYMULACJA)" and tile["103"]["text"] == "Brak danych (SYMULACJA)"
    assert overview["Stan PLC"]["fieldConfig"]["defaults"]["mappings"][0]["options"]["104"]["text"] == "nie dotyczy (SYMULACJA)"
    episodes = overview["Epizody błędu licznika dziś"]["fieldConfig"]["defaults"]["mappings"][0]["options"]
    assert list(episodes) == ["-1"]                                    # liczba epizodów >= 0: wartownik bez kolizji z Finderem
    for name in ("jakosc", "diagnostyka"):
        assert dashes[name]["templating"]["list"][0]["allowCustomValue"] is False, name
    assert "104" not in json.dumps(dashes["diagnostyka"]["panels"][0]["fieldConfig"])            # LINK_MAP etapu 2 bez zmian
    live = {p["title"]: p for p in dashes["na-zywo"]["panels"] if p["type"] in ("stat", "table")}      # kafelki i tabela
    for title in ("Moc pozorna S", "Częstotliwość f", "THD napięcia", "Kąt U–I", "Temperatura licznika", "Wartości w oknie"):
        assert live[title]["fieldConfig"]["defaults"]["mappings"] == generator.NOT_SIMULATED_MAP, title
        assert "Nie symulowane" in live[title]["description"], title
    charts = [p for p in dashes["na-zywo"]["panels"] if p["type"] == "timeseries"]
    assert charts and all(p["fieldConfig"]["defaults"]["noValue"] == generator.CHART_NO_DATA for p in charts)
    # każde zmienione zapytanie zawiera dawne zapytanie (część „real”) bez zmian
    generator.overview(), generator.live()
    by_uid = {"aip-przeglad": "przeglad", "aip-na-zywo": "na-zywo"}
    assert len(generator.SIM_AWARE) == 3 + 11 + 1
    # część „real” = zapytania sprzed W3 (odcisk rawSql z e8508b8, przed zmianą); dowód, że Finder dostaje dawne zapytania
    import hashlib
    reals = json.dumps(sorted((k[0], k[1], " ".join(v.split())) for k, v in generator.SIM_AWARE.items()), ensure_ascii=False)
    assert hashlib.sha256(reals.encode()).hexdigest()[:16] == PRE_W3_REAL_SQL
    for (uid, title), real in generator.SIM_AWARE.items():
        sql = next(p for p in dashes[by_uid[uid]]["panels"] if p["title"] == title and p["type"] != "timeseries")["targets"][0]["rawSql"]
        assert " ".join(real.removesuffix(" ORDER BY 1").split()) in sql, (uid, title)


def test_k6_u4_live_meter_hides_non_simulated_quantities_in_a_collapsed_row():
    """K6-U4 (Grzegorz): S, f, THD U, THD I, kąt U–I i temperatura – kafelki i wykresy w wierszu „Jakość zasilania i diagnostyka
    licznika”, domyślnie zwiniętym; nic nie usunięte (Finder widzi je po rozwinięciu), tabela „Wartości w oknie” bez zmian."""
    import json

    generator = load_generator()
    raw = json.loads((generator.OUT / "na-zywo.json").read_text(encoding="utf-8"))
    rows = [p for p in raw["panels"] if p["type"] == "row"]
    assert len(rows) == 1 and rows[0]["title"] == "Jakość zasilania i diagnostyka licznika" and rows[0]["collapsed"] is True
    hidden = {p["title"] for p in rows[0]["panels"]}
    visible = {p["title"] for p in raw["panels"] if p["type"] != "row"}
    assert hidden == {"Moc pozorna S", "Częstotliwość f", "THD napięcia", "THD prądu", "Kąt U–I", "Temperatura licznika",
                      "THD napięcia (THD U)", "THD prądu (THD I)"}
    assert visible == {"Napięcie U", "Prąd I", "Moc czynna P", "Moc bierna Q", "Współczynnik mocy PF", "Wartości w oknie"}
    assert rows[0]["gridPos"]["y"] > max(p["gridPos"]["y"] for p in raw["panels"] if p["type"] != "row")    # wiersz na dole
    assert min(p["gridPos"]["y"] for p in rows[0]["panels"]) > rows[0]["gridPos"]["y"]

