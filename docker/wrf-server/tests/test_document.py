"""A document: the runs that it says, by what they compute, and what the server refuses of it and how soon."""
import json
import sys
import time

import document
import hour
import pytest
from conftest import ensemble, other


def runs_of(checks, *runs, **top):
    """The id of each run of a document by its name, and what was made of the whole."""
    made = checks.of(ensemble(*runs, **top))
    return {line["name"]: line["id"] for line in made["lines"]}, made


def refusal(checks, *runs, **top):
    with pytest.raises(document.Refused) as refused:
        checks.of(ensemble(*runs, **top))
    return str(refused.value)


# --- What a run is --------------------------------------------------------------------------------


def test_runs_with_the_same_settings_are_one_run_whatever_they_are_called(checks):
    ids, made = runs_of(checks, "root", {"name": "again", "description": "the same"}, {"name": "child", "from": "root"},
                        {"name": "by_its_end", "period": {"end": "2022-03-31T03:00Z"}}, {"name": "elsewhere_on_the_clock", "period": {"start": "2022-03-30T21:00-03:00"}},
                        {"name": "bmj", "physics": {"cumulus": "BMJ"}}, {"name": "longer", "period": {"hours": 6}}, other("damped", 1))

    assert len({ids[name] for name in ("root", "again", "child", "by_its_end", "elsewhere_on_the_clock")}) == 1
    assert len({ids[name] for name in ("root", "bmj", "longer", "damped")}) == 4
    assert [line["name"] for line in made["lines"]] == ["root", "again", "child", "by_its_end", "elsewhere_on_the_clock", "bmj", "longer", "damped"]
    assert all(document.forecast_of(run["about"]) in ("20220331/00-3", "20220331/00-6") for run in made["runs"].values())


def test_the_id_of_a_run_changes_with_the_source_of_its_data_and_the_build_of_the_model_and_not_with_the_script(checks, monkeypatch):
    _ids, made = runs_of(checks)
    (run, one), = made["runs"].items()

    assert document.id_of(one["files"], "GFS") == run
    assert document.id_of({**one["files"], "run_wrf.py": "another script"}, "GFS") == run
    assert document.id_of(one["files"], "ECMWF") != run
    monkeypatch.setattr(document, "MODEL", "4.8.1-2")
    assert document.id_of(one["files"], "GFS") != run


def test_the_files_of_a_run_have_its_id_in_the_place_of_its_name_and_hold_no_program(checks):
    ids, made = runs_of(checks, {"name": "bmj", "from": "root", "physics": {"cumulus": "BMJ"}}, {"name": "back", "from": "bmj", "physics": {"cumulus": "Kain-Fritsch"}},
                        {"name": "root", "period": {"start": "2022-03-31T03:00Z"}})
    child = made["runs"][ids["bmj"]]["files"]

    assert ids["back"] == ids["root"]
    assert sorted(child) == ["forecast.txt", "namelist.input", "namelist.wps", "run.json"]
    assert f"'{ids['bmj']}_d<domain>_<date>.nc'" in child["namelist.input"] and "bmj" not in "".join(child.values())
    assert json.loads(child["run.json"])["run"] == ids["bmj"] and json.loads(child["run.json"])["from"] == ids["root"]
    assert json.loads(made["runs"][ids["root"]]["files"]["run.json"])["from"] is None
    assert child["forecast.txt"] == "20220331/00-6\n"  # a forecast begins every 6 hours, and this run 3 hours after one


# --- What is refused ------------------------------------------------------------------------------


@pytest.mark.parametrize("top, words", [
    ({"namelist": {"time_control": {"auxhist23_interval": 180}}}, "takes no setting of time_control"),
    ({"namelist": {"fdda": {"gfdda_inname": "../../secrets/keys"}}}, "gfdda_inname is a text here"),
    ({"namelist": {"physics": {"madeup": 1}}}, "WRF has no setting 'madeup' in 'physics'"),
    ({"namelist": {"madeup\ud800": {"khdif": 1}}}, "WRF has no setting 'khdif' in 'madeup\\ud800'"),
    ({"namelist": {"dynamics": {"khdif": 10 ** 40}}}, "khdif has a number of 41 digits"),
    ({"namelist": {"domains": {"eta_levels": [1.0] * 2001}}}, "have 2,001 values"),
    ({"script": "rm -rf /"}, "'script' was unexpected"),
    ({"runs": [{"name": "../../door"}]}, "'../../door' does not match"),
    ({"runs": [{"name": "root", "run_wrf.py": "import os"}]}, "'run_wrf.py' was unexpected"),
    ({"runs": [{"name": "a", "from": "b"}]}, "there is no run 'b'"),
    ({"runs": [{"name": f"r{number}"} for number in range(41)]}, "has 41 runs, and this server takes 40"),
    ({"runs": "all"}, "has no list of runs"),
    ({"physics": {"microphysics": "Kessler"}}, "'cumulus' is a required property"),
    ({"boundaryData": "ECMWF"}, "root: this server has boundary data of GFS alone."),
    ({"domains": {"boxes": [[-50, -27.5, -38, -17]], "cellSize": 2500}},
     "root: its domains have 10.4 million cells, and this server takes 2.3 million. Make the boxes smaller or the cells larger."),
    ({"period": {"start": "2022-03-31T00:00Z", "hours": 384}, "runs": [{"name": f"r{number}"} for number in range(40)],
      "domains": {"boxes": [[-50, -27.5, -38, -17], [-47.2, -25, -40.6, -20.3], [-44.6, -23.6, -41.6, -21.9]], "cellSize": 18000}},
     "These runs would leave 46,200 files, and Curio takes 20,000 of one node. Ask for fewer runs, hours or domains."),
    ({"period": {"start": "2022-03-31T00:00Z", "hours": 384}, "runs": [{"name": f"r{number}"} for number in range(12)],
      "domains": {"boxes": [[-50, -27.5, -38, -17]], "cellSize": 9000}},
     "GB of files, and Curio takes 2 GB of one node. Ask for fewer runs, hours or domains."),
])
def test_a_document_is_refused_in_words(checks, top, words):
    assert words in refusal(checks, **top)


def test_what_a_cell_weighs_is_what_the_small_files_hold_of_it():
    assert document.CELL_BYTES == 4 * len(hour.BANDS)


# --- What a document can cost ---------------------------------------------------------------------


def test_eleven_thousand_invented_names_are_refused_at_once_and_so_is_the_next_document(checks):
    began = time.monotonic()
    for number in range(2):
        names = {f"invented_{number}_{name}": name for name in range(11_000)}
        assert "changes 11,000 settings of WRF, and this server takes 200" in refusal(checks, namelist={"physics": names})
        each = [{"name": f"r{run}", "namelist": {"physics": {f"invented_{number}_{run}_{name}": 1 for name in range(275)}}} for run in range(40)]
        assert "changes 11,000 settings" in refusal(checks, runs=each)
    assert time.monotonic() - began < 2


def test_a_document_of_fifty_thousand_boxes_is_refused_at_once(checks):
    began = time.monotonic()
    for top in ({"domains": {"boxes": [[1, 2, 3, 4]] * 50_000, "cellSize": 18000}}, {"period": {"start": [[[number]] for number in range(50_000)]}}):
        assert refusal(checks, **top) == "The document holds more than 10,000 values, the most that this server takes."
    assert time.monotonic() - began < 1


def test_the_largest_document_is_checked_well_within_its_time(checks):
    levels = [round(1 - number / 44, 4) for number in range(45)]
    began = time.monotonic()
    ids, _made = runs_of(checks, *[other(f"r{number}", number) for number in range(40)], namelist={"domains": {"eta_levels": levels}})
    assert len(set(ids.values())) == 40 and time.monotonic() - began < document.SECONDS / 2


def test_a_check_that_does_not_end_is_ended_and_the_same_document_costs_nothing_again():
    checks = document.Checks(command=(sys.executable, "-c", "import time; time.sleep(60)"), seconds=1)
    began = time.monotonic()
    assert refusal(checks) == "This document takes too long to check."
    assert 1 <= time.monotonic() - began < 5

    began = time.monotonic()
    assert refusal(checks) == "This document takes too long to check."
    assert time.monotonic() - began < 0.5


def test_a_check_that_a_busy_machine_cut_short_is_made_again_after_a_while():
    checks = document.Checks(command=(sys.executable, "-c", "import time; time.sleep(60)"), seconds=0.5)
    assert refusal(checks) == "This document takes too long to check."
    (kept,) = checks.kept.values()
    assert document.TRY_AGAIN - 5 < kept["until"] - time.monotonic() <= document.TRY_AGAIN
    kept["until"] = time.monotonic() - 1
    checks.command = (sys.executable, "-c", "print('{\"lines\": [], \"runs\": {}}')")
    checks.seconds = 10
    assert checks.of(ensemble("root")) == {"lines": [], "runs": {}}


def test_a_check_that_was_killed_says_nothing_of_the_document():
    checks = document.Checks(command=(sys.executable, "-c", "import os; os.kill(os.getpid(), 9)"))
    with pytest.raises(TimeoutError):
        checks.of(ensemble("root"))
    assert not checks.kept


def test_a_check_that_asks_for_too_much_memory_is_ended(capsys):
    hungry = "import sys; sys.path.insert(0, '/app'); import document; document.made_of = lambda _: bytearray(2 * 10 ** 9); document.main()"
    assert refusal(document.Checks(command=(sys.executable, "-c", hungry))) == "This server cannot check the document."
    assert "MemoryError" in capsys.readouterr().out


def test_the_last_200_documents_are_kept_and_no_more(checks):
    counted = document.Checks(command=(sys.executable, "-c", "print('{\"lines\": [], \"runs\": {}}')"))
    for number in range(document.KEPT + 5):
        counted.of(ensemble(f"r{number}"))
    assert len(counted.kept) == document.KEPT
