from pathlib import Path

import pytest

from hazelnut.ingest import worldbank

FIXTURES = Path(__file__).parent / "fixtures"
PAGE = (FIXTURES / "worldbank_page.html").read_text(encoding="utf-8")
BOOK = (FIXTURES / "worldbank_monthly.xlsx").read_bytes()


def test_the_page_names_the_monthly_file():
    assert worldbank.file_url(PAGE).endswith("/related/CMO-Historical-Data-Monthly.xlsx")


def test_a_page_without_the_file_says_so():
    with pytest.raises(RuntimeError, match="commodity-markets.*CMO-Historical-Data-Monthly"):
        worldbank.file_url("<html></html>")


def test_prices_per_tonne_and_per_kg():
    out = worldbank.parse(BOOK, ["Cotton, A Index", "Rice, Thai 5%"])
    cotton, rice = out["Cotton, A Index"], out["Rice, Thai 5%"]
    assert cotton.iloc[-1].to_dict() == {"date": "2026-11", "value": 1.99}
    assert rice.iloc[-1].to_dict() == {"date": "2026-11", "value": pytest.approx(0.512)}


def test_a_missing_month_is_absent():
    barley = worldbank.parse(BOOK, ["Barley"])["Barley"]
    assert barley["date"].tolist() == ["2002-01", "2002-02", "2020-08"]
    assert "2002-01" not in worldbank.parse(BOOK, ["Sunflower oil"])["Sunflower oil"]["date"].tolist()


def test_an_unknown_series_is_an_error_that_names_it():
    with pytest.raises(ValueError, match="Cotton B.*Cotton, A Index"):
        worldbank.parse(BOOK, ["Cotton B"])


class Reply:
    status_code = 200

    def __init__(self, content):
        self.content, self.text = content, content.decode("utf-8", "replace")

    def raise_for_status(self):
        pass


def test_fetch_follows_the_page_to_the_file():
    class Session:
        def get(self, url, **kwargs):
            return Reply(PAGE.encode() if url == worldbank.PAGE_URL else BOOK)
    assert worldbank.parse(worldbank.download(Session()), ["Maize"])["Maize"]["value"].iloc[-1] == pytest.approx(0.2118)
