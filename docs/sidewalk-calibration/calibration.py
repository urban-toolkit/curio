"""Offline handoff between blinded aerial assessment and Curio calibration."""

import argparse
import csv
import hashlib
import importlib.util
import json
import random
import secrets
from pathlib import Path

# Load the same file as the node without reserving its module name in Curio workers.
SOURCES = Path(__file__).resolve().parent / "example.sidewalk-calibration@1" / "sources"
spec = importlib.util.spec_from_file_location(
    "pair_scoring", SOURCES / "sidewalk_calibration.py"
)
scoring = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scoring)
compare_reviews = scoring.compare_reviews

PROMPT = Path(__file__).with_name("questions.txt")
COLUMNS = (
    "sidewalk_at_both",
    "driveway_crosses_A",
    "pedestrian_path_continues",
    "B_clear_of_driveways",
    "comparable",
)
FIELDS = [
    f"{field}_{label}"
    for field in ("sidewalk", "access", "continues", "shadow")
    for label in "XY"
] + ["comparable"]
VOTES = {"yes": "Y", "no": "N", "unclear": "?"}
OBS = ["observation_X", "observation_Y"]
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": OBS + FIELDS,
    "properties": {
        field: (
            {"type": "string", "minLength": 2, "maxLength": 125}
            if field in OBS
            else {"type": "string", "enum": list(VOTES)}
        )
        for field in OBS + FIELDS
    },
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(data):
    return digest(json.dumps(data, sort_keys=True, separators=(",", ":")).encode())


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def prepare(source, output, seed):
    """Render neutral pixel guides on private, preselected 10 m pairs."""
    from PIL import Image, ImageDraw, ImageFont

    cases = load(source)
    check(isinstance(cases, list) and cases, "Supply a nonempty list of pairs")
    output.mkdir(mode=0o700)
    blind = output / "blind"
    blind.mkdir()
    rng = random.Random(seed)
    labels = ["X", "Y"] * (len(cases) // 2)
    if len(cases) % 2:
        labels.append(rng.choice("XY"))
    rng.shuffle(labels)
    assignments, order, seen = {}, [], set()
    for case, label in zip(cases, labels):
        cid = case["id"]
        check(
            isinstance(cid, str) and cid.strip() and cid not in seen,
            "Invalid or duplicate case",
        )
        seen.add(cid)
        with Image.open(source.parent / case["image"]) as raw:
            raw.load()
            clean = raw.convert("RGB")
            clean.info.clear()
        width, height = clean.size
        size = max(12, min(width, height) // 32)
        font = ImageFont.load_default(size=size)
        centers = []
        for phase in (1, 2):
            token = secrets.token_hex(12)
            guided = clean.copy()
            draw = ImageDraw.Draw(guided)
            for name, letter in zip(("A", "B"), (label, "Y" if label == "X" else "X")):
                points = [tuple(point) for point in case[name]]
                check(
                    len(points) == len(set(points)) == 2
                    and all(0 <= x < width and 0 <= y < height for x, y in points),
                    "Each guide needs two distinct endpoints inside the image",
                )
                for color, weight in [("white", size // 3), ("#6810a7", size // 5)]:
                    draw.line(points, fill=color, width=weight)
                x, y = points[0]
                x2, y2 = points[-1]
                center = ((x + x2) / 2, (y + y2) / 2)
                radius = size * 0.7
                check(
                    radius < center[0] < width - radius
                    and radius < center[1] < height - radius,
                    "Leave space around each guide midpoint",
                )
                if phase == 1:
                    if centers:
                        check(
                            sum((x - y) ** 2 for x, y in zip(centers[0], center))
                            > (2 * radius) ** 2,
                            "The two guide labels overlap",
                        )
                    centers.append(center)
                draw.circle(
                    center, size * 0.7, fill="#6810a7", outline="white", width=2
                )
                draw.text(center, letter, fill="white", anchor="mm", font=font)
            item = {"id": token}
            for kind, image in (("guided", guided), ("clean", clean)):
                file = blind / f"{token}_{kind}.png"
                image.save(file)
                item[kind] = digest(file.read_bytes())
            order.append(item)
            assignments[token] = {"case": cid, "pass": phase, "original_A": label}
            label = "Y" if label == "X" else "X"
    first, repeat = order[::2], order[1::2]
    rng.shuffle(first)
    rng.shuffle(repeat)
    order = first + repeat
    write(blind / "order.json", order)
    write(
        output / "key.json",
        {"seed": seed, "assignments": assignments, "order": fingerprint(order)},
    )
    (output / "key.sha256").write_text(digest((output / "key.json").read_bytes()))
    (blind / "instructions.txt").write_bytes(PROMPT.read_bytes())
    write(blind / "schema.json", SCHEMA)


def verify_inputs(blind):
    order = load(blind / "order.json")
    n = len(order) // 2
    check(
        n > 0 and len(order) == 2 * n and len({r["id"] for r in order}) == len(order),
        "Each trial needs a unique token and a repeat",
    )
    check(
        (blind / "instructions.txt").read_bytes() == PROMPT.read_bytes()
        and load(blind / "schema.json") == SCHEMA,
        "Changed questions or schema",
    )
    for item in order:
        token = item["id"]
        check(isinstance(token, str) and token.isalnum(), "Invalid token")
        for kind in ("clean", "guided"):
            check(
                digest((blind / f"{token}_{kind}.png").read_bytes()) == item[kind],
                "Image digest mismatch",
            )
    check(len(set(r["guided"] for r in order)) == 2 * n, "Duplicate guided image")
    check(
        sorted(r["clean"] for r in order[:n]) == sorted(r["clean"] for r in order[n:]),
        "Aerials changed between passes",
    )
    return order


def seal(blind, responses, name, output):
    """Freeze all trials, including invalid answers, before reading any key."""
    order = verify_inputs(blind)
    records = {}
    for item in order:
        token = item["id"]
        record = load(responses / f"{token}.json")
        check(
            record["id"] == token
            and record["guided"] == item["guided"]
            and record["clean"] == item["clean"],
            "Mismatched response",
        )
        records[token] = record["answers"]
    payload = {
        "reviewer": name,
        "order": fingerprint(order),
        "records": records,
        "prompt": digest(PROMPT.read_bytes()),
        "schema": fingerprint(SCHEMA),
    }
    write(output, {"payload": payload, "sha256": fingerprint(payload)})


def decode(answers, a):
    """Restore original roles. The control criterion is absence of access at B."""
    if (
        not isinstance(answers, dict)
        or set(answers) != set(OBS + FIELDS)
        or not all(isinstance(answers[k], str) and answers[k] in VOTES for k in FIELDS)
        or not all(
            isinstance(answers[k], str) and 2 <= len(answers[k]) <= 125 for k in OBS
        )
    ):
        return {"items": "?????", "shadow_B": "?"}
    b = "Y" if a == "X" else "X"

    def vote(k):
        return VOTES[answers[k]]

    sides = vote("sidewalk_X") + vote("sidewalk_Y")
    both = "N" if "N" in sides else "?" if "?" in sides else "Y"
    clear = {"Y": "N", "N": "Y", "?": "?"}[vote("access_" + b)]
    items = (
        both + vote("access_" + a) + vote("continues_" + a) + clear + vote("comparable")
    )
    return {"items": items, "shadow_B": vote("shadow_" + b)}


def unblind(folder, frozen):
    order = verify_inputs(folder / "blind")
    runs = {}
    for path in frozen:
        seal_data = load(path)
        data = seal_data["payload"]
        name = data["reviewer"]
        check(
            seal_data["sha256"] == fingerprint(data)
            and data["order"] == fingerprint(order)
            and data["prompt"] == digest(PROMPT.read_bytes())
            and data["schema"] == fingerprint(SCHEMA)
            and set(data["records"]) == {r["id"] for r in order},
            "Incomplete or modified run",
        )
        check(name.strip() and name not in runs, "Missing or repeated reviewer name")
        runs[name] = data
    check(runs, "Supply at least one sealed run")
    keyfile = folder / "key.json"
    check(
        digest(keyfile.read_bytes()) == (folder / "key.sha256").read_text().strip(),
        "Key changed",
    )
    key = load(keyfile)
    check(key["order"] == fingerprint(order), "Wrong key for packet")
    halves = [{}, {}]
    for i, item in enumerate(order):
        entry = key["assignments"][item["id"]]
        phase = i // (len(order) // 2)
        case = entry["case"]
        check(
            entry["pass"] == phase + 1 and case not in halves[phase],
            "Invalid case assignment",
        )
        halves[phase][case] = (item, entry["original_A"])
    first, repeat = halves
    check(first.keys() == repeat.keys(), "Different case sets")
    for case, (image, label) in first.items():
        other, second = repeat[case]
        check(
            image["clean"] == other["clean"] and {label, second} == {"X", "Y"},
            "Repeat must reverse labels on the same aerial",
        )
    return {
        name: {
            case: {
                phase: decode(run["records"][mapping[case][0]["id"]], mapping[case][1])
                for phase, mapping in zip(("first", "repeat"), halves)
            }
            for case in first
        }
        for name, run in runs.items()
    }


def assemble(folder, human, frozen, output):
    """Join verified runs with private labels and export a compact Curio packet."""
    reviewers = unblind(folder, frozen)
    answers = {}
    with human.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            case = row["case_id"]
            check(case and case not in answers, "Duplicate or empty human case")
            items = [row[c].strip() for c in COLUMNS]
            check(all(v in ("Y", "N", "?") for v in items), "Invalid human answer")
            shadow = row.get("shadow_reported_at_B") or "?"
            answers[case] = {
                "items": "".join(items),
                "shadow_B": "?" if shadow == "Not reported" else shadow,
            }
    packet = {
        "schema": "sidewalk-pairs-v1",
        "human": answers,
        "reviewers": reviewers,
        "receipts": [digest(p.read_bytes()) for p in frozen],
    }
    summary, rows = compare_reviews(packet)
    output.mkdir(mode=0o700)
    write(output / "calibration.json", packet)
    write(output / "summary.json", summary)
    with (output / "checks.csv").open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(row for row in rows if row["check"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    for action, args in [
        (prepare, "source output"),
        (seal, "blind responses name output"),
        (assemble, "folder human output frozen"),
    ]:
        sub = commands.add_parser(action.__name__, help=action.__doc__)
        sub.set_defaults(action=action)
        for key in args.split():
            sub.add_argument(
                key,
                type=str if key == "name" else Path,
                nargs="+" if key == "frozen" else None,
            )
        if action == prepare:
            sub.add_argument("--seed", type=int, default=481702)
    params = vars(parser.parse_args())
    params.pop("action")(**params)
