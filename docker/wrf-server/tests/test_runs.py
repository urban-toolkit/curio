"""The runs: who points at them, the limits, the queue, the finished hours, the forecasts and the disk."""
import json
import os
import re
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest
import rasterio
import store
import work
from conftest import GB, KEY, NAME, Queue, ensemble, other
from store import DONE, FAILED, ON_HOLD, RUNNING, STOPPED, WAITS

DAY = 86400
BMJ = {"name": "bmj", "from": "root", "physics": {"cumulus": "BMJ"}}


def on_hold(place):
    """The number and the name of each run on hold."""
    return [(run["number"], run["name"]) for run in place.store.rows("SELECT * FROM runs WHERE state = 'on hold' ORDER BY number")]


def many(count, first=0):
    return [other(f"r{number}", number) for number in range(first, first + count)]


# --- Who points at a run --------------------------------------------------------------------------


def test_a_run_is_new_in_the_answer_that_puts_it_on_hold_and_in_no_other(place):
    document = ensemble("root", "the_same_again", BMJ)
    first = place.ask(document)

    assert [(run["state"], run["new"], run["hours"], run["done"], run["says"], run["files"]) for run in first.values()] == [(ON_HOLD, True, 3, 0, None, [])] * 3
    assert first["root"]["id"] == first["the_same_again"]["id"] != first["bmj"]["id"]
    assert [first[name]["from"] for name in first] == [None, None, "root"]
    assert not any(run["new"] for run in place.ask(document).values())
    assert not any(run["new"] for run in place.ask(document, person="ben", curio="flow.example.org").values())
    assert not any(run["new"] for run in place.ask(document, send=False).values())
    assert on_hold(place) == [(1, "root"), (2, "bmj")]


def test_who_does_not_send_is_told_what_is_there_and_adds_nothing(place):
    said = place.ask(ensemble("root"), send=False)["root"]

    assert (said["state"], said["new"], said["says"], said["hours"]) == ("unknown", False, None, 3)
    assert place.store.rows("SELECT * FROM runs") == place.store.rows("SELECT * FROM pointers") == []


def test_a_changed_line_leaves_no_old_run_behind_and_no_number_is_given_twice(place):
    place.ask(ensemble("root", other("damped", 1)))
    place.ask(ensemble("root", other("damped", 2)))
    place.ask(ensemble("root"))
    place.ask(ensemble("root", other("damped", 1)))

    assert on_hold(place) == [(1, "root"), (4, "damped")]


def test_two_nodes_of_a_dataflow_never_drop_each_others_runs(place):
    place.ask(ensemble(other("root", 1)), node="1" * 16)
    place.ask(ensemble(other("root", 2)), node="2" * 16)
    place.ask(ensemble(other("root", 3)), node="2" * 16)
    place.ask(ensemble(other("root", 4)), node="2" * 16, dataflow="c" * 16)

    assert on_hold(place) == [(1, "root"), (3, "root"), (4, "root")]


def test_nobody_makes_go_what_somebody_else_asked_for_too(place):
    place.ask(ensemble("root"))
    place.ask(ensemble("root"), person="ben")
    place.ask(ensemble(other("root", 1)))
    assert on_hold(place) == [(1, "root"), (2, "root")]

    place.ask(ensemble(other("root", 1)), person="ben")
    assert on_hold(place) == [(2, "root")]


def test_a_run_that_was_started_stays_when_no_node_points_at_it_any_more(place):
    run = place.ask(ensemble("root"))["root"]
    place.work.look()
    place.start(run)
    place.ask(ensemble(other("root", 1)))

    assert place.ask(ensemble("root"), send=False)["root"]["state"] == WAITS


def test_a_person_points_at_so_many_runs_and_no_more(place, monkeypatch):
    monkeypatch.setattr(store, "MOST_POINTERS", 3)
    for node in range(5):
        place.ask(ensemble("root"), node=f"{node:016x}")
    assert len(place.store.rows("SELECT * FROM pointers")) == 3


# --- The limits -----------------------------------------------------------------------------------


def test_of_21_runs_of_a_person_20_are_taken_and_the_last_says_why_it_is_not(place):
    document = ensemble(*many(21))
    said = place.ask(document)

    assert [run["state"] for run in said.values()] == [ON_HOLD] * 20 + ["unknown"]
    assert said["r20"]["says"] == f"You have 20 runs waiting on {NAME}. Ask its owner to start or drop some." and not said["r20"]["new"]
    assert place.ask(document, send=False)["r20"]["says"] is None  # it is said to nobody else
    assert place.ask(ensemble(other("r20", 20)), person="ben")["r20"]["state"] == ON_HOLD


def test_a_setting_that_15_runs_share_can_change(place):
    place.ask(ensemble(*many(15)))
    said = place.ask(ensemble(*many(15), physics={**ensemble()["physics"], "cumulus": "BMJ"}))

    assert all(run["new"] for run in said.values())
    assert [number for number, _name in on_hold(place)] == list(range(16, 31))


def test_200_runs_wait_in_all_and_no_more(place, monkeypatch):
    monkeypatch.setattr(store, "MOST_OF_ALL", 3)
    place.ask(ensemble(*many(2)))
    said = place.ask(ensemble(*many(2, first=2)), person="ben")

    assert [run["state"] for run in said.values()] == [ON_HOLD, "unknown"]
    assert said["r3"]["says"] == f"{NAME} has 3 runs waiting and takes no more. Ask its owner to start or drop some."
    assert store.MOST_OF_ONE == 20


def test_an_almost_full_disk_takes_no_new_run(place):
    place.ask(ensemble("root"))
    place.disk = 79 * GB
    said = place.ask(ensemble("root", BMJ))

    assert said["root"]["state"] == ON_HOLD
    assert (said["bmj"]["state"], said["bmj"]["says"]) == ("unknown", f"{NAME} takes no new runs now: its disk is almost full.")


@pytest.mark.parametrize("start, words", [
    ("2011-01-11T00:00Z", "root: the public archive has no GFS forecast of 2011-01-11. It begins on 2021-01-01."),
    ("2022-04-01T09:00Z", "root: the public archive has no GFS forecast of 2022-04-01 06:00 GMT yet. Its newest is of 2022-03-31 18:00 GMT."),
    ("2022-04-01T03:00Z", "root: the public archive has no GFS forecast of 2022-04-01 00:00 GMT yet. Its newest is of 2022-03-31 18:00 GMT."),
])
def test_a_day_without_a_forecast_is_refused(place, monkeypatch, start, words):
    now = datetime(2022, 4, 1, 7, tzinfo=timezone.utc).timestamp()  # a forecast is whole 8 hours after it begins
    monkeypatch.setattr(place.store, "clock", lambda: now)
    assert place.ask(ensemble("root", period={"start": start, "hours": 3})) == words
    monkeypatch.setattr(place.store, "clock", lambda: now + 3600)
    assert place.ask(ensemble("root", period={"start": "2022-04-01T03:00Z", "hours": 3}))["root"]["new"]


def test_a_refusal_names_both_versions_when_they_differ_and_a_run_is_made_all_the_same(place):
    ours = place.desk.version
    wrong = ensemble("root", namelist={"physics": {"madeup": 1}})

    assert place.ask(wrong).count("version") == 0
    assert place.ask(wrong, version="9.9.9").endswith(f"\n{NAME} has version {ours} of Weather Simulations, and this Curio has 9.9.9. Its owner updates it.")
    assert place.ask(ensemble("root"), version="9.9.9")["root"]["new"]


# --- The database ---------------------------------------------------------------------------------


def test_a_write_that_another_program_holds_up_costs_no_later_one(place):
    place.ask(ensemble("root"))
    place.store.db.execute("PRAGMA busy_timeout = 50")
    backup = sqlite3.connect(place.path / "state/runs.sqlite", isolation_level=None)
    backup.execute("BEGIN")
    backup.execute("SELECT * FROM runs").fetchall()
    with pytest.raises(sqlite3.OperationalError, match="locked"):
        place.ask(ensemble("root", BMJ))
    backup.close()

    assert place.ask(ensemble("root", BMJ))["bmj"]["new"]


def test_a_full_disk_is_told_as_such_and_costs_no_later_write(place):
    place.ask(ensemble("root"))
    pages, = place.store.db.execute("PRAGMA page_count").fetchone()
    place.store.db.execute(f"PRAGMA max_page_count = {pages}")
    with pytest.raises(sqlite3.OperationalError, match="full"):
        place.ask(ensemble(*many(19)))
    place.store.db.execute("PRAGMA max_page_count = 100000")

    assert place.ask(ensemble("root", BMJ))["bmj"]["new"]


# --- The queue ------------------------------------------------------------------------------------


def test_each_run_on_hold_is_handed_over_once_and_again_to_a_queue_that_forgot_it(place):
    said = place.ask(ensemble("root", BMJ))
    place.work.look()
    place.work.look()
    assert [line for line in place.queue.asked if line != "states"] == [f"submit {said['root']['id']}", f"submit {said['bmj']['id']}"]
    assert sorted(os.listdir(place.folder(said["bmj"]))) == ["forecast.txt", "namelist.input", "namelist.wps", "run.json"]

    place.queue.jobs.clear()
    place.work.look()
    assert {job["run"] for job in place.queue.jobs} == {run["id"] for run in said.values()}
    assert all(run["state"] == ON_HOLD for run in place.ask(ensemble("root", BMJ), send=False).values())


def test_the_job_and_the_folder_of_a_run_that_went_go_too(place):
    run = place.ask(ensemble("root"))["root"]
    place.work.look()
    place.ask(ensemble(other("root", 1)))
    place.work.look()

    assert place.queue.job(run["id"])["state"] == "CANCELLED" and not place.folder(run).exists()


def test_a_run_goes_from_its_start_to_its_end(place):
    document = ensemble("root")
    run = place.ask(document)["root"]
    place.work.look()
    assert place.start(run) == {"id": run["id"], "text": " 1    root   starts now"}
    place.round()
    assert place.ask(document)["root"]["state"] == WAITS

    place.model(run, outputs=3)
    place.round()
    said = place.ask(document)["root"]
    assert (said["state"], said["step"], said["done"], said["hours"], said["says"]) == (RUNNING, "wrf", 1, 3, None)
    assert [file["name"] for file in said["files"]] == ["d01/20220331T0000Z.tif", "d01/20220331T0100Z.tif"]  # the third may not be whole

    place.model(run, outputs=1, first=3)
    place.ends(run)
    place.round()
    said = place.ask(document)["root"]
    assert (said["state"], said["step"], said["done"], len(said["files"]), said["new"]) == (DONE, None, 3, 4, False)
    assert place.tell("start", 1) == {"refused": "Run 1 is done."}


def test_rain_is_that_of_an_hour_also_when_a_run_writes_less_often(place):
    each = {}
    for hours in (1, 3):
        document = ensemble("root", output={"everyHours": hours})
        run = place.ask(document)["root"]
        place.work.look()
        place.start(run)
        place.model(run, outputs=3 // hours + 1)
        place.ends(run)
        place.round()
        assert [file["name"][4:] for file in place.ask(document)["root"]["files"]][-1] == "20220331T0300Z.tif"
        with rasterio.open(place.path / "results" / run["id"] / "d01/20220331T0300Z.tif") as small:
            each[hours] = small.read(1)

    assert each[3] == pytest.approx(each[1], abs=1e-4) and each[1].max() == pytest.approx(3, abs=1e-4)


def test_the_time_left_goes_by_the_pace_of_the_model(place):
    run = place.ask(ensemble("root", period={"start": "2022-03-31T00:00Z", "hours": 48}))["root"]
    place.work.look()
    place.start(run)
    place.model(run, outputs=3)
    now = place.store.clock()
    for number, file in enumerate(sorted(place.folder(run).glob("*.nc"))):
        os.utime(file, (now, now - 120 + 60 * number))  # a minute for each hour, and the last one just now
    place.work.look()

    left = place.ask(ensemble("root", period={"start": "2022-03-31T00:00Z", "hours": 48}), send=False)["root"]["left_s"]
    assert left == pytest.approx(46 * 60, abs=5)


def test_a_run_that_waits_its_turn_says_what_is_before_it_and_nothing_of_a_strangers_run(place):
    document = ensemble("root", BMJ, other("damped", 1))
    strangers = place.ask(ensemble(other("secret_plan", 7)), person="ben")["secret_plan"]
    runs = place.ask(document)
    place.work.look()
    for run in (strangers, *runs.values()):
        place.start(run)
    place.queue.says(strangers["id"], "RUNNING")
    place.work.look()

    said = place.ask(document, send=False)
    assert [run["says"] for run in said.values()] == ["1 run is before it", "starts after root", "starts after bmj"]
    alone = place.ask(ensemble(other("damped", 1)), send=False)["damped"]
    assert alone["says"] == "3 runs are before it"
    place.queue.says(strangers["id"], "COMPLETED")
    place.work.look()
    assert [run["says"] for run in place.ask(document, send=False).values()] == [None, "starts after root", "starts after bmj"]  # the model has gone on
    assert "secret_plan" not in json.dumps([said, alone]) and strangers["id"] not in json.dumps([said, alone]) and "ben" not in json.dumps([said, alone])
    assert place.ask(ensemble(other("secret_plan", 7)), send=False)["secret_plan"]["says"] is None  # it runs


def test_a_run_that_was_not_released_is_on_hold_again_after_a_minute(place):
    run = place.ask(ensemble("root"))["root"]
    place.work.look()
    place.tell("start", 1)
    place.work.look()
    assert place.ask(ensemble("root"))["root"]["state"] == WAITS
    place.ahead = 61
    place.work.look()
    assert place.ask(ensemble("root"))["root"]["state"] == ON_HOLD and place.queue.job(run["id"])["state"] == "PENDING"
    assert "refused" not in place.tell("start", 1)


def on_hold_again(place, outputs=0):
    """A run that failed after so many outputs, was started again, and not released. It is on hold."""
    run = started(place)
    place.model(run, outputs=outputs)
    (place.folder(run) / "prepared.json").write_text("{}")
    place.ends(run, "FAILED", "wrf: failed with code 1")
    place.round()
    place.tell("start", 1)
    place.ahead = 61
    place.work.look()
    assert place.store.numbered(1)["state"] == ON_HOLD
    return run


def test_a_run_that_is_released_late_counts_as_started_and_gets_to_its_end(place):
    run = on_hold_again(place)
    place.queue.says(run["id"], "PENDING", "Resources")
    place.round()
    assert place.ask(ensemble("root"))["root"]["state"] == WAITS and [one["number"] for one in place.work.ahead()] == [1]
    place.model(run, outputs=3)
    place.round()
    said = place.ask(ensemble("root"))["root"]
    assert (said["state"], said["step"], said["done"]) == (RUNNING, "wrf", 1)

    place.model(run, outputs=1, first=3)
    place.ends(run)
    place.round()
    said = place.ask(ensemble("root"))["root"]
    assert (said["state"], said["done"], len(said["files"]), len(place.queue.jobs)) == (DONE, 3, 4, 2)


def test_a_run_on_hold_gives_back_the_disk_that_an_earlier_start_took(place):
    run = on_hold_again(place, outputs=3)
    prepared = place.folder(run) / "prepared.json"
    place.work.tidy()
    assert prepared.exists()

    place.disk = 59 * GB
    place.queue.says(run["id"], "RUNNING")  # it was released just now
    place.work.tidy()
    assert prepared.exists()
    place.queue.says(run["id"], "PENDING", "JobHeldUser")
    place.work.tidy()
    assert sorted(path.name for path in place.folder(run).iterdir()) == ["forecast.txt", "job-1.log", "namelist.input", "namelist.wps", "run.json"]
    place.disk = 400 * GB
    assert place.tell("start", 1)["text"] == " 1    root   starts now" and len(place.queue.jobs) == 2


def test_a_run_on_hold_that_has_hours_is_dropped_from_the_queue_and_keeps_them(place):
    run = on_hold_again(place, outputs=3)
    place.queue.refuses = "slurmctld is away"
    with pytest.raises(work.QueueSilent):
        place.tell("drop", 1)
    place.queue.refuses = None

    assert place.tell("drop", 1) == {"text": "Run 1 has hours of an earlier start, which stay. It is out of the queue, and counts as stopped."}
    place.round()
    said = place.ask(ensemble("root"))["root"]
    assert (said["state"], said["done"], len(said["files"]), said["new"]) == (STOPPED, 1, 2, False)
    assert place.queue.job(run["id"])["state"] == "CANCELLED" and "starts now" in place.tell("start", 1)["text"]


@pytest.mark.parametrize("state, log, words", [
    ("FAILED", "wrf: failed with code 139. Its last lines:\n \x1b[31mSIGSEGV\x1b[0m: <b>Segmentation fault</b>\n\n",
     "wrf: failed with code 139. Its last lines:\n[31mSIGSEGV [0m: <b>Segmentation fault</b>"),
    ("FAILED", "wrf: failed with code 137. The last lines of wrf.out:\nmpirun noticed that process rank 3 with PID 0 on node queue exited on signal 9 (Killed).",
     f"It ran out of memory on {NAME}. Smaller boxes, larger cells or fewer levels take less.\n"
     "wrf: failed with code 137. The last lines of wrf.out:\nmpirun noticed that process rank 3 with PID 0 on node queue exited on signal 9 (Killed)."),
    ("FAILED", "ungrib: failed with code -9. The last lines of ungrib.out:\nnothing",
     f"It ran out of memory on {NAME}. Smaller boxes, larger cells or fewer levels take less.\nungrib: failed with code -9. The last lines of ungrib.out:\nnothing"),
    ("TIMEOUT", "", "It took longer than the two days that a run may take."),
    ("NODE_FAIL", "", f"{NAME} lost this run as its queue was started anew. Its owner can start it again."),
])
def test_a_run_that_failed_says_why_and_keeps_its_finished_hours_and_can_start_again(place, state, log, words):
    document = ensemble("root")
    run = place.ask(document)["root"]
    place.work.look()
    place.start(run)
    place.model(run, outputs=3)
    place.ends(run, state, log or "wrf: started")
    place.round()

    said = place.ask(document)["root"]
    assert (said["state"], said["says"], said["done"], len(said["files"]), said["step"]) == (FAILED, words, 1, 2, None)
    assert place.start(run)["text"] == " 1    root   starts now"
    assert list(place.folder(run).glob("*.nc")) == []  # each output that comes is of this start
    said = place.ask(document)["root"]
    assert (said["state"], said["says"], said["done"]) == (WAITS, None, 1)


def test_a_run_that_the_queue_forgot_is_lost_unless_its_log_says_that_it_is_whole(place):
    runs = place.ask(ensemble("root", BMJ))
    place.work.look()
    for name, run in runs.items():
        place.start(run)
        place.model(run, outputs=4)
        if name == "bmj":
            place.ends(run)
    place.queue.jobs.clear()
    place.round()

    said = place.ask(ensemble("root", BMJ), send=False)
    assert (said["root"]["state"], said["bmj"]["state"]) == (FAILED, DONE)
    assert said["root"]["says"].startswith(f"{NAME} lost this run")


def test_a_queue_that_forgot_the_last_start_of_a_run_and_knows_an_earlier_one_has_lost_it(place):
    run = place.ask(ensemble("root"))["root"]
    place.work.look()
    place.start(run)
    place.ends(run, "CANCELLED", "slurmstepd: error: *** JOB 1 ON queue CANCELLED ***")
    place.work.look()
    assert place.ask(ensemble("root"))["root"]["state"] == STOPPED

    place.start(run)
    place.model(run, outputs=2)
    place.work.look()
    assert place.ask(ensemble("root"))["root"]["state"] == RUNNING and len(place.queue.jobs) == 2
    place.queue.jobs.pop()
    place.work.look()
    said = place.ask(ensemble("root"))["root"]
    assert said["state"] == FAILED and said["says"].startswith(f"{NAME} lost this run")


def test_new_hours_take_the_place_of_those_of_an_earlier_start(place):
    document = ensemble("root")
    run = place.ask(document)["root"]
    place.work.look()
    place.start(run)
    place.model(run, outputs=3)
    place.ends(run, "FAILED", "wrf: failed with code 1")
    place.round()
    old = place.ask(document)["root"]["files"]
    assert place.store.files_of(run["id"]) == {"d01/20220331T0000Z.tif": 1, "d01/20220331T0100Z.tif": 1}

    place.start(run)
    place.model(run, outputs=2)
    place.round()
    assert place.store.files_of(run["id"]) == {"d01/20220331T0000Z.tif": 2, "d01/20220331T0100Z.tif": 1}
    assert place.ask(document)["root"]["files"] == old  # the same model on the same data


def test_a_reading_that_began_before_a_new_start_changes_nothing_of_it(place):
    run = place.ask(ensemble("root"))["root"]
    place.work.look()
    place.start(run)
    place.ends(run, "FAILED", "wrf: failed with code 1")
    place.work.look()
    before = place.store.numbered(1)
    place.start(run)
    place.work._read_finished(before)

    now = place.store.numbered(1)
    assert (now["state"], now["unread"], now["attempt"]) == (WAITS, 1, 2)


def test_old_news_of_a_run_changes_nothing(place):
    """Two threads read a run at the same moment. The one that writes first has the last word."""
    run = place.ask(ensemble("root"))["root"]
    place.work.look()
    place.start(run)
    place.work.look()
    old = place.store.numbered(1)
    place.model(run, outputs=4)
    place.ends(run)
    place.round()
    assert place.store.numbered(1)["state"] == DONE

    assert not place.store.update(old, state=RUNNING, step="its last hours")
    place.work._told(old, {"job": 1, "state": "RUNNING", "why": "None"})
    place.work.look()
    assert place.store.numbered(1)["state"] == DONE

    failed = {**place.store.numbered(1), "state": FAILED}
    place.work._clear(failed)  # as a run that is started again in this very moment
    assert len(list(place.folder(run).glob("*.nc"))) == 4


def test_a_run_in_trouble_holds_no_other_run_up(place, capsys):
    runs = place.ask(ensemble("root", BMJ, other("damped", 1)))
    place.work.look()
    for run in (runs["root"], runs["bmj"]):
        place.start(run)
    for name in ("root", "damped"):
        folder = place.folder(runs[name])
        shutil.rmtree(folder)
        folder.symlink_to(place.path / "results")
    place.queue.says(runs["root"]["id"], "FAILED")
    place.queue.jobs = [job for job in place.queue.jobs if job["run"] != runs["damped"]["id"]]
    place.model(runs["bmj"], outputs=4)
    place.ends(runs["bmj"])
    for _ in range(3):
        place.round()

    said = place.ask(ensemble("root", BMJ, other("damped", 1)), send=False)
    assert [run["state"] for run in said.values()] == [FAILED, DONE, ON_HOLD]
    assert capsys.readouterr().out.count("leads to") <= 4  # and it is not said again in every round


def test_an_hour_that_cannot_be_read_fails_a_run_in_the_end_and_the_model_need_not_run_again(place, monkeypatch):
    monkeypatch.setattr(work, "TRIES", 2)
    run = place.ask(ensemble("root"))["root"]
    place.work.look()
    place.start(run)
    place.model(run, outputs=4)
    hour = place.folder(run) / f"{run['id']}_d01_2022-03-31_01:00:00.nc"
    whole = hour.read_bytes()
    hour.write_text("no file of the model")
    for _ in range(3):
        place.round()
    assert place.ask(ensemble("root"))["root"]["state"] == RUNNING  # as long as the model goes on

    place.ends(run)
    place.round()
    assert place.ask(ensemble("root"))["root"]["state"] == RUNNING  # the tries made before do not count
    place.round()
    said = place.ask(ensemble("root"))["root"]
    assert said["state"] == FAILED and said["says"].startswith("The hour d01/20220331T0100Z.tif could not be read: ") and said["done"] == 0
    assert said["says"].endswith("\nWhile the model's files are there, wrf start 1 reads the hours again, and nothing is computed anew.")

    assert not place.work.read_again({**place.store.numbered(1), "heavy": 0})  # without the model's files it has to run again
    hour.write_bytes(whole)  # whatever the trouble was, it is gone
    jobs = len(place.queue.jobs)
    assert place.tell("start", 1) == {"text": " 1    root   is whole, and its hours are read again"}
    place.round()
    said = place.ask(ensemble("root"))["root"]
    assert (said["state"], said["says"], said["done"], len(place.queue.jobs)) == (DONE, None, 3, jobs)


def test_a_silent_queue_holds_no_request_up_and_the_command_says_so(place):
    place.queue.refuses = "slurmctld is away"
    assert place.ask(ensemble("root"))["root"]["state"] == ON_HOLD
    with pytest.raises(work.QueueSilent):
        place.work.look()
    assert "The queue does not answer: slurmctld is away" in place.tell("list")["text"]


# --- What stands in a run's folder is data --------------------------------------------------------


def test_no_link_that_the_model_s_container_leaves_is_followed(place):
    run = place.ask(ensemble("root"))["root"]
    place.work.look()
    place.start(run)
    folder = place.folder(run)
    log = folder / "job-1.log"
    log.symlink_to(place.path / "secrets/keys")
    place.queue.says(run["id"], "FAILED")
    place.work.look()
    assert KEY not in json.dumps(place.ask(ensemble("root"))["root"]) and KEY not in place.tell("log", 1)["text"]

    for path in folder.iterdir():
        path.unlink()
    folder.rmdir()
    folder.symlink_to(place.path / "secrets")
    said = place.tell("log", 1)["text"]
    with pytest.raises(OSError):
        place.tell("start", 1)
    assert said == "It has no log yet." and sorted(os.listdir(place.path / "secrets")) == ["keys"]


def test_a_folder_in_the_place_of_a_log_leaves_no_file_open(place):
    run = started(place)
    (place.folder(run) / "job-1.log").mkdir()
    before = len(os.listdir("/proc/self/fd"))
    assert [place.work.log(place.store.numbered(1)) for _ in range(5)] == [""] * 5
    assert len(os.listdir("/proc/self/fd")) == before


def test_a_link_in_the_place_of_a_settings_file_is_replaced_and_not_written_through(place):
    run = place.ask(ensemble("root"))["root"]
    place.folder(run).mkdir()
    (place.folder(run) / "namelist.input").symlink_to(place.path / "secrets/keys")
    (place.folder(run) / "namelist.input.new").symlink_to(place.path / "secrets/keys")
    place.work.look()

    assert (place.path / "secrets/keys").read_text().startswith("dev.example.org") and not (place.folder(run) / "namelist.input").is_symlink()


# --- The forecasts --------------------------------------------------------------------------------


def started(place, document=None):
    run = next(iter(place.ask(document or ensemble("root")).values()))
    place.work.look()
    place.start(run)
    return run


def test_the_forecast_of_a_started_run_comes_and_then_its_ready_file(place, archive):
    place.ask(ensemble("root"))
    place.work.fetch()
    assert archive.asked == []  # a run on hold needs none

    started(place)
    archive.files.update({f"/gfs.20220331/00/atmos/gfs.t00z.pgrb2.0p25.f{hour:03d}": b"GRIB" + b"x" * 1000 + b"7777" for hour in (0, 3)})
    place.work.fetch()
    assert sorted(path.name for path in (place.path / "gfs/20220331").iterdir()) == ["00-3.ready", "gfs.t00z.pgrb2.0p25.f000", "gfs.t00z.pgrb2.0p25.f003"]
    place.work.fetch()
    assert len(archive.asked) == 2


def test_an_early_forecast_lies_one_folder_higher_and_begins_before_the_run(place, archive):
    started(place, ensemble("root", period={"start": "2021-01-05T09:00Z", "hours": 3}))
    archive.files.update({f"/gfs.20210105/06/gfs.t06z.pgrb2.0p25.f{hour:03d}": b"GRIB7777" for hour in (0, 3, 6)})
    place.work.fetch()
    assert (place.path / "gfs/20210105/06-6.ready").exists()


@pytest.mark.parametrize("content", [b"GRIB" + b"x" * 1000, b"", b"77"])
def test_a_file_that_came_cut_off_is_not_taken(place, archive, content, capsys):
    started(place)
    archive.files.update({f"/gfs.20220331/00/atmos/gfs.t00z.pgrb2.0p25.f{hour:03d}": content for hour in (0, 3)})
    place.work.fetch()
    assert all(path.suffix == ".part" for path in (place.path / "gfs/20220331").iterdir()) and "run 1: OSError" in capsys.readouterr().out


def test_a_forecast_in_trouble_holds_no_other_up(place, archive):
    runs = place.ask(ensemble("root", {"name": "later", "from": "root", "period": {"start": "2022-04-01T00:00Z"}}))
    place.work.look()
    for run in runs.values():
        place.start(run)
    for day, content in (("20220331", b"cut off"), ("20220401", b"GRIB7777")):
        archive.files.update({f"/gfs.{day}/00/atmos/gfs.t00z.pgrb2.0p25.f{hour:03d}": content for hour in (0, 3)})
    place.work.fetch()
    assert [(place.path / "gfs" / day / "00-3.ready").exists() for day in ("20220331", "20220401")] == [False, True]


def test_a_disk_that_fills_gets_no_more_of_a_forecast(place, archive, capsys):
    started(place)
    archive.files.update({f"/gfs.20220331/00/atmos/gfs.t00z.pgrb2.0p25.f{hour:03d}": b"GRIB7777" for hour in (0, 3)})
    place.disk = 30.5 * GB
    place.work.fetch()
    assert "the disk is too full for a forecast" in capsys.readouterr().out
    assert archive.asked == [] and list((place.path / "gfs/20220331").iterdir()) == []


def test_a_run_whose_forecast_is_not_in_the_archive_fails_and_leaves_the_queue(place, archive):
    run = started(place)
    place.work.fetch()
    place.work.look()

    said = place.ask(ensemble("root"))["root"]
    assert said["state"] == FAILED and re.fullmatch(r"The public archive has no gfs\.t00z\.pgrb2\.0p25\.f00[03] of 20220331\.", said["says"])
    assert place.queue.job(run["id"])["state"] == "CANCELLED"


# --- The disk -------------------------------------------------------------------------------------


def ended(place, document, hours=4):
    """A run that is done, whose folder has the model's own files."""
    run = next(iter(place.ask(document).values()))
    place.work.look()
    place.start(run)
    place.model(run, outputs=hours)
    (place.folder(run) / "prepared.json").write_text("{}")
    (place.folder(run) / "geogrid").mkdir()
    (place.folder(run) / "WPS_GEOG").symlink_to(place.path / "gfs")
    place.ends(run)
    place.work.look()
    place.work.read_hours()
    return run


def test_the_model_s_own_files_go_after_a_week_and_the_small_ones_stay(place):
    run = ended(place, ensemble("root"))
    place.ahead = 6.9 * DAY
    place.work.tidy()
    assert len(list(place.folder(run).glob("*.nc"))) == 4
    place.ahead = 7.1 * DAY
    place.work.tidy()

    assert sorted(path.name for path in place.folder(run).iterdir()) == ["forecast.txt", "job-1.log", "namelist.input", "namelist.wps", "run.json"]
    said = place.ask(ensemble("root"))["root"]
    assert said["state"] == DONE and len(said["files"]) == 4 and place.desk.file(said["files"][0]["sha256"])
    assert (place.path / "gfs").is_dir()


def test_a_folder_that_grows_costs_first_what_ended_runs_left_and_then_the_run_itself(place):
    old = ended(place, ensemble("root"))
    going = started(place, ensemble(other("root", 1)))
    place.model(going, outputs=2)
    place.work.look()
    left = place.folder(old) / f"{old['id']}_d01_2022-03-31_00:00:00.nc"

    place.work.free = lambda: 20 * GB + 15 * GB * (not left.exists())
    place.work.tidy()
    assert not left.exists() and place.queue.job(going["id"])["state"] == "RUNNING"

    place.work.free = lambda: 29 * GB
    place.work.tidy()
    said = place.ask(ensemble(other("root", 1)))["root"]
    assert (said["state"], said["says"]) == (STOPPED, f"It was stopped, as the disk of {NAME} was almost full.")
    assert place.queue.job(going["id"])["state"] == "CANCELLED"


def unreadable(place):
    """A run that is whole and has failed, as its hours could not be read."""
    run = started(place)
    place.model(run, outputs=4)
    for file in place.folder(run).glob("*.nc"):
        file.write_text("no file of the model")
    place.ends(run)
    place.work.look()
    for _ in range(work.TRIES):
        place.work.read_hours()
    assert place.store.numbered(1)["state"] == FAILED
    return run


def test_a_run_whose_hours_could_not_be_read_keeps_its_files_the_longest(place):
    run = unreadable(place)
    done = ended(place, ensemble(other("root", 1)))  # it ends later
    left = {name: lambda run=run: len(list(place.folder(run).glob("*.nc"))) for name, run in (("failed", run), ("done", done))}

    place.disk = 59 * GB
    place.work.tidy()
    assert (left["failed"](), left["done"]()) == (4, 0)
    assert "its hours are read again" in place.tell("start", 1)["text"]


def test_they_go_all_the_same_when_nothing_else_is_left_to_go_and_after_a_week(place):
    run = unreadable(place)
    done = ended(place, ensemble(other("root", 1)))
    file, others = (place.folder(one) / f"{one['id']}_d01_2022-03-31_00:00:00.nc" for one in (run, done))

    place.work.free = lambda: 29 * GB + 5 * GB * (not others.exists())
    place.work.tidy()
    assert file.exists() and not others.exists()
    place.work.free = lambda: 29 * GB
    place.work.tidy()
    assert not file.exists() and place.tell("start", 1)["refused"].startswith("Run 1 needs")

    place.work.free = lambda: 400 * GB
    place.start(run)
    place.model(run, outputs=4)
    place.store.update(place.store.numbered(1), state=FAILED, whole=1, unread=0, ended=place.store.clock())
    place.ahead = 6.9 * DAY
    place.work.tidy()
    assert file.exists()
    place.ahead = 7.1 * DAY
    place.work.tidy()
    assert not file.exists()


def test_a_start_that_would_leave_too_little_disk_is_refused_in_numbers(place):
    place.ask(ensemble("root", period={"start": "2022-03-31T00:00Z", "hours": 48}))
    place.work.look()
    place.disk = 55 * GB
    assert place.tell("start", 1) == {"refused": "Run 1 needs 27 GB on disk, 11 for its forecast and 16 for its folder. That leaves 29 GB free, and 30 is the least."}
    assert place.ask(ensemble("root", period={"start": "2022-03-31T00:00Z", "hours": 48}))["root"]["state"] == ON_HOLD
    place.disk = 56 * GB
    assert place.tell("start", 1)["text"].endswith("starts now")


def test_a_run_on_hold_that_nobody_starts_goes_after_a_month(place):
    place.ask(ensemble("root"))
    place.ahead = 29.9 * DAY
    place.work.tidy()
    assert on_hold(place) == [(1, "root")]
    place.ahead = 30.1 * DAY
    place.work.tidy()
    assert on_hold(place) == []


def test_a_forecast_goes_two_days_after_the_last_run_that_needed_it_and_one_that_none_has_needed_stays(place):
    folder = place.path / "gfs/20220331"
    folder.mkdir()
    for name in ("00-3.ready", "gfs.t00z.pgrb2.0p25.f000", "gfs.t06z.pgrb2.0p25.f000"):
        (folder / name).touch()
        os.utime(folder / name, (0, 0))  # however old it is
    place.work.tidy()
    ended(place, ensemble("root"))
    place.store.update(place.store.numbered(1), ended=place.store.clock())
    place.ahead = 1.9 * DAY
    place.work.tidy()
    assert len(os.listdir(folder)) == 3
    place.ahead = 2.1 * DAY
    place.work.tidy()
    assert os.listdir(folder) == ["gfs.t06z.pgrb2.0p25.f000"]


# --- What its owner asks --------------------------------------------------------------------------


def test_the_list_shows_every_run_as_the_plan_draws_it(place):
    place.ask(ensemble("root", {**other("wsm6", 1), "from": "root"}, {**BMJ}))
    assert place.tell("list")["text"].split("\n")[:4] == [
        " no   run    from   asked by               hours      state",
        " 1    root          ana, dev.example.org     0 of 3   on hold",
        " 2    wsm6   root   ana, dev.example.org     0 of 3   on hold",
        " 3    bmj    root   ana, dev.example.org     0 of 3   on hold"]


def test_a_start_says_after_which_run_and_whose_weather_data_it_takes(place):
    place.ask(ensemble("root", {**other("wsm6", 1), "from": "root"}, BMJ, {"name": "longer", "from": "root", "period": {"hours": 6}}))
    place.work.look()
    texts = [place.tell("start", number)["text"] for number in (1, 2, 3, 4)]
    assert texts == [" 1    root   starts now", " 2    wsm6   starts after 1, and takes its weather data",
                     " 3    bmj   starts after 2, and takes the weather data of 1", " 4    longer   starts after 3"]
    assert place.tell("start", 2) == {"refused": "Run 2 is started already."}


def test_stop_drop_and_show(place):
    runs = place.ask(ensemble("root", BMJ, other("damped", 1)))
    place.work.look()
    place.start(runs["root"])

    assert place.tell("stop", 2)["refused"] == "Run 2 does not go. wrf drop 2 takes it away."
    assert place.tell("stop", 1)["text"] == "Run 1 is stopped. Its finished hours stay."
    assert place.ask(ensemble("root"), send=False)["root"]["says"] == f"It was stopped on {NAME}."
    assert place.tell("drop", 1)["refused"] == "Run 1 is not on hold."
    assert place.tell("drop", 3)["text"] == "Run 3 is gone." and place.tell("drop", 3)["refused"] == "There is no run 3."
    assert place.tell("drop", 99)["refused"] == "There is no run 99." and place.tell("explode", 2)["refused"] == "The command does not know this."
    shown = place.tell("show", 2)["text"]
    assert "bmj, from root" in shown and "12 by 11 cells, 45 levels" in shown and "GFS of 2022-03-31 00:00 GMT" in shown and str(place.folder(runs["bmj"])) in shown


def test_a_run_that_came_to_its_end_before_it_was_stopped_is_done(place):
    run = place.ask(ensemble("root"))["root"]
    place.work.look()
    place.start(run)
    place.model(run, outputs=4)
    place.ends(run)
    assert place.tell("stop", 1)["refused"] == "Run 1 has just come to its end."
    place.round()
    assert place.ask(ensemble("root"))["root"]["state"] == DONE


def test_all_that_one_person_has_on_hold_goes_and_what_somebody_else_points_at_stays(place):
    place.ask(ensemble("root", BMJ))
    place.ask(ensemble("root"), person="ben")

    assert place.tell("drop", of="ana")["text"] == "Run 2 is gone."
    assert on_hold(place) == [(1, "root")]
    assert place.tell("drop", of="ana")["text"] == "There was none to go."


def test_the_server_finds_everything_again_after_a_start(place, checks):
    run = ended(place, ensemble("root"))
    place.ask(ensemble("root", BMJ))
    before = place.ask(ensemble("root", BMJ), send=False)
    place.queue.door.shutdown()
    place.queue.door.server_close()
    Path(place.path / "door/door.sock").unlink()
    place.queue = Queue(place.path)

    place.store = place.desk.store = place.work.store = store.Store(place.path / "state/runs.sqlite", NAME)
    place.round()
    assert place.ask(ensemble("root", BMJ), send=False) == before
    assert before["root"]["id"] == run["id"] and [job["run"] for job in place.queue.jobs] == [before["bmj"]["id"]]
