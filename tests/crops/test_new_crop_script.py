"""scripts/new_crop.py writes the pages the live crops have."""

import importlib.util

import pytest

from hazelnut.site.config import SITE_DIR, load_crops

STANDARD = "../_shared/overview.qmd"


@pytest.fixture(scope="module")
def new_crop():
    path = SITE_DIR.parent / "scripts" / "new_crop.py"
    spec = importlib.util.spec_from_file_location("new_crop", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _shared_crops():
    return [slug for slug in load_crops() if STANDARD in (SITE_DIR / slug / "index.qmd").read_text(encoding="utf-8")]


@pytest.mark.parametrize("slug", _shared_crops())
def test_the_script_writes_the_pages_this_crop_has(new_crop, slug, tmp_path):
    for path in new_crop.write_pages(slug, tmp_path):
        page = path.relative_to(tmp_path)
        assert path.read_text(encoding="utf-8") == (SITE_DIR / page).read_text(encoding="utf-8"), page


def test_a_page_is_never_overwritten(new_crop, tmp_path):
    page = tmp_path / "wheat" / "analyses" / "trade.qmd"
    page.parent.mkdir(parents=True)
    page.write_text("mine", encoding="utf-8")
    with pytest.raises(ValueError, match="trade.qmd"):
        new_crop.write_pages("wheat", tmp_path)
    assert [p for p in tmp_path.rglob("*.qmd")] == [page] and page.read_text(encoding="utf-8") == "mine"


def test_what_is_missing_is_named(new_crop, tmp_path, capsys):
    with pytest.raises(ValueError, match="no crop 'pepper'"):
        new_crop.write_pages("pepper", tmp_path)
    with pytest.raises(ValueError, match=r"hazelnut.page.name \(en\)"):
        new_crop.write_pages("hazelnut", tmp_path)  # its pages are its own, so it has no page texts
    assert new_crop.main(["pepper"]) == 1 and "pepper" in capsys.readouterr().err
