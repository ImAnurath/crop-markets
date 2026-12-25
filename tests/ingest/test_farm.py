from pathlib import Path

import pytest

from hazelnut.ingest import farm

TEXT = (Path(__file__).parent / "fixtures" / "tuik_farm.csv").read_text(encoding="utf-8-sig")
PISTACHIO = {"pistachio": "Şam Fıstığı (Antep Fıstığı)"}


def test_a_browser_download():
    rows = farm.parse(TEXT)
    wheat = rows[rows["name"] == "Durum Buğdayı"]
    assert wheat.iloc[0].to_dict() == {"date": "2005-01", "name": "Durum Buğdayı", "try_kg": 0.37}
    assert wheat["date"].iloc[-1] == "2025-12"


def test_months_without_a_price_are_absent():
    cherry = farm.parse(TEXT).query("name == 'Kiraz'")
    assert not cherry["date"].str.endswith("-01").any() and cherry["try_kg"].gt(0).all()


def test_pick_gives_the_store_layout():
    rows = farm.pick(farm.parse(TEXT), PISTACHIO)
    assert list(rows.columns) == ["date", "product", "try_kg"] and set(rows["product"]) == {"pistachio"}


def test_an_unknown_name_is_an_error_that_names_it():
    with pytest.raises(ValueError, match=r"pistachio.*Antep Fıstığı.*Şam Fıstığı \(Antep Fıstığı\)"):
        farm.pick(farm.parse(TEXT), {"pistachio": "Antep Fıstığı"})


@pytest.mark.parametrize("text", ["", "|||Sütunlar|\n", "<html></html>"])
def test_a_file_that_is_not_the_price_table_is_refused(text):
    with pytest.raises(ValueError, match="not a TÜİK farm price"):
        farm.parse(text)


@pytest.mark.parametrize("old, new", [("(Kiraz) - Kilogram", "(Kiraz) - Adet"), ("(Tl)", "(Kuruş)"), ("|2005|", "|2004|")])
def test_other_units_and_old_lira_are_refused(old, new):
    with pytest.raises(ValueError):
        farm.parse(TEXT.replace(old, new))


@pytest.mark.parametrize("region", ["Adana-1", "TR62 (Adana, Mersin)"])
def test_a_single_province_is_refused(region):
    with pytest.raises(ValueError, match=f"whole of Turkey.*{region[:5]}"):
        farm.parse(TEXT.replace("Türkiye-TR", region))
