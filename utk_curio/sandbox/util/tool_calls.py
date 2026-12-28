"""A call of a tool a node package defines for Curio's agents, in the process that makes it.

:func:`made` runs the call: Curio's own code rebuilds the node's input the
backend names and makes of it what the tool ``takes``, then the package's
modules, staged for this call, are importable for as long as its function runs,
and what the function returns becomes the answer's JSON
(``tool_answers.shaped``). The function gets first:

- ``output``: what a node gave, as a node below it gets it in ``input_0``;
- ``lines``: a layer of lines a map draws, a :class:`Lines`;

then the call's own parameters, by their names. What it prints is dropped.

With isolation on, the process is one of the call's own
(``runner.execute_tool``), and with it off the sandbox's
(``worker.execute_tool``). The server checks what either wrote
(``protocol.parse_tool_result``).
"""
from __future__ import annotations

import contextlib
import functools
import os

from utk_curio.sandbox.util import tool_answers

#: What a tool's function is handed first (``packages/domain/tools.py``'s ``TAKES``).
LINES, OUTPUT = "lines", "output"
#: The most characters of a text of the data an answer holds, unless the
#: function asks for fewer or more (:meth:`Lines.cut`).
CUT = 120


class Lines:
    """A layer of lines a map draws, as a tool's function is handed it, with
    the edits its Map Editor holds, run or not.

    - ``table``: a GeoDataFrame with a row for each line that has a length, in
      the layer's order, every column of it, in the layer's own coordinate
      system;
    - ``key``: the column that names each line; ``ids``: what it holds of each
      row, a number or a text; ``names``: each id as people read it;
    - ``node``: the name of the map; ``editor``: the name of the Map Editor
      that feeds it, None when none does.

    And, for a tool that changes the lines, whose edits go into that Map
    Editor's list:

    - ``new_ids``: ids no line has, for those it adds: ``next(lines.new_ids)``
      is one;
    - ``room``: how many characters of edits the list has room for
      (:meth:`size`);
    - ``earlier``: ``table`` as it would be had this agent taken out none of
      its lines in the calls before, ``table`` itself when it took out none;
    - ``made``: what the calls of this tool changed there for the message so
      far, in order, a dict each: the ``label`` it gave the change, how many
      ``edits`` that was, and how many lines it ``added`` and ``removed``.
    """

    def __init__(self, layers, layer, call):
        from utk_curio.sandbox.util import js_values
        from utk_curio.sandbox.util.map_layers import PlacesById

        self.table = _handed(layer.table, layer.kept, layer.crs)
        self.key, self.ids = layer.key, layer.ids
        self.names = [js_values.string(one) for one in layer.ids]
        self.node, self.editor = call.get("node"), call.get("editor")
        self._layers, self._layer, self._change = layers, layer, call.get("change") or {}
        self._places = PlacesById(layer.ids)
        self.made = self._change.get("made") or []

    def find(self, line_id) -> list:
        """The rows of ``table`` whose line the id *line_id* names: those that
        hold it, else those whose id reads the same. None for no line's id."""
        return list(self._places.of(line_id))

    def cut(self, text, most=CUT) -> str:
        """*text*, one the data holds, as an answer says it: at most *most*
        characters, cut where white space stands, with the mark of a cut."""
        return tool_answers.cut(tool_answers.whole(str(text)), most)

    @functools.cached_property
    def _into(self):
        """The Map Editor that holds the lines (``line_edits.LineEdits``), None
        when none does."""
        from utk_curio.sandbox.util.line_edits import LineEdits

        return LineEdits(self._layers, self._layer) if self._layer.layer.held is not None else None

    @functools.cached_property
    def new_ids(self):
        from utk_curio.sandbox.util import line_edits

        return line_edits.new_ids(self._into.taken if self._into else self.ids)

    @functools.cached_property
    def room(self) -> int:
        return max(0, self._change.get("most", 0) - (self._into.written if self._into else 0))

    @functools.cached_property
    def earlier(self):
        from utk_curio.sandbox.util.map_layers import _lines_in

        before = self._into.before_removals_of(self._change.get("by")) if self._into else None
        return self.table if before is None else _handed(before, _lines_in(before)[0], self._layer.crs)

    def size(self, edits, label) -> int:
        """How many characters *edits*, those of one change under the label
        *label*, take in the Map Editor's list."""
        if self._into is None:
            return 0
        edits, _left = self._into.completed(edits, lambda line_id: next(iter(self.find(line_id)), None))
        return self._into.characters([{**edit, "label": f"{self._change.get('by')}, {label}"} for edit in edits])


def _handed(table, kept, crs):
    """The lines of *table*, those *kept* names, a row each, in the coordinate
    system *crs* when the table names none."""
    from utk_curio.sandbox.reads import geo_open

    table = table[kept].reset_index(drop=True)
    return geo_open.with_crs(table, crs) if table.crs is None else table


def made(request, folder) -> dict:
    """What the call *request* asks for (``protocol.build_tool_request``)
    answers, as the process that makes it writes it: ``{"ok": true, "answer",
    "read"}``, *read* saying which layer of lines it was of
    (:func:`_of_lines`), or ``{"ok": false, "refused": {"status", "code",
    "message", "meta"}}``. *folder* is the call's own, where its input and the
    package's modules are staged."""
    from utk_curio.sandbox.reads import ReadRefused, refusal_of, without_folders
    from utk_curio.sandbox.util.rasters import RasterRefused, close_datasets

    call, value = request["tool"], None
    try:
        if call["takes"] == LINES:
            value = _input(request, folder)
            first, count, read = _of_lines(request, value)
        else:
            value = first = _output(request, folder)
            count, read = (len(first) if hasattr(first, "columns") else 0), {}
        return {"ok": True, "answer": _answered(request, folder, first, count), "read": read}
    except (ReadRefused, RasterRefused) as refused:
        return {"ok": False, "refused": {
            "status": refused.status, "code": refused.code, "message": without_folders(str(refused), [folder]),
            "meta": refused.meta,
        }}
    except Exception as exc:  # noqa: BLE001 - every failure of a call is its answer
        return {"ok": False, "refused": refusal_of(exc, [folder])}
    finally:
        close_datasets(value)


def _input(request, folder):
    """The input the call names, as a run of the node it feeds gets it."""
    from utk_curio.sandbox.isolation.child import rebuild_input

    return rebuild_input(request["input"], folder, request.get("accounts") or ())


def _output(request, folder):
    """What a node gave, as a node below it gets it in ``input_0``."""
    from utk_curio.sandbox.isolation.child import node_inputs
    from utk_curio.sandbox.util import input_names, own_files

    accounts = request.get("accounts") or ()
    inputs = node_inputs(request["input"], folder, request.get("data_type"), [0], accounts)
    return own_files.owned(inputs, accounts).get(input_names.input_name(0))


def _of_lines(request, value) -> tuple:
    """``(lines, count, read)``: the layer of lines the call names of those a
    map draws from the input *value* (``map_layers.layer_of_lines``), as the
    function is handed it; how many it has; and what an answer says it read:
    the layer's name and workspace, the key, how many edits of the Map Editor
    are applied and how many of them a run skips, and how many lines share
    their id with another."""
    from utk_curio.sandbox.util import map_layers

    call = request["tool"]
    layers = map_layers.MapLayers(value, {
        **(call.get("map") or {}), "slots": request.get("input_slots"), "dataType": request.get("data_type"),
    })
    layer = map_layers.layer_of_lines(layers, call.get("layer"), call.get("key"))
    return Lines(layers, layer, call), len(layer.ids), {
        **map_layers.answered_as(layer.name, layer.layer), "key": layer.key, "edits": layers.edits,
        "editsUnmatched": layers.unmatched, "sharedIds": map_layers._sharing(layer.ids),
    }


def _answered(request, folder, first, count) -> dict:
    """What the call's function returns for *first* and its parameters, as the
    answer's JSON (``tool_answers.shaped``). A function that raises, or that
    returns what is no answer, refuses the call, in the error's own words, and
    so does Curio's own refusal of what it asked of *first*, in Curio's."""
    import importlib

    from utk_curio.sandbox.reads import ReadRefused
    from utk_curio.sandbox.util.package_modules import importable

    call, modules = request["tool"], request.get("package_modules") or {}
    names = tuple(modules.get("names") or ())
    source = os.path.join(folder, modules["root"]) if names else None
    with importable(source, names), _printing_nothing():
        try:
            function = getattr(importlib.import_module(call["module"]), call["function"])
            return tool_answers.shaped(function(first, **(call.get("parameters") or {})), call, count)
        except ReadRefused:
            raise
        except tool_answers.BadAnswer as bad:
            raise _refused("tool-answer", str(bad), folder) from None
        except MemoryError:
            raise _refused("tool-memory", "the tool ran out of memory", folder) from None
        # What a function does to end its process, sys.exit() included, ends its call alone.
        except BaseException as exc:
            raise _refused("tool-raised", _said(exc, source or folder), folder) from None


@contextlib.contextmanager
def _printing_nothing():
    with open(os.devnull, "w", encoding="utf-8") as nothing, \
            contextlib.redirect_stdout(nothing), contextlib.redirect_stderr(nothing):
        yield


def _refused(code, why, folder):
    """The refusal of a call whose function failed: *why*, in the error's own
    words, which name no folder of the call's."""
    from utk_curio.sandbox.reads import ReadRefused, without_folders

    why = tool_answers.cut(tool_answers.whole(without_folders(why, [folder])), tool_answers.MOST_WHY)
    return ReadRefused(422, code, why, {"why": why})


def _said(exc, source) -> str:
    """*exc*, raised by a tool's function, as Python names it, with the last
    line of the package's modules, which are in *source*, it went through."""
    import traceback

    within = os.path.join(os.path.abspath(source), "")
    at = [f" in {os.path.abspath(frame.filename)[len(within):]}, line {frame.lineno}"
          for frame in traceback.extract_tb(exc.__traceback__) if os.path.abspath(frame.filename).startswith(within)]
    return f"{type(exc).__name__}{at[-1] if at else ''}: {exc}"
