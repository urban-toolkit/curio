"""What a node's code asks ``curio_load_tiles`` for, read out of its text
(``execution/tile_calls.py``): each value by hand, what a name stands for, and
the bounds on what a read looks at, which are counted and never timed."""

from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path

import pandas as pd
import pytest

import utk_curio
from utk_curio.backend.app.execution import tile_calls
from utk_curio.backend.app.execution.tile_calls import Call, Dataset, Input, calls_in
from utk_curio.common import tile_files
from utk_curio.common.tile_grid import call_key
from utk_curio.sandbox.util.collections import make_collection_helpers

PICKED = '["19/134528/194864", "19/134529/194864"]'
IDS = ("19/134528/194864", "19/134529/194864")
BOX = (-87.64, 41.87, -87.62, 41.88)

#: The line a run on the server puts before a node's code.
SEED = "import numpy as _np; _np.random.seed(42); import random as _rnd; _rnd.seed(42)\n"


def only_call(code: str) -> Call:
    """The one call *code* holds."""
    (call,) = calls_in(code)
    return call


# ---- What an argument holds ----


@pytest.mark.parametrize("argument, written, held", [
    ("most", "48", 48),
    ("most", "0", 0),
    ("most", "1_000_000_000_000", 10**12),
    ("most", "16 * 48", 768),
    ("most", "2 * 3 * 4", 24),
    ("most", "-1", -1),
    ("most", "--1", 1),
    ("most", "16 * -3", -48),
    ("most", "int(48)", 48),
    ("most", "int('48')", 48),
    ("most", "int(48.9)", 48),
    ("most", "16 * int('48')", 768),
    ("most", "int(16 * 48)", 768),
    ("zoom", "19", 19),
    ("zoom", "19.0", 19),
    ("tiles", "None", None),
    ("tiles", "[]", ()),
    ("tiles", PICKED, IDS),
    ("tiles", "('19/134528/194864',)", ("19/134528/194864",)),
    ("tiles", "[7, -7.5, 2 * 3, 'a']", (7, -7.5, 6, "a")),
    ("bounds", "(-87.64, 41.87, -87.62, 41.88)", BOX),
    ("bounds", "[-88, 41.87, 1e1, int('42')]", (-88, 41.87, 10.0, 42)),
])
def test_a_value_the_code_writes_out_is_read(argument, written, held):
    call = only_call(f"rows = curio_load_tiles(input_0, {argument}={written})")

    assert getattr(call, argument) == held
    assert type(getattr(call, argument)) is type(held)
    assert call == Call(Input(0), **{argument: held}, key=call_key(**{argument: held}))


@pytest.mark.parametrize("argument, written", [
    ("tiles", "'19/134528/194864'"), ("tiles", "19"), ("bounds", "'a box'"), ("bounds", "3"),
    ("zoom", "'19'"), ("zoom", "19.5"), ("zoom", "[19]"), ("most", "'48'"), ("most", "1e999"), ("most", "()"),
    # A whole number, past a million million.
    ("most", "1e13"),
])
def test_a_value_of_another_kind_than_the_argument_takes_is_not_read(argument, written):
    assert only_call(f"rows = curio_load_tiles(input_0, {argument}={written})") == Call(Input(0), unread=argument)


@pytest.mark.parametrize("argument, place", [("most", "{}"), ("tiles", "{}"), ("tiles", "[{}]")])
@pytest.mark.parametrize("written", [
    # A list holds numbers and texts, and nothing else.
    "[[1, 2], [3, 4]]", "[(1, 2)]", "[None]", "[True]", "[1, *more]",
    # Neither a number nor a text.
    "True", "b'19'", "f'{19}'", "...", "1j", "{1}", "{1: 2}", "lambda: 1",
    # Past a million million, at the end or on the way there.
    "1_000_000_000_001", "-1_000_000_000_001", "1_000_000 * 1_000_001", "1_000_000 * 1_000_001 * 0",
    # Sums and calls the reader does not work out.
    "+1", "~1", "1 + 1", "10 ** 3", "10 / 2", "2.0 * 3", "'a' * 3", "[1] * 3",
    "int()", "int('many')", "int([1])", "int(None)", "int(48, 10)", "int(x=48)", "int(1e999)", f"int('{'0' * 40}1')",
    "float(48)", "len([1])", "sizes[0]", "sizes.most", "[n for n in range(3)]", "1 if True else 2", "(yield)",
    # Names of no value, or of a photo.
    "unknown", "input_0", "curio_load_collection('a.photo')",
])
def test_a_value_only_the_code_can_work_out_is_not_read(written, argument, place):
    call = only_call(f"rows = curio_load_tiles(input_0, zoom=19, {argument}={place.format(written)})")

    assert call == Call(Input(0), zoom=19, unread=argument)


def test_a_value_is_followed_through_thirty_operations_and_no_more():
    def of_products(count):
        return only_call(f"curio_load_tiles(input_0, most={' * '.join(['1'] * (count + 1))})")

    assert of_products(tile_calls.DEEPEST).most == 1
    assert of_products(tile_calls.DEEPEST + 1).unread == "most"


# ---- What a name stands for ----


def test_a_name_given_its_value_on_a_line_above_stands_for_it():
    call = only_call(textwrap.dedent(f"""
        picked = [
            "19/134528/194864",
            "19/134529/194864",
        ]
        box = {BOX}
        windows = int(48)
        most = 16 * windows
        rows = curio_load_tiles(
            input_0, picked, box,
            zoom=19, most=most,
        )
    """))

    assert call == Call(Input(0), IDS, BOX, 19, 768, key=call_key(IDS, BOX, 19, 768))


@pytest.mark.parametrize("before, after", [
    ("", "n = 5"),
    ("n = 5\n", "n = 6"),
    ("n = 5\nn = 6\n", ""),
    ("n = 5\nn += 1\n", ""),
    ("n = 5\ndel n\n", ""),
    ("n = n\n", ""),
    ("n: int = 5\n", ""),
    ("n = m = 5\n", ""),
    ("n, m = 5, 6\n", ""),
    ("for n in (5,):\n    pass\n", ""),
    ("for each in (1, 2):\n    n = 5\n", ""),
    ("while True:\n    n = 5\n    break\n", ""),
    ("if True:\n    n = 5\n", ""),
    ("try:\n    n = 5\nfinally:\n    pass\n", ""),
    ("with a_lock:\n    n = 5\n", ""),
    ("with a_lock as n:\n    pass\n", ""),
    ("def f():\n    n = 5\n", ""),
    ("n = 5\ndef f(n):\n    pass\n", ""),
    ("n = 5\ndef f():\n    global n\n", ""),
    ("n = 5\ndef n():\n    pass\n", ""),
    ("n = 5\nclass n:\n    pass\n", ""),
    ("n = 5\nimport n\n", ""),
    ("n = 5\nimport n.m\n", ""),
    ("n = 5\nfrom m import a as n\n", ""),
    ("n = 5\nx = [n for n in (1, 2)]\n", ""),
    ("n = 5\nx = (n := 6)\n", ""),
    ("n = 5\ntry:\n    pass\nexcept ValueError as n:\n    pass\n", ""),
    ("n = 5\nmatch x:\n    case n:\n        pass\n", ""),
    ("n = 5\nmatch x:\n    case [1, *n]:\n        pass\n", ""),
    ("n = 5\nmatch x:\n    case {'a': 1, **n}:\n        pass\n", ""),
])
def test_a_name_that_may_hold_another_value_by_the_call_is_not_read(before, after):
    call = only_call(f"{before}rows = curio_load_tiles(input_0, most=n)\n{after}")

    assert call == Call(Input(0), unread="most")


def test_a_name_given_its_value_on_the_line_of_the_call_is_not_read():
    call = only_call("n = 5; rows = curio_load_tiles(input_0, most=n)")

    assert call == Call(Input(0), unread="most")


# ---- Which photo ----


@pytest.mark.parametrize("code", [
    "rows = curio_load_tiles({photo}, zoom=19)",
    "rows = curio_load_tiles(photo={photo}, zoom=19)",
    "rows = curio_load_tiles(zoom=19, photo={photo})",
    "aerial = {photo}\nrows = curio_load_tiles(aerial, zoom=19)",
    "aerial = {photo}\nsame = aerial\nrows = curio_load_tiles(photo=same, zoom=19)",
])
@pytest.mark.parametrize("written, photo", [
    ("input_0", Input(0)),
    ("input_12", Input(12)),
    ('curio_load_collection("gov.county.photo-2025")', Dataset("gov.county.photo-2025")),
])
def test_the_photo_is_an_input_of_the_node_or_a_dataset_the_code_loads_by_its_id(written, photo, code):
    assert only_call(code.format(photo=written)) == Call(photo, zoom=19, key=call_key(zoom=19))


def test_an_input_the_code_gives_another_value_is_that_value():
    assert only_call("input_0 = input_1\nrows = curio_load_tiles(input_0)").photo == Input(1)


@pytest.mark.parametrize("code", [
    "curio_load_tiles()",
    "curio_load_tiles(zoom=19)",
    "curio_load_tiles(None)",
    "curio_load_tiles('a.photo')",
    "curio_load_tiles(aerial)",
    "curio_load_tiles(input_)",
    "curio_load_tiles(input_00)",
    "curio_load_tiles(input_1000)",
    "curio_load_tiles(inputs[0])",
    "curio_load_tiles(curio_load_data('a.photo'))",
    "curio_load_tiles(curio_load_collection())",
    "curio_load_tiles(curio_load_collection('a.photo', 1))",
    "curio_load_tiles(curio_load_collection('a photo'))",
    "curio_load_tiles(curio_load_collection(f'a.photo'))",
    "curio_load_tiles(curio_load_collection('a.photo').head(1))",
    "the_id = 'a.photo'\ncurio_load_tiles(curio_load_collection(the_id))",
    "curio_load_collection = other\ncurio_load_tiles(curio_load_collection('a.photo'))",
    "input_0 = input_0.head(1)\ncurio_load_tiles(input_0)",
    "aerial = input_0\naerial = aerial.head(1)\ncurio_load_tiles(aerial)",
])
def test_a_photo_only_the_code_can_tell_is_not_known(code):
    call = only_call(code)

    assert (call.photo, call.key, call.unread) == (None, None, "photo")


# ---- What a call is ----


@pytest.mark.parametrize("sent", ["as it is written", "as a run on the server sends it", "under notes"])
@pytest.mark.parametrize("code, tiles, most", [
    (f"""model = curio_load_model("a.model")
photo = curio_load_tiles(input_0, tiles={PICKED}, zoom=19, most=16 * int(48))
return segment(photo, model, curio_output_file, max_windows=int(48))""", IDS, 768),
    (f"""max_windows = int(48)
photo = curio_load_tiles(input_0, tiles={PICKED}, zoom=19, most=16 * max_windows)
return segment(photo, max_windows=max_windows)""", IDS, 768),
    (f"""photo = curio_load_tiles(input_0, tiles={PICKED}, zoom=19)
return screen(photo, input_1)""", IDS, None),
], ids=["a model's node", "a setting with a name", "a node of two inputs"])
def test_the_code_of_a_node_is_read_however_its_lines_are_indented(code, tiles, most, sent):
    if sent == "as a run on the server sends it":
        code = textwrap.indent(SEED + code, "    ")
    elif sent == "under notes":
        code = "# What this node reads.\n\n" + textwrap.indent(code, "    ")

    assert only_call(code) == Call(Input(0), tiles, zoom=19, most=most, key=call_key(tiles, None, 19, most))


def test_every_call_is_read_in_the_order_of_the_code_wherever_it_stands():
    code = textwrap.dedent("""
        def later():
            return curio_load_tiles(input_1, zoom=2)
        if later:
            a = curio_load_tiles(input_0, zoom=1)
        b = [curio_load_tiles(input_2, zoom=3), curio_load_tiles(input_3, zoom=4)]
        c = curio_load_tiles(curio_load_tiles(input_4, zoom=6), zoom=5)
    """)

    assert [(call.photo, call.zoom) for call in calls_in(code)] == [
        (Input(1), 2), (Input(0), 1), (Input(2), 3), (Input(3), 4), (None, 5), (Input(4), 6),
    ]


@pytest.mark.parametrize("arguments, unread", [
    ("*photos", "photo"),
    ("input_0, *more", "tiles"),
    ("input_0, None, *more", "bounds"),
    ("input_0, **more", "tiles"),
    (f"input_0, zoom=19.5, tiles={PICKED}, **more", "tiles"),
    ("input_0, bounds=a_box, tiles=picked", "tiles"),
    ("aerial, tiles=picked", "photo"),
])
def test_a_call_that_is_not_read_whole_names_the_first_argument_in_the_way_and_has_no_key(arguments, unread):
    call = only_call(f"rows = curio_load_tiles({arguments})")

    assert (call.unread, call.key) == (unread, None)


@pytest.mark.parametrize("arguments", [
    "input_0, None, None, 19, 48, 1", "input_0, tile=3", "input_0, None, tiles=None", "input_0, photo=input_0",
])
def test_a_call_python_refuses_is_not_read_and_the_node_fails_in_pythons_words(arguments):
    code = f"rows = curio_load_tiles({arguments})"

    assert only_call(code) == Call(None, unread="photo")
    with pytest.raises(TypeError, match=r"curio_load_tiles\(\)"):
        run_after_its_calls_are_read(code)


def test_a_call_has_the_key_of_the_arguments_it_is_made_with_and_no_other():
    call = only_call(
        f"picked = {PICKED}\n"
        "rows = curio_load_tiles(input_0, picked, zoom=19.0, most=2 * 8)\n"
        "picked.append('a')"
    )

    assert call.key == call_key(tiles=list(IDS), zoom=19, most=16)
    assert call.key != call_key(tiles=[*IDS, "a"], zoom=19, most=16)


@pytest.mark.parametrize("code", [
    "",
    "x = 1",
    "# curio_load_tiles(input_0)",
    "x = 'curio_load_tiles(input_0)'",
    '"""\ncurio_load_tiles(input_0)\n"""',
    "load = curio_load_tiles",
    "x = other.curio_load_tiles(input_0)",
    "x = my_curio_load_tiles(input_0)",
    "def curio_load_tiles(photo):\n    return photo\ncurio_load_tiles(input_0)",
    "from my_tiles import curio_load_tiles\ncurio_load_tiles(input_0)",
])
def test_code_that_does_not_call_the_function_has_no_call(code):
    assert calls_in(code) == ()


@pytest.mark.parametrize("code", [
    "curio_load_tiles(input_0, tiles=[",
    "curio_load_tiles(input_0) = 3",
    "if True:\ncurio_load_tiles(input_0)",
    "    curio_load_tiles(input_0)\n  y = 2",
    "curio_load_tiles(input_0)\0",
    None,
    b"curio_load_tiles(input_0)",
])
def test_code_that_does_not_parse_has_no_call(code):
    assert calls_in(code) == ()


# ---- What the code then finds ----


def run_after_its_calls_are_read(code: str) -> dict:
    """*code* run with the function a node has, holding for the calls
    :func:`calls_in` reads one tile each, ``16/<call>/0``: the names it leaves."""
    tiles = {
        "a.photo": {"folder": None, "calls": {
            call.key: [[f"16/{n}/0", None]] for n, call in enumerate(calls_in(code)) if call.key
        }},
    }
    names = {
        "input_0": pd.DataFrame([{"ext": "tiles", "dataset_id": "a.photo"}]),
        "curio_load_tiles": make_collection_helpers(None, {}, None, tiles=tiles)["curio_load_tiles"],
    }
    exec(code, names)
    return names


@pytest.mark.parametrize("code", [
    "rows = curio_load_tiles(input_0)",
    "rows = curio_load_tiles(input_0, None, None, None, None)",
    f"rows = curio_load_tiles(input_0, {PICKED})",
    f"rows = curio_load_tiles(input_0, tiles={IDS}, zoom=19)",
    f"rows = curio_load_tiles(input_0, tiles={PICKED}, zoom=19.0, most=16 * int(48))",
    f"picked = {PICKED}\nwindows = int('48')\n"
    "rows = curio_load_tiles(photo=input_0, tiles=picked, zoom=int(19.5), most=16 * windows)",
    f"box = {BOX}\nrows = curio_load_tiles(input_0, bounds=box)",
    f"rows = curio_load_tiles(input_0, None, {list(BOX)}, 19)",
    "rows = curio_load_tiles(input_0, bounds=[-88, 41.87, 1e1, 2 * 21], zoom=19, most=--3)",
    "rows = curio_load_tiles(input_0, tiles=[7, -7.5, 1e3], most=0)",
    "same = input_0\nrows = curio_load_tiles(same, tiles=('19/134528/194864',), zoom=int('19'))",
])
def test_the_function_finds_each_call_by_what_was_read_of_it(code):
    assert run_after_its_calls_are_read(code)["rows"]["tile_id"].tolist() == ["16/0/0"]


def test_each_call_of_a_photo_finds_its_own_tiles():
    names = run_after_its_calls_are_read(
        "a = curio_load_tiles(input_0, zoom=1)\n"
        "b = curio_load_tiles(input_0, zoom=3)\n"
    )

    assert (names["a"]["tile_id"].tolist(), names["b"]["tile_id"].tolist()) == (["16/0/0"], ["16/1/0"])


@pytest.mark.parametrize("code", [
    f"picked = {PICKED}\npicked.append('19/134530/194864')\nrows = curio_load_tiles(input_0, tiles=picked, zoom=19)",
    f"picked = {PICKED}\npicked[0] = '19/134530/194864'\nrows = curio_load_tiles(input_0, tiles=picked, zoom=19)",
    f"picked = {PICKED}\ndel picked[0]\nrows = curio_load_tiles(input_0, tiles=picked, zoom=19)",
], ids=["one more", "another", "one fewer"])
def test_a_list_changed_after_the_line_it_was_read_from_is_refused_as_the_node_runs(code):
    assert only_call(code).tiles == IDS

    with pytest.raises(ValueError, match="^tiles must be a list in the code"):
        run_after_its_calls_are_read(code)


# ---- What a read costs ----


def looked_at_most(code: str) -> int:
    """The most a read of *code* may look at when no key repeats a long list:
    each part of the tree once, each value once, and each character of a key."""
    return 3 * len(code)


def test_code_that_does_not_name_the_function_is_not_looked_at():
    reader = tile_calls.Reader("x = [1, 2, 3]\n" * 1_000)

    assert (reader.calls, reader.looked_at) == ((), 0)


def test_code_past_the_greatest_length_is_not_looked_at():
    code = "curio_load_tiles(input_0)\n"
    code += "#" * (tile_files.MOST_CODE - len(code))
    assert len(calls_in(code)) == 1

    reader = tile_calls.Reader(code + "#")

    assert (reader.calls, reader.looked_at) == ((), 0)


def test_names_that_each_hold_the_one_above_twice_do_not_double_what_is_looked_at():
    for lines in (2, 40):
        code = "a0 = [1, 2]\n" + "".join(f"a{n + 1} = [a{n}, a{n}]\n" for n in range(lines))
        code += f"curio_load_tiles(input_0, a{lines})"

        reader = tile_calls.Reader(code)

        assert [call.unread for call in reader.calls] == ["tiles"]
        assert reader.looked_at <= looked_at_most(code)


def test_a_product_ends_at_the_first_number_that_is_too_great():
    for lines, most, unread in ((1, 10**12, None), (2, None, "most"), (40, None, "most")):
        code = "a0 = 1_000_000\n" + "".join(f"a{n + 1} = a{n} * a{n}\n" for n in range(lines))
        code += f"curio_load_tiles(input_0, most=a{lines})"

        reader = tile_calls.Reader(code)

        assert [(call.most, call.unread) for call in reader.calls] == [(most, unread)]
        assert reader.looked_at <= looked_at_most(code)


def test_a_chain_of_ten_thousand_names_is_followed_to_its_end():
    code = "a0 = 7\n" + "".join(f"a{n + 1} = a{n}\n" for n in range(10_000)) + "curio_load_tiles(input_0, most=a10000)"

    reader = tile_calls.Reader(code)

    assert [call.most for call in reader.calls] == [7]
    assert reader.looked_at <= looked_at_most(code)


def test_ten_thousand_calls_are_each_read_once():
    code = "curio_load_tiles()\n" * 10_000

    reader = tile_calls.Reader(code)

    assert len(reader.calls) == 10_000
    assert reader.looked_at <= looked_at_most(code)


def test_a_long_list_that_many_calls_name_is_written_into_keys_up_to_a_bound():
    ids = ", ".join(f'"19/{134528 + n}/194864"' for n in range(2_000))
    code = f"picked = [{ids}]\n" + "curio_load_tiles(input_0, picked)\n" * 4_000

    reader = tile_calls.Reader(code)
    read = [call.unread is None for call in reader.calls]

    assert len(read) == 4_000 and read[0] and not read[-1]
    assert read == sorted(read, reverse=True), "a call after one that was not read has its key"
    assert {call.unread for call in reader.calls} == {None, "tiles"}
    assert reader.looked_at <= looked_at_most(code) + tile_calls.MOST_WRITTEN


def test_every_id_that_fits_in_code_of_the_greatest_length_is_read():
    longest_id = '"24/16777215/16777215",'
    count = (tile_files.MOST_CODE - 40) // len(longest_id)
    code = f"curio_load_tiles(input_0, [{longest_id * count}])"
    assert len(code) <= tile_files.MOST_CODE

    assert len(only_call(code).tiles) == count


#: Reads texts nested far deeper than Python takes, and one the parser warns
#: of, and says of each that it came back.
READS_DEEP_CODE = r"""
from utk_curio.backend.app.execution.tile_calls import calls_in

def most(value):
    return f"curio_load_tiles(input_0, most={value})"

nested = {
    "parentheses": lambda deep: most("(" * deep + "1" + ")" * deep),
    "lists": lambda deep: most("[" * deep + "1" + "]" * deep),
    "dicts": lambda deep: most("{1:" * deep + "1" + "}" * deep),
    "calls": lambda deep: most("int(" * deep + "1" + ")" * deep),
    "calls of the function": lambda deep: most("curio_load_tiles(" * deep + ")" * deep),
    "calls in a row": lambda deep: most("a" + "()" * deep),
    "attributes": lambda deep: most("a" + ".a" * deep),
    "items": lambda deep: most("a" + "[1]" * deep),
    "signs": lambda deep: most("-" * deep + "1"),
    "powers": lambda deep: most("1" + "**1" * deep),
    "products": lambda deep: most("1" + "*1" * deep),
    "sums": lambda deep: most("1" + "+1" * deep),
    "nots": lambda deep: most("not " * deep + "1"),
    "lambdas": lambda deep: most("lambda:" * deep + "1"),
    "conditions": lambda deep: most("1" + " if 1 else 1" * deep),
    "branches": lambda deep: "if 1:\n pass\n" + "elif 1:\n pass\n" * deep + most("1"),
    "escapes": lambda deep: most("[" + r"'\q'," * deep + "]"),
}
for name, code in nested.items():
    for deep in (50, 1_000, 5_000, 14_000, 60_000):
        calls_in(code(deep))
    print(name, "came back")
"""


@pytest.fixture(scope="module")
def deep_code_read():
    """The run of :data:`READS_DEEP_CODE` in a process of its own, which is
    what a parser that runs out of stack would take down."""
    return subprocess.run(
        [sys.executable, "-c", READS_DEEP_CODE], cwd=Path(utk_curio.__file__).resolve().parent.parent,
        capture_output=True, text=True, timeout=240,
    )


def test_code_nested_beyond_measure_does_not_end_the_process_that_reads_it(deep_code_read):
    assert deep_code_read.returncode == 0, deep_code_read.stderr[-2_000:]
    assert deep_code_read.stdout.count("came back") == READS_DEEP_CODE.count("lambda deep:")


def test_what_the_parser_warns_of_in_a_nodes_code_is_not_printed_by_the_reader(deep_code_read):
    assert r"\q" not in deep_code_read.stderr
