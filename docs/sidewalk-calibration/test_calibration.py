"""Exercise the complete handoff using artificial pixels and answers only."""

import csv
from pathlib import Path

import pytest
from PIL import Image
import calibration as c
from calibration import compare_reviews

HERE = Path(__file__).parent


def answers(a):
    result = dict.fromkeys(c.FIELDS, "yes")
    result.update(
        observation_X="Site X", observation_Y="Site Y", shadow_X="no", shadow_Y="no"
    )
    result["access_" + ("Y" if a == "X" else "X")] = "no"
    return result


@pytest.fixture
def run(tmp_path):
    source = tmp_path / "source.json"
    Image.new("RGB", (300, 300), "gray").save(tmp_path / "image.png")
    c.write(
        source,
        [
            {
                "id": "example",
                "image": "image.png",
                "A": [[45, 60], [45, 160]],
                "B": [[210, 60], [210, 160]],
            }
        ],
    )
    packet = tmp_path / "packet"
    c.prepare(source, packet, 7)
    blind = packet / "blind"
    trials = c.verify_inputs(blind)
    key = c.load(packet / "key.json")["assignments"]
    replies = tmp_path / "responses"
    replies.mkdir()
    for item in trials:
        token = item["id"]
        c.write(
            replies / f"{token}.json",
            dict(item, answers=answers(key[token]["original_A"])),
        )
    return packet, replies, tmp_path / "frozen.json"


def test_round_trip(run, tmp_path):
    folder, responses, frozen = run
    blind = folder / "blind"
    order = c.verify_inputs(blind)
    assert order[0]["clean"] == order[1]["clean"]
    assert order[0]["guided"] != order[1]["guided"]
    assert not any("example" in p.name or "key" in p.name for p in blind.iterdir())
    assert all(set(trial) == {"id", "guided", "clean"} for trial in order)
    c.seal(blind, responses, "model", frozen)
    with pytest.raises(FileExistsError):
        c.seal(blind, responses, "model", frozen)
    output = tmp_path / "report"
    c.assemble(folder, HERE / "examples.csv", [frozen], output)
    assert c.load(output / "summary.json")["model"]["matches"] == 5
    assert list(csv.DictReader((output / "checks.csv").read_text().splitlines())) == []


@pytest.mark.parametrize("letter", ["X", "Y"])
def test_role_reversal_and_negative_precedence(letter):
    a = answers(letter)
    assert c.decode(a, letter)["items"] == "YYYYY"
    a["sidewalk_X"] = "unclear"
    a["sidewalk_Y"] = "no"
    assert c.decode(a, letter)["items"] == "NYYYY"
    a["access_" + letter] = "unclear"
    assert c.decode(a, letter)["items"] == "N?YYY"


@pytest.mark.parametrize("bad", [None, {}, dict(answers("Y"), access_X="maybe")])
def test_invalid_output_stays_unknown(bad):
    assert c.decode(bad, "X") == dict(items="?????", shadow_B="?")


def test_asset_tampering(run):
    folder, responses, frozen = run
    blind = folder / "blind"
    next(blind.glob("*_clean.png")).write_bytes(b"changed")
    with pytest.raises(ValueError, match="digest"):
        c.seal(blind, responses, "model", frozen)


def test_incomplete_run(run):
    folder, responses, frozen = run
    next(responses.glob("*.json")).rename(responses / "omitted")
    with pytest.raises(FileNotFoundError):
        c.seal(folder / "blind", responses, "model", frozen)
    assert not frozen.exists()


@pytest.mark.parametrize("what", ["key", "answer", "repeat"])
def test_cannot_change_or_relabel_after_freezing(run, what):
    folder, responses, frozen = run
    c.seal(folder / "blind", responses, "model", frozen)
    if what == "answer":
        frozen.write_text(frozen.read_text().replace("yes", "no"))
    else:
        key = folder / "key.json"
        key.write_text(
            key.read_text().replace('"original_A": "Y"', '"original_A": "X"')
        )
        if what == "repeat":
            (folder / "key.sha256").write_text(c.digest(key.read_bytes()))
    with pytest.raises(ValueError):
        c.unblind(folder, [frozen])


def test_demo():
    data = c.load(HERE / "demo.json")
    summary, rows = compare_reviews(data)
    stats = summary["Synthetic reviewer"]
    assert (stats["known_items"], stats["matches"], stats["stable_items"]) == (
        15,
        12,
        14,
    )
    assert stats["reported_shadows"] == 1 and stats["always_yes"] == 14
    assert rows[0]["human"] == "Exclude" and rows[0]["first"] == "Retain"
    assert rows[1]["first"] == "Defer"


def test_unknown_human_answer_and_missing_case():
    data = c.load(HERE / "demo.json")
    data["human"]["Example 1"]["items"] = "?YYYY"
    stats = compare_reviews(data)[0]["Synthetic reviewer"]
    assert (stats["known_items"], stats["known_decisions"]) == (14, 2)
    del data["human"]["Example 1"]
    with pytest.raises(ValueError, match="case set"):
        compare_reviews(data)


def test_two_reviewers_stay_separate():
    from copy import deepcopy

    data = c.load(HERE / "demo.json")
    other = deepcopy(data["reviewers"]["Synthetic reviewer"])
    other["Example 2"]["first"]["items"] = "YNYYY"
    data["reviewers"]["Other"] = other
    stats, rows = compare_reviews(data)
    assert len(rows) == 6
    assert stats["Other"]["matches"] == 13
    assert stats["Synthetic reviewer"]["matches"] == 12
    assert all(s["pairs"] == 3 for s in stats.values())


def test_ambiguous_guides(tmp_path):
    source = tmp_path / "pairs.json"
    Image.new("RGB", (300, 300)).save(tmp_path / "base.png")
    guide = [[25, 40], [25, 190]]
    c.write(source, [{"id": "pair", "image": "base.png", "A": guide, "B": guide}])
    with pytest.raises(ValueError, match="overlap"):
        c.prepare(source, tmp_path / "packet", 5)
