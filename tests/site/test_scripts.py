import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from hazelnut.crops.hazelnut import data as hd
from hazelnut.crops.hazelnut.data import INPUT_FILES
from hazelnut.site.config import CropConfig, LocalCurrency, load_crops

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def build_site_data():
    return _load("build_site_data")


@pytest.fixture
def build_workbook():
    return _load("build_workbook")


@pytest.fixture
def dirs(tiny_tables, tmp_path):
    interim, manual = tmp_path / "interim", tmp_path / "manual"
    interim.mkdir()
    manual.mkdir()
    for key, (folder, name) in INPUT_FILES.items():
        tiny_tables[key].to_csv((interim if folder == "interim" else manual) / name, index=False)
    return interim, manual, tmp_path / "out", tmp_path / "backtest"


def _argv(dirs, *extra):
    interim, manual, out, backtest = dirs
    return ["--crop", "hazelnut", "--interim", str(interim), "--manual", str(manual), "--out", str(out),
            "--backtest", str(backtest), "--today", "2008-02-15", *extra]


def test_build_site_data_exit_zero_on_good_input(build_site_data, dirs, capsys):
    assert build_site_data.main(_argv(dirs)) == 0
    out = dirs[2] / "hazelnut"
    assert json.loads((out / "manifest.json").read_text())["crop"] == "hazelnut"
    printed = capsys.readouterr().out
    assert "prices_monthly: fresh" in printed
    assert "stale" not in printed and "missing" not in printed


def test_build_site_data_exit_one_on_core_failure(build_site_data, dirs, capsys):
    for f in dirs[0].glob("*.csv"):
        f.unlink()
    assert build_site_data.main(_argv(dirs)) == 1
    assert "core outputs failed" in capsys.readouterr().out


def test_build_site_data_exit_one_on_validation_problem(build_site_data, dirs, capsys):
    argv = _argv(dirs)
    argv[argv.index("--today") + 1] = "2012-01-01"  # data far too old
    assert build_site_data.main(argv) == 1


def test_step_summary_written_when_env_set(build_site_data, dirs, tmp_path, monkeypatch):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert build_site_data.main(_argv(dirs)) == 0
    text = summary.read_text(encoding="utf-8")
    assert "| output | status |" in text
    assert "prices_monthly" in text


def test_no_summary_without_env(build_site_data, dirs, tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert build_site_data.main(_argv(dirs)) == 0


def test_build_workbook_writes_one_xlsx_per_language(build_site_data, build_workbook, dirs,
                                                     tmp_path):
    from openpyxl import load_workbook

    build_site_data.main(_argv(dirs))
    rc = build_workbook.main(["--data", str(dirs[2]), "--out", str(tmp_path / "dl")])
    assert rc == 0
    en = load_workbook(tmp_path / "dl" / "hazelnut-market-data.xlsx")
    tr = load_workbook(tmp_path / "dl" / "hazelnut-market-data-tr.xlsx")
    assert en.sheetnames[:2] == ["README", "Prices"]
    assert tr.sheetnames[:2] == ["Açıklama", "Fiyatlar"]
    assert [ws.max_row for ws in en.worksheets] == [ws.max_row for ws in tr.worksheets]
    assert tr["Fiyatlar"]["A1"].value == "Ay"


def test_build_workbook_one_language(build_site_data, build_workbook, dirs, tmp_path):
    build_site_data.main(_argv(dirs))
    rc = build_workbook.main(["--data", str(dirs[2]), "--out", str(tmp_path / "dl"),
                              "--lang", "en"])
    assert rc == 0
    assert {p.name for p in (tmp_path / "dl").iterdir()} == {
        f"{slug}-market-data.xlsx" for slug in load_crops()}


def test_build_workbook_unknown_crop(build_workbook, tmp_path):
    assert build_workbook.main(["--crop", "nope", "--data", str(tmp_path), "--out", str(tmp_path)]) == 1


def test_results_written_under_results_subfolder(build_site_data, dirs):
    real = SCRIPTS.parent / "reports" / "backtest"  # tracked in git, read-only here
    argv = _argv(dirs)
    argv[argv.index("--backtest") + 1] = str(real)
    assert build_site_data.main(argv) == 0
    assert (dirs[2] / "hazelnut" / "results" / "scoreboard_dev.csv").exists()
    assert not (dirs[2] / "hazelnut" / "scoreboard_dev.csv").exists()


def test_summary_lists_validation_problems(build_site_data, dirs, tmp_path, monkeypatch):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    argv = _argv(dirs)
    argv[argv.index("--today") + 1] = "2012-01-01"
    assert build_site_data.main(argv) == 1
    text = summary.read_text(encoding="utf-8")
    assert "Problems" in text and ("old" in text or "stale" in text)


def test_summary_says_none_when_clean(build_site_data, dirs, tmp_path, monkeypatch):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert build_site_data.main(_argv(dirs)) == 0
    assert "none" in summary.read_text(encoding="utf-8")


def test_build_results_failure_is_reported_not_raised(build_site_data, dirs, tmp_path, monkeypatch, capsys):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))

    def boom(*a, **k):
        raise RuntimeError("corrupt csv")

    monkeypatch.setattr(build_site_data, "build_results", boom)
    assert build_site_data.main(_argv(dirs)) == 1
    out = capsys.readouterr().out
    assert "prices_monthly: fresh" in out and "corrupt csv" in out
    assert "corrupt csv" in summary.read_text(encoding="utf-8")


def test_stale_output_prints_stale(build_site_data, dirs, capsys):
    assert build_site_data.main(_argv(dirs)) == 0
    (dirs[0] / "comtrade_monthly.csv").unlink()
    capsys.readouterr()
    build_site_data.main(_argv(dirs))
    assert "exports_monthly: stale" in capsys.readouterr().out


def test_row_drop_is_printed_and_summarised(build_site_data, dirs, tmp_path, monkeypatch, capsys):
    assert build_site_data.main(_argv(dirs)) == 0
    path = dirs[0] / "comtrade_monthly.csv"
    c = pd.read_csv(path)
    c[~c["month"].str.startswith("2006")].to_csv(path, index=False)  # 12 of 40 months gone
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    capsys.readouterr()
    assert build_site_data.main(_argv(dirs)) == 0
    out = capsys.readouterr().out
    assert "exports_monthly: stale" in out
    assert "NOTE: exports_monthly: row count fell" in out
    text = summary.read_text(encoding="utf-8")
    assert "### Not refreshed" in text and "exports_monthly: row count fell" in text


def _argv_no_backtest(dirs, *extra):
    argv = _argv(dirs, *extra)
    i = argv.index("--backtest")
    return argv[:i] + argv[i + 2:]


def test_backtest_defaults_to_the_crops_folder(build_site_data, dirs, monkeypatch):
    real = SCRIPTS.parent / "reports" / "backtest"
    assert hd.BACKTEST_DIR == real
    assert build_site_data.main(_argv_no_backtest(dirs)) == 0
    assert (dirs[2] / "hazelnut" / "results" / "crop_check.csv").exists()


def test_second_crop_uses_its_own_columns_and_gets_no_results(build_site_data, dirs, monkeypatch, capsys):
    def prices(tables):
        return hd.prices_monthly(tables).rename(columns={"try_kg": "inr_kg", "usd_try": "usd_inr"})

    module = SimpleNamespace(
        BUILDERS={"prices_monthly": (prices, ("giresun_price",))},
        INPUT_FILES={"giresun_price": hd.INPUT_FILES["giresun_price"]},
        PRICE_COLUMNS=("usd_kg", "inr_kg", "usd_inr"),
        CORE_OUTPUTS=("prices_monthly", "price_range", "stats"),
    )
    crop = CropConfig("pepper", "Pepper", "India", (), (), (), ("usd",), LocalCurrency("Rs", "inr_kg"))
    monkeypatch.setitem(sys.modules, "hazelnut.crops.pepper.data", module)
    monkeypatch.setattr(build_site_data, "load_crops", lambda: {"pepper": crop})
    assert build_site_data.main(_argv_no_backtest(dirs, "--crop", "pepper")) == 0
    out = dirs[2] / "pepper"
    stats = json.loads((out / "stats.json").read_text())
    assert {"inr_kg", "inr_mom"} <= set(stats) and "try_kg" not in stats
    assert stats["crop_estimate_t"] is None
    assert not (out / "results").exists()
    assert "no backtest folder" in capsys.readouterr().out
    assert not (dirs[2] / "hazelnut").exists()


def test_render_site_renders_english_before_turkish():
    # A full English render empties site/_site, Turkish tree included.
    render_site = _load("render_site")
    cmds = render_site.render_commands("quarto", ["tr", "en"])
    assert [c[-2:] for c in cmds] == [["--profile", "en"], ["--profile", "tr"]]
    assert all(c[:2] == ["quarto", "render"] and c[2].endswith("site") for c in cmds)
    assert render_site.render_commands("quarto", ["tr"]) == [cmds[1]]
    assert render_site.render_commands("quarto", ["tr"], "wheat")[0][2].endswith("wheat")


def test_render_site_deletes_what_one_crop_leaves_behind(tmp_path):
    render_site = _load("render_site")
    pages = tmp_path / "analyses"
    (pages / "trade_files").mkdir(parents=True)
    for name in ("trade.qmd", "trade.html", "own.html"):
        (pages / name).write_text("x", encoding="utf-8")
    render_site.clear_leftovers(tmp_path)
    assert sorted(p.name for p in pages.iterdir()) == ["own.html", "trade.qmd"]


def test_only_a_named_crop_may_lose_rows(capsys):
    with pytest.raises(SystemExit):
        _load("build_site_data").main(["--may-shrink", "event_effects"])
    assert "--may-shrink needs --crop" in capsys.readouterr().err


def test_render_site_moves_the_turkish_sitemap_to_the_root_robots_and_drops_root_files(tmp_path):
    render_site = _load("render_site")
    (tmp_path / "tr").mkdir()
    (tmp_path / "robots.txt").write_text("Sitemap: https://x.org/cm/sitemap.xml\n", "utf-8")
    (tmp_path / "tr" / "robots.txt").write_text("Sitemap: https://x.org/cm/tr/sitemap.xml\n", "utf-8")
    for name in ("404.html", "sitemap.xml", "index.html"):
        (tmp_path / "tr" / name).write_text("x", "utf-8")
    render_site.finish_tree(tmp_path, "tr")
    render_site.finish_tree(tmp_path, "tr")  # idempotent
    assert (tmp_path / "robots.txt").read_text("utf-8").splitlines() == [
        "Sitemap: https://x.org/cm/sitemap.xml", "Sitemap: https://x.org/cm/tr/sitemap.xml"]
    assert sorted(p.name for p in (tmp_path / "tr").iterdir()) == ["index.html", "sitemap.xml"]


def test_render_site_names_the_site_once_in_a_turkish_tab_title(tmp_path):
    render_site = _load("render_site")
    (tmp_path / "tr" / "m").mkdir(parents=True)
    home, page = tmp_path / "tr" / "index.html", tmp_path / "tr" / "m" / "methods.html"
    home.write_text("<title>Ürün Piyasaları – Ürün Piyasaları</title>", "utf-8")
    page.write_text("<title>Yöntemler – Ürün Piyasaları</title>", "utf-8")
    render_site.finish_tree(tmp_path, "tr")
    render_site.finish_tree(tmp_path, "tr")
    assert home.read_text("utf-8") == "<title>Ürün Piyasaları</title>"
    assert page.read_text("utf-8") == "<title>Yöntemler – Ürün Piyasaları</title>"


# --- check_countries.py (Ruling F1: a warning in CI, never a failure) --------------------

def _exports_csv(data_dir, partners):
    folder = data_dir / "hazelnut"
    folder.mkdir(parents=True)
    rows = "".join(f'2020-01,shelled,"{p}",1.0,2.0\n' for p in partners)
    (folder / "exports_monthly.csv").write_text(
        "month,product,partner,net_kg,fob_usd\n" + rows, encoding="utf-8")


def test_check_countries_warns_about_a_destination_without_an_entry(tmp_path, monkeypatch, capsys):
    _exports_csv(tmp_path / "data", ["Italy", "Isle of Atlantis"])
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert _load("check_countries").main([str(tmp_path / "data")]) == 0
    out = capsys.readouterr().out
    assert "::warning::" in out and "Isle of Atlantis" in out
    assert "Italy" not in out
    text = summary.read_text(encoding="utf-8")
    assert "Isle of Atlantis" in text and "1 export destination" in text


def test_check_countries_is_quiet_when_every_destination_has_an_entry(tmp_path, monkeypatch, capsys):
    _exports_csv(tmp_path / "data", ["Italy", "USA"])
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert _load("check_countries").main([str(tmp_path / "data")]) == 0
    assert "::warning::" not in capsys.readouterr().out
    assert "every export destination" in summary.read_text(encoding="utf-8")


COUNTRY_TEST = "tests/site/test_i18n.py::test_every_destination_in_the_site_data_has_a_country_entry"


def test_workflow_warns_about_countries_instead_of_failing():
    import yaml

    from tests.site import test_i18n

    workflow = SCRIPTS.parent / ".github" / "workflows" / "refresh-site.yml"
    steps = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]["build"]["steps"]
    runs = [s.get("run", "") for s in steps]
    assert hasattr(test_i18n, COUNTRY_TEST.rsplit("::", 1)[1])  # the deselected id exists
    pytest_runs = [r for r in runs if "pytest tests/site" in r]
    assert len(pytest_runs) == 2
    assert all(f"--deselect {COUNTRY_TEST}" in r for r in pytest_runs)
    # A finding checked on whatever a source serves today: a revision must not stop the site.
    crop_runs = [r for r in runs if "tests/crops" in r]
    assert crop_runs and all('-m "not committed_data"' in r for r in crop_runs)
    warn = next(i for i, r in enumerate(runs) if "scripts/check_countries.py" in r)
    gate = next(i for i, r in enumerate(runs) if "scripts/build_site_data.py" in r)
    assert warn > gate and steps[warn].get("continue-on-error") is True


def test_workflow_run_scripts_have_no_literal_escapes():
    # A literal "\n" inside a run: block reaches bash as the argument "n"
    # (it broke pytest's arguments once); line continuations must be real.
    import yaml

    workflow = SCRIPTS.parent / ".github" / "workflows" / "refresh-site.yml"
    for job in yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"].values():
        for step in job.get("steps", []):
            assert "\\n" not in step.get("run", ""), step.get("name")


def test_workflow_logs_live_forecasts_without_blocking_the_site():
    import yaml

    workflow = SCRIPTS.parent / ".github" / "workflows" / "refresh-site.yml"
    steps = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]["build"]["steps"]
    runs = [s.get("run", "") for s in steps]
    tables = next(i for i, r in enumerate(runs) if "scripts/build_tables.py" in r)
    live = next(i for i, r in enumerate(runs) if "scripts/live_forecasts.py" in r)
    gate = next(i for i, r in enumerate(runs) if "scripts/build_site_data.py" in r)
    assert tables < live < gate and steps[live].get("continue-on-error") is True
    assert "::warning::" in runs[live]  # a failure shows as a warning, not just a red step
    commit = next(r for r in runs if "git commit" in r)
    assert "git add -- site/data data/live" in commit
    assert "git diff --cached --quiet -- site/data data/live" in commit
    site_tests = next(r for r in runs if "pytest tests/site tests/crops tests/ingest" in r)
    assert "tests/test_live.py" in site_tests
