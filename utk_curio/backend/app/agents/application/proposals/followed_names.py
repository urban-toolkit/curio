"""The names in a dataflow's texts as an agent's change of its connections
lands (``projects/followed_names.py``): a plan's removals and connections, and
the Undo of a node or of a scenario's copy, which takes theirs out."""

from __future__ import annotations

import copy
import functools
from typing import Callable

from utk_curio.backend.app.agents.application.errors import AgentServiceError
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.projects.followed_names import follow, nodes_of, output_kinds, take_texts, texts_of
from utk_curio.backend.app.projects.template_grammars import TemplateGrammars
from utk_curio.common.autk_data_compiler import AutkCompileError


class Following:
    """The names of a dataflow while one change lands, in one write or several.
    *spec* is the one its first write is made on, as ``dataflow_docs.live``
    handed it: each write has the texts follow from where they were there, so a
    connection taken out in one and drawn again in a later one leaves every name
    as it was. A text somebody changed between two writes is theirs."""

    def __init__(self, user_key: str, project_id: str, spec: dataflow_docs.Live):
        self.user_key, self.project_id = user_key, project_id
        self.was = copy.deepcopy(spec.base.get("dataflow") or {})
        self.kinds = functools.cache(lambda: output_kinds(None, user_key, project_id, {"dataflow": self.was}))
        #: The texts the last write left, by node.
        self._left: dict = {}

    def follow(self, now: dict) -> None:
        """Before a write: the texts of *now*, the dataflow as it writes it, follow."""
        first, held = nodes_of(self.was), nodes_of(now)
        for node_id, left in self._left.items():
            if node_id in held and texts_of(held[node_id]) == left:
                take_texts(held[node_id], first[node_id])
        self._left = {node_id: texts_of(held[node_id]) for node_id in self._followed(now)}

    def settle(self, written: dataflow_docs.Written, write: Callable[[dataflow_docs.Live], object]) -> None:
        """After it: a text somebody typed into as it was *written* kept its
        names, which follow in one more *write*, of the dataflow as it is then."""
        typed = [node_id for node_id in written.refused if node_id in self._left]
        spec = dataflow_docs.live(self.user_key, self.project_id) if typed else None
        if spec is None:
            return
        first, held = nodes_of(self.was), nodes_of(spec.get("dataflow") or {})
        for node_id in typed:
            if node_id in held:
                take_texts(first[node_id], held[node_id])
        if self._followed(spec.get("dataflow") or {}):
            write(spec)

    def _followed(self, now: dict) -> list[str]:
        try:
            return follow(self.was, now, self.kinds, packages=TemplateGrammars.for_account(self.user_key))
        except AutkCompileError as exc:
            raise AgentServiceError(f"The connections stay as they were. {exc}", 503) from exc
