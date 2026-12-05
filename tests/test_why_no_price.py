"""Why-no-price report and the bulk price-drop alert (Brenen, Dec 5, 2026)."""
import json

import pytest

import build_inventory as bi
import sample_export as sx

FRESH = "2026-12-04T14:23:00Z"
NOW = "2026-12-04T15:00:00Z"
CONFIG = {"price_disclaimer": "Fine print.", "dealer_site": {"admin_fee": 620}}
SITE_HEADERS = ["stock_number", "year", "make", "model", "trim", "condition", "price"]
DC_HEADERS = ["Vehicle", "Sold", "Delivered", "Trim", "Stock Number", "Pricing", "Msrp", "Leads",
              "Deals", "Age"]
#            stock      website  DriveCentric
CARS = [("CP60001", "30620", "30000"),   # used, fee added: price shown
        ("CP60002", "25000", "25000"),   # used, website equals DC: no fee added
        ("CP60003", "41000", "40000"),   # used, website $380 higher than DC + fee
        ("CP60004", "", "19000"),        # used, no website price
        ("C51001", "60000", "60500"),    # new, website $500 lower
        ("C51002", "70000", "")]         # new, no DriveCentric price


def write_inputs(tmp_path, cars=CARS):
    sx.write_csv(tmp_path / "store.csv", SITE_HEADERS,
                 [[s, "2024", "Cadillac", "XT5", "Luxury", "Used" if s.startswith("CP") else "New", w]
                  for s, w, _ in cars])
    sx.write_csv(tmp_path / "dc.csv", DC_HEADERS,
                 [["2024 Cadillac XT5", "No", "No", "Luxury", s, d, "99999", "7", "1", "12"]
                  for s, _, d in cars])
    (tmp_path / "cfg.json").write_text(json.dumps(CONFIG))


def run(tmp_path, *extra):
    return bi.main([str(tmp_path / "store.csv"), "--dc-export", str(tmp_path / "dc.csv"),
                    "--config", str(tmp_path / "cfg.json"), "--out", str(tmp_path / "inv.json"),
                    "--photos", str(tmp_path / "p"), "--exclude", str(tmp_path / "x.txt"),
                    "--prices", str(tmp_path / "none.json"), "--site-checked-at", FRESH,
                    "--now", NOW, *extra])


@pytest.fixture(autouse=True)
def no_actions_env(monkeypatch):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)


def test_each_hidden_price_says_which_side_is_off(tmp_path):
    write_inputs(tmp_path)
    assert run(tmp_path, "--price-report", str(tmp_path / "summary.md")) == 0
    md = (tmp_path / "summary.md").read_text()
    assert "1 of 6 cars show a price; 5 say \"Text me for price\"" in md
    rows = {line.split(" | ")[0].strip("| "): line for line in md.splitlines() if line.startswith("| C")}
    assert set(rows) == {"CP60002", "CP60003", "CP60004", "C51001", "C51002"}   # CP60001 is priced
    assert "website equals DriveCentric (no $620 fee added)" in rows["CP60002"]
    assert "$25,000 | $25,000" in rows["CP60002"]
    assert "website is $380 higher than DriveCentric + $620 fee" in rows["CP60003"]
    assert "no price on the dealer website" in rows["CP60004"]
    assert "website is $500 lower than DriveCentric |" in rows["C51001"]        # no fee on new
    assert "no price in DriveCentric" in rows["C51002"]


def test_report_holds_no_msrp_leads_deals_or_age(tmp_path):
    write_inputs(tmp_path)
    run(tmp_path, "--price-report", str(tmp_path / "summary.md"))
    md = (tmp_path / "summary.md").read_text().lower()
    assert "99,999" not in md and "99999" not in md                            # Msrp value
    assert "msrp" not in md and "lead" not in md and " deals" not in md and "age" not in md
    rows = bi.merge_dc(bi.read_export(tmp_path / "store.csv"), bi.read_export(tmp_path / "dc.csv"))[0]
    _, report = bi.build(rows, config=CONFIG, site_checked_at=FRESH, now=bi.parse_time(NOW))
    for item in report["no_price"]:                                           # nothing else is carried
        assert set(item) == {"stock", "car", "condition", "reason", "site", "dc", "fee"}


def test_report_goes_to_the_actions_summary_by_default(tmp_path, monkeypatch):
    write_inputs(tmp_path)
    summary = tmp_path / "step_summary.md"
    summary.write_text("### earlier step\n")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert run(tmp_path) == 0
    text = summary.read_text()
    assert text.startswith("### earlier step\n") and "### Why no price" in text  # appended


def test_report_is_refused_inside_the_public_repo(tmp_path, capsys):
    write_inputs(tmp_path)
    inside = bi.ROOT / "inventory" / "why-no-price.md"
    assert run(tmp_path, "--price-report", str(inside)) == 1
    assert not inside.exists() and not (tmp_path / "inv.json").exists()
    assert "inside this public repo" in capsys.readouterr().err


def test_no_report_without_a_place_to_put_it(tmp_path):
    write_inputs(tmp_path)
    assert run(tmp_path) == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == ["cfg.json", "dc.csv", "inv.json", "store.csv"]


def many(n_priced, n_hidden):
    return ([(f"CP6{i:04d}", str(20620 + i), str(20000 + i)) for i in range(n_priced)]
            + [(f"CP7{i:04d}", str(20000 + i), str(20000 + i)) for i in range(n_hidden)])


def test_bulk_price_drop_raises_an_actions_warning(tmp_path, monkeypatch, capsys):
    write_inputs(tmp_path, many(30, 0))
    run(tmp_path)
    capsys.readouterr()
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "s.md"))
    write_inputs(tmp_path, many(8, 22))                                       # 30 -> 8 priced
    assert run(tmp_path) == 0
    assert "::warning title=Prices dropped::Prices shown fell from 30 to 8" in capsys.readouterr().out
    assert "**Prices shown fell from 30 to 8" in (tmp_path / "s.md").read_text()


def test_small_price_drop_stays_quiet(tmp_path, capsys):
    write_inputs(tmp_path, many(30, 0))
    run(tmp_path)
    capsys.readouterr()
    write_inputs(tmp_path, many(11, 19))                                      # 19 lost: under 20
    run(tmp_path)
    out = capsys.readouterr().out
    assert "Prices shown fell" not in out


@pytest.mark.parametrize("before,after,fires", [(None, 0, False), (30, 11, False), (30, 10, True),
                                                (10, 40, False)])
def test_price_drop_alert_threshold(before, after, fires):
    assert (bi.price_drop_alert(before, after) is not None) is fires
