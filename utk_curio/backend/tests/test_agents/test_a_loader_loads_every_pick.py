"""Step 5.39 of the agent chat plan, item 1: a loader's code loads every
dataset picked for it.

#1700 named it in its Limits: the gate passed a loader's code that read any
one of the Data Catalog datasets the user picked for it on its card, since
#411's check refuses only code that reads none of them, and Solve this node's
first round runs the code the loader holds as it is, which may read its Data
widget alone. So a loader was built loading one dataset of three picked.

Every place that judges a loader's code against the source the user picked
follows one rule now: code that leaves out a picked dataset is refused,
naming the picks it leaves out, and the next round loads them, as after any
other refusal of the gate. The places are a Solve's verified rounds and its
write without a run, Solve this node, whose first round runs the code the
loader holds, the build a pick starts by itself, which is Solve this node,
Build & validate and a plan row's Solve. The refusal is the
code's own: no source is missing, so the loader's Dataset Finder is not asked
again. A loader's one Data widget and its one pick are built as before.

Item 4: a pick names its datasets on the loader where a widget or the goal held
what sent it to its card. Picks named nowhere on it, as with a goal that writes
no such id, or a pick made while the listing could not be read, are loaded all
the same.

Names main lacks are read inside each test, so the module imports on main and
each test fails at its own check.
"""

from __future__ import annotations

import pytest

from utk_curio.backend.app.agents.application.solve import budgets
from utk_curio.backend.app.datasets.domain.code_refs import dataset_widget_ids
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import (
    _a_dataset,
    _Harness,
    _solve_this_node,
    _the_loader_holds,
)
from utk_curio.backend.tests.test_agents.test_finder_candidates_usable import _catalog_candidates
from utk_curio.backend.tests.test_agents.test_no_dataset_swap import CHIP, TYPO
from utk_curio.backend.tests.test_agents.test_what_the_finder_is_told import _inputs

#: The titles of the datasets the user picks, in the order picked.
TITLES = ("Bilby counts", "Wombat counts", "Quokka counts")
#: Another id no listing holds, for a loader's second Data widget.
OTHER = "imported.x0a1b2c3d4e6f"


def _reads_each(dataset_ids) -> str:
    """A loader's code that reads each of *dataset_ids* from the Data Catalog."""
    names = [f"d{at}" for at in range(len(dataset_ids))]
    reads = "\n".join(f'{name} = curio_load_data("{dataset_id}")' for name, dataset_id in zip(names, dataset_ids))
    return f"{reads}\nreturn [{', '.join(names)}]"


def _offered(user, count: int = 3) -> tuple[list[str], str]:
    """*count* datasets the user imported into the Data Catalog, which no
    dataflow holds, and the Dataset Finder's reply that offers them, in that
    order."""
    picked = [_a_dataset(user, title) for title in TITLES[:count]]
    rows = [(dataset_id, title, 90 - 5 * at) for at, (dataset_id, title) in enumerate(zip(picked, TITLES))]
    return picked, _catalog_candidates(*rows)


def _picks(h, dataset_ids, monkeypatch) -> None:
    """The user's pick of the Data Catalog rows *dataset_ids* on the card of
    the loader's Dataset Finder, ticked in that order. The pick records the
    source and starts no build of its own (``_delegate_confirmed_fetch``), so
    the place each test names builds the loader."""
    from utk_curio.backend.app.agents.application import dataset_selection

    with monkeypatch.context() as no_build:
        no_build.setattr(dataset_selection, "_delegate_confirmed_fetch", lambda *args, **kwargs: None)
        r = h.client.post(
            f"/api/agents/projects/{h.pid}/attachments/{h.finder_attachment_id()}/dataset-selection",
            json={"picks": [{"lane": "catalog", "key": dataset_id} for dataset_id in dataset_ids]},
            headers=_auth(h.token),
        )
    assert r.status_code == 200, r.get_data(as_text=True)


def _left_out(frame: str, picked: list[str]) -> list[str]:
    """The picks of *picked*, in the order picked, that the refusal the
    builder's call *frame* corrects names."""
    error = str(_inputs(frame).get("validationError") or "")
    return [dataset_id for dataset_id in picked if dataset_id in error]


#: Each place that builds a loader from the source picked for it, as a person
#: starts it: its first ask asks the loader's Dataset Finder, and the loader
#: waits for the pick; its second builds the loader.
ENTRIES = {
    "a Solve": lambda h: h.solve(),
    "Solve this node": lambda h: _solve_this_node(h, h.node_builder_attachment_id()),
    "Build & validate": lambda h: h.simulate("auto"),
    "a plan row's Solve": lambda h: h.validate("load"),
}


class TestALoaderLoadsEveryPick:
    """A loader whose Dataset Finder offered datasets of the Data Catalog, all
    of them picked, is built only from code that loads every one of them."""

    @pytest.fixture(autouse=True)
    def _six_actions(self, monkeypatch):
        monkeypatch.setattr(budgets, "SIMULATE_MAX_ACTIONS", 6)

    @pytest.mark.parametrize("entry", list(ENTRIES))
    def test_code_that_loads_one_of_three_picks_gets_another_round(
        self, client, user_and_token, tmp_curio, monkeypatch, entry
    ):
        """The loader holds no Data widget and its goal writes no id, so the
        three picks are named nowhere on it (item 4). Its builder first writes
        code that loads the first pick alone: the gate refuses it, naming the
        two it leaves out, and the next round, which loads all three, builds
        the loader. Main built it from the first round's code."""
        user, token = user_and_token
        picked, offer = _offered(user)
        h = _Harness(client, user, token, monkeypatch, discover_replies=[offer],
                     dl_replies=[_reads_each(picked[:1]), _reads_each(picked)])
        ENTRIES[entry](h)
        assert h.dl_calls == [], "the loader's builder was asked before the pick"
        _picks(h, picked, monkeypatch)
        ENTRIES[entry](h)
        assert h.node_content(h.load) == _reads_each(picked), h.node_content(h.load)
        assert len(h.dl_calls) == 2, len(h.dl_calls)
        assert _left_out(h.dl_calls[1], picked) == picked[1:], _inputs(h.dl_calls[1]).get("validationError")

    def test_the_build_the_pick_starts_by_itself_loads_every_pick(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The way most picks go: a Solve leaves the loader waiting for its
        pick, and the pick starts the loader's builder by itself, as Solve
        this node (``dataset_selection._delegate_confirmed_fetch``). Its first
        round loads the first pick alone: the gate refuses it, naming the two
        it leaves out, and the next round, which loads all three, builds the
        loader. Main built it from the first round's code."""
        from utk_curio.backend.app.agents.infrastructure import agent_jobs

        user, token = user_and_token
        picked, offer = _offered(user)
        h = _Harness(client, user, token, monkeypatch, discover_replies=[offer],
                     dl_replies=[_reads_each(picked[:1]), _reads_each(picked)])
        h.solve()
        r = h.client.post(
            f"/api/agents/projects/{h.pid}/attachments/{h.finder_attachment_id()}/dataset-selection",
            json={"picks": [{"lane": "catalog", "key": dataset_id} for dataset_id in picked]},
            headers=_auth(h.token),
        )
        assert r.status_code == 200, r.get_data(as_text=True)
        delegated = r.get_json().get("delegated") or {}
        assert delegated.get("status") == "delegating", delegated
        # The build runs on a job of its own: its events, to its end.
        events = list(agent_jobs.subscribe(agent_jobs.latest_job(h.ukey, delegated["attachmentId"])))
        assert h.node_content(h.load) == _reads_each(picked), (events[-1:], h.node_content(h.load))
        assert len(h.dl_calls) == 2, len(h.dl_calls)
        assert _left_out(h.dl_calls[1], picked) == picked[1:], _inputs(h.dl_calls[1]).get("validationError")

    def test_solve_this_node_keeps_no_code_that_reads_its_data_widget_alone(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The loader's one Data widget held an id no listing holds, and its
        code reads that widget. The pick sets the widget to the first pick, so
        the code reads one dataset of three. Solve this node's first round
        runs that code as it is: the gate refuses it, naming the two picks it
        leaves out, and the builder's round, which loads all three, builds the
        loader. Main kept the code that reads the widget alone, asking no
        builder."""
        user, token = user_and_token
        picked, offer = _offered(user)
        h = _Harness(client, user, token, monkeypatch, discover_replies=[offer], dl_replies=[_reads_each(picked)])
        _the_loader_holds(h, content=CHIP, datasets={"data": TYPO})
        solve = ENTRIES["Solve this node"]
        solve(h)
        _picks(h, picked, monkeypatch)
        node = next(n for n in h.spec()["dataflow"]["nodes"] if n.get("id") == h.load)
        assert dataset_widget_ids(node) == picked[:1], node.get("metadata")
        done = solve(h)
        assert h.node_content(h.load) == _reads_each(picked), (done, h.node_content(h.load))
        assert len(h.dl_calls) == 1, len(h.dl_calls)
        assert _left_out(h.dl_calls[0], picked) == picked[1:], _inputs(h.dl_calls[0]).get("validationError")

    def test_one_data_widget_and_one_pick_are_built_as_before(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """Guard, green on main: the loader's one Data widget and its one
        pick. Solve this node's first round runs the code that reads the
        widget, which holds the pick, and keeps it, asking no builder."""
        user, token = user_and_token
        picked, offer = _offered(user, 1)
        h = _Harness(client, user, token, monkeypatch, discover_replies=[offer], dl_replies=[_reads_each(picked)])
        _the_loader_holds(h, content=CHIP, datasets={"data": TYPO})
        solve = ENTRIES["Solve this node"]
        solve(h)
        _picks(h, picked, monkeypatch)
        done = solve(h)
        assert (done.get("verdict"), h.node_content(h.load), h.dl_calls) == ("pass", CHIP, []), done

    def test_picks_the_listing_could_not_name_on_the_loader_are_loaded_all_the_same(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """Item 4: the loader's two Data widgets hold ids no listing holds,
        and the listing cannot be read at the pick, so nothing tells what sent
        the loader to its card: its widgets and its goal stay, and neither
        pick is named on it. Its code loads both all the same: code that
        loads the first gets another round. Main built it from that code."""
        from utk_curio.backend.app.agents.application import dataset_selection

        user, token = user_and_token
        picked, offer = _offered(user, 2)
        h = _Harness(client, user, token, monkeypatch, discover_replies=[offer],
                     dl_replies=[_reads_each(picked[:1]), _reads_each(picked)])
        _the_loader_holds(h, datasets={"data": TYPO, "more": OTHER})
        h.solve()
        with monkeypatch.context() as unread:
            unread.setattr(dataset_selection, "_listing_ids", lambda project_id: None)
            _picks(h, picked, monkeypatch)
        node = next(n for n in h.spec()["dataflow"]["nodes"] if n.get("id") == h.load)
        assert dataset_widget_ids(node) == [TYPO, OTHER], node.get("metadata")
        h.solve()
        assert h.node_content(h.load) == _reads_each(picked), h.node_content(h.load)
        assert len(h.dl_calls) == 2, len(h.dl_calls)
        assert _left_out(h.dl_calls[1], picked) == picked[1:], _inputs(h.dl_calls[1]).get("validationError")

    def test_a_solve_that_writes_without_running_refuses_code_that_leaves_a_pick_out(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """A Solve that writes a node's code without running it (``verify``
        off) holds the code to the picks as its rounds do: code that loads the
        first pick alone is not written, and the loader fails, naming the two
        it leaves out. Main wrote it."""
        user, token = user_and_token
        picked, offer = _offered(user)
        h = _Harness(client, user, token, monkeypatch, discover_replies=[offer], dl_replies=[_reads_each(picked[:1])])
        h.solve()
        _picks(h, picked, monkeypatch)
        r = client.post(f"/api/agents/projects/{h.pid}/attachments/{h.att}/solve", json={"verify": False},
                        headers=_auth(token))
        assert r.status_code == 200, r.get_data(as_text=True)
        result = r.get_json()["results"][h.load]
        assert result.get("status") == "failed", result
        assert [dataset_id for dataset_id in picked if dataset_id in str(result.get("error"))] == picked[1:], result
        assert h.node_content(h.load) == "", h.node_content(h.load)


class TestTheGateHoldsTheCodeToEveryPick:
    """The gate's rule, given the picks as a Solve's write without a run
    gives them (``grounding._grounding_context``'s ``requested_ids``)."""

    PARKS, SCHOOLS, LIBRARIES = "data.x.parks", "data.x.schools", "data.x.libraries"

    def _ctx(self):
        from utk_curio.backend.app.agents.application import source_grounding as sg
        from utk_curio.backend.app.agents.application.turns import grounding

        ids = (self.PARKS, self.SCHOOLS, self.LIBRARIES)
        refs = {i: sg.CatalogRef(i, i, "csv", f"/curio/users/4242/datasets/{i}@1/data/{i}.csv") for i in ids}
        base = {"catalog_paths": {ref.path: ref for ref in refs.values()}, "catalog_ids": refs, "verified": {},
                "secrets": {}, "texts": [], "models": {}}
        return grounding._grounding_context(
            "4242", "p-1", {}, node_type="curio.builtin/data-loading", base=base, is_data_loading=True,
            requested_ids=set(ids),
        )

    def test_code_that_reads_one_of_three_picks_is_refused_as_the_codes_own_naming_the_two_it_leaves_out(
        self, tmp_curio
    ):
        """No source is missing, so the refusal is the code's own
        (``failure_kind``): a loader whose rounds end on it is not sent to its
        Dataset Finder again."""
        from utk_curio.backend.app.agents.application import source_grounding as sg

        verdict = sg.check_grounding(f'parks = curio_load_data("{self.PARKS}")\nreturn parks', "python", self._ctx())
        assert not verdict.ok, verdict
        named = [i for i in (self.PARKS, self.SCHOOLS, self.LIBRARIES) if any(i in v for v in verdict.violations)]
        assert named == [self.SCHOOLS, self.LIBRARIES], verdict.violations
        assert sg.failure_kind(verdict) == sg.CODE_KIND, verdict.violations

    def test_code_that_reads_every_pick_passes_by_id_or_by_its_files_path(self, tmp_curio):
        """Guard, green on main."""
        from utk_curio.backend.app.agents.application import source_grounding as sg

        ctx = self._ctx()
        path = ctx.catalog_ids[self.LIBRARIES].path
        code = (f'parks = curio_load_data("{self.PARKS}")\nschools = pd.read_csv(curio_data_path("{self.SCHOOLS}"))\n'
                f'libraries = pd.read_csv("{path}")\nreturn [parks, schools, libraries]')
        verdict = sg.check_grounding(code, "python", ctx)
        assert verdict.ok, verdict.violations
