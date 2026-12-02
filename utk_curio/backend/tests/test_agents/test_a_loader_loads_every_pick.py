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


def _the_loaders_calls(h) -> list[str]:
    """The calls of the loader's own builder, in order. The harness counts as
    the loader's (``dl_calls``) every call whose inputs name the loader, the
    call of the node below it among them, which names it upstream."""
    return [frame for frame in h.dl_calls if (_inputs(frame).get("nodeContext") or {}).get("nodeId") == h.load]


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
        assert _the_loaders_calls(h) == [], "the loader's builder was asked before the pick"
        _picks(h, picked, monkeypatch)
        ENTRIES[entry](h)
        calls = _the_loaders_calls(h)
        assert h.node_content(h.load) == _reads_each(picked), h.node_content(h.load)
        assert len(calls) == 2, len(calls)
        assert _left_out(calls[1], picked) == picked[1:], _inputs(calls[1]).get("validationError")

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
        calls = _the_loaders_calls(h)
        assert h.node_content(h.load) == _reads_each(picked), (events[-1:], h.node_content(h.load))
        assert len(calls) == 2, len(calls)
        assert _left_out(calls[1], picked) == picked[1:], _inputs(calls[1]).get("validationError")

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
        calls = _the_loaders_calls(h)
        assert h.node_content(h.load) == _reads_each(picked), (done, h.node_content(h.load))
        assert len(calls) == 1, len(calls)
        assert _left_out(calls[0], picked) == picked[1:], _inputs(calls[0]).get("validationError")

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
        assert (done.get("verdict"), h.node_content(h.load), _the_loaders_calls(h)) == ("pass", CHIP, []), done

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
        calls = _the_loaders_calls(h)
        assert h.node_content(h.load) == _reads_each(picked), h.node_content(h.load)
        assert len(calls) == 2, len(calls)
        assert _left_out(calls[1], picked) == picked[1:], _inputs(calls[1]).get("validationError")

    def test_a_pick_the_data_catalog_no_longer_lists_is_not_asked_of_the_code(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """From this PR's review: the user picks two datasets, then deletes
        the second from the Data Catalog, which lists it no more. No code can
        load it: code that reads it reads a dataset the Data Catalog does not
        hold. The code is held to the picks the Data Catalog lists, so code
        that loads the first alone builds the loader, as on main. The review's
        head refused that code for leaving the deleted pick out, so no round
        could pass."""
        from utk_curio.backend.app.agents.application.turns import grounding

        user, token = user_and_token
        picked, offer = _offered(user, 2)
        h = _Harness(client, user, token, monkeypatch, discover_replies=[offer],
                     dl_replies=[_reads_each(picked), _reads_each(picked[:1])])
        solve = ENTRIES["Solve this node"]
        solve(h)
        _picks(h, picked, monkeypatch)
        listed = grounding._catalog_listing_items

        def _the_second_deleted(project_id, user=None):
            items = listed(project_id, user=user)
            return None if items is None else [item for item in items if item.get("id") != picked[1]]

        monkeypatch.setattr(grounding, "_catalog_listing_items", _the_second_deleted)
        done = solve(h)
        assert (done.get("verdict"), h.node_content(h.load)) == ("pass", _reads_each(picked[:1])), done
        assert len(_the_loaders_calls(h)) == 2, len(_the_loaders_calls(h))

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

    def test_a_solve_that_writes_without_running_hands_its_builder_every_pick(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """From this PR's review: a Solve that writes a node's code without
        running it holds the code to the picks, and gets no other round, so
        its builder is handed them (``sourceGrounding``'s ``confirmedSource``),
        as the verified rounds hand theirs: the loader's goal and widgets name
        none of the three. Main handed that builder no pick."""
        user, token = user_and_token
        picked, offer = _offered(user)
        h = _Harness(client, user, token, monkeypatch, discover_replies=[offer], dl_replies=[_reads_each(picked)])
        h.solve()
        _picks(h, picked, monkeypatch)
        r = client.post(f"/api/agents/projects/{h.pid}/attachments/{h.att}/solve", json={"verify": False},
                        headers=_auth(token))
        assert r.status_code == 200, r.get_data(as_text=True)
        calls = _the_loaders_calls(h)
        assert len(calls) == 1, len(calls)
        confirmed = (_inputs(calls[0]).get("sourceGrounding") or {}).get("confirmedSource") or {}
        assert [pick.get("datasetId") for pick in confirmed.get("picks") or []] == picked, confirmed
        result = r.get_json()["results"][h.load]
        assert (result.get("status"), h.node_content(h.load)) == ("solved", _reads_each(picked)), result


class TestTheGateHoldsTheCodeToEveryPick:
    """The gate's rule, given the picks as a Solve's write without a run
    gives them (``grounding._grounding_context``'s ``requested_ids``)."""

    PARKS, SCHOOLS, LIBRARIES = "data.x.parks", "data.x.schools", "data.x.libraries"

    def _listing(self, of):
        """The Data Catalog listing of the datasets *of*, by path and by id,
        as a context holds it."""
        from utk_curio.backend.app.agents.application import source_grounding as sg

        refs = {i: sg.CatalogRef(i, i, "csv", f"/curio/users/4242/datasets/{i}@1/data/{i}.csv") for i in of}
        return {ref.path: ref for ref in refs.values()}, refs

    def _ctx(self, listed=None, read_again=None, reads=None):
        """The gate's context for a loader whose picks are all three, the Data
        Catalog listing *listed* of them (all three by default), and its read
        again (``read_catalog``) listing *read_again* of them, when given, or
        failing, when it is ``"fails"``; *reads*, when given, counts each read
        again."""
        from utk_curio.backend.app.agents.application.turns import grounding

        ids = (self.PARKS, self.SCHOOLS, self.LIBRARIES)
        paths, by_id = self._listing(ids if listed is None else listed)
        base = {"catalog_paths": paths, "catalog_ids": by_id, "verified": {},
                "secrets": {}, "texts": [], "models": {}}
        if read_again is not None:

            def _again():
                if reads is not None:
                    reads.append(read_again)
                return None if read_again == "fails" else self._listing(read_again)

            base["read_catalog"] = _again
        return grounding._grounding_context(
            "4242", "p-1", {}, node_type="curio.builtin/data-loading", base=base, is_data_loading=True,
            requested_ids=set(ids),
        )

    def test_picks_the_data_catalog_no_longer_lists_are_not_asked_of_the_code(self, tmp_curio):
        """From this PR's review: the user deleted two of the three picks from
        the Data Catalog since, and the listing read again lists them no more.
        Code that loads the one left passes. The review's head refused it,
        naming the two no code can load."""
        from utk_curio.backend.app.agents.application import source_grounding as sg

        ctx = self._ctx(listed=(self.PARKS,), read_again=(self.PARKS,))
        verdict = sg.check_grounding(f'parks = curio_load_data("{self.PARKS}")\nreturn parks', "python", ctx)
        assert verdict.ok, verdict.violations

    def test_a_pick_the_listing_read_again_lists_is_asked_of_the_code(self, tmp_curio):
        """Guard, green on the review's head: a pick the listing the rounds
        hold does not list yet, as a download that landed since, is listed
        once the listing is read again, and code that leaves it out is
        refused, naming it."""
        from utk_curio.backend.app.agents.application import source_grounding as sg

        ctx = self._ctx(listed=(self.PARKS, self.LIBRARIES), read_again=(self.PARKS, self.SCHOOLS, self.LIBRARIES))
        code = (f'parks = curio_load_data("{self.PARKS}")\nlibraries = curio_load_data("{self.LIBRARIES}")\n'
                "return [parks, libraries]")
        verdict = sg.check_grounding(code, "python", ctx)
        assert not verdict.ok and any(self.SCHOOLS in violation for violation in verdict.violations), verdict
        assert sg.failure_kind(verdict) == sg.CODE_KIND, verdict.violations

    def test_picks_deleted_after_the_listing_was_read_are_not_asked_of_the_code(self, tmp_curio):
        """From this PR's second review: the listing the rounds hold lists the
        three picks, and the user deletes two of them while the rounds run.
        Before the code is refused for leaving them out, the listing is read
        again, once, and it lists them no more: code that loads the one left
        passes, as on main. The second review's head refused it, naming the
        two deleted, while code that loads them fails at its run, so no
        round could pass."""
        from utk_curio.backend.app.agents.application import source_grounding as sg

        reads: list = []
        ctx = self._ctx(read_again=(self.PARKS,), reads=reads)
        verdict = sg.check_grounding(f'parks = curio_load_data("{self.PARKS}")\nreturn parks', "python", ctx)
        assert verdict.ok, verdict.violations
        assert len(reads) == 1, reads

    def test_a_pick_deleted_while_another_landed_is_not_asked_of_the_code(self, tmp_curio):
        """From this PR's second review: the listing the rounds hold lists two
        of the picks; the third lands and the second is deleted while the
        rounds run. The gate reads the listing again for the third, which the
        code loads, and the listing read again lists the second no more: code
        that loads the first and the third passes. The second review's head
        held the code to the second all the same, kept from the listing the
        rounds hold."""
        from utk_curio.backend.app.agents.application import source_grounding as sg

        ctx = self._ctx(listed=(self.PARKS, self.SCHOOLS), read_again=(self.PARKS, self.LIBRARIES))
        code = (f'parks = curio_load_data("{self.PARKS}")\nlibraries = curio_load_data("{self.LIBRARIES}")\n'
                "return [parks, libraries]")
        verdict = sg.check_grounding(code, "python", ctx)
        assert verdict.ok, verdict.violations

    def test_the_listing_the_rounds_hold_judges_when_it_cannot_be_read_again(self, tmp_curio):
        """Guard, green on the second review's head: the listing cannot be
        read again before the refusal, so the listing the rounds hold judges
        the code, which leaves two of its picks out."""
        from utk_curio.backend.app.agents.application import source_grounding as sg

        ctx = self._ctx(read_again="fails")
        verdict = sg.check_grounding(f'parks = curio_load_data("{self.PARKS}")\nreturn parks', "python", ctx)
        named = [i for i in (self.PARKS, self.SCHOOLS, self.LIBRARIES) if any(i in v for v in verdict.violations)]
        assert named == [self.SCHOOLS, self.LIBRARIES], verdict.violations
        assert sg.failure_kind(verdict) == sg.CODE_KIND, verdict.violations

    def test_code_that_loads_every_pick_reads_the_listing_no_more(self, tmp_curio):
        """Guard, green on the second review's head: the listing is read again
        before a refusal only, so code that loads every pick reads it no
        more."""
        from utk_curio.backend.app.agents.application import source_grounding as sg

        reads: list = []
        ctx = self._ctx(read_again=(self.PARKS, self.SCHOOLS, self.LIBRARIES), reads=reads)
        code = (f'parks = curio_load_data("{self.PARKS}")\nschools = curio_load_data("{self.SCHOOLS}")\n'
                f'libraries = curio_load_data("{self.LIBRARIES}")\nreturn [parks, schools, libraries]')
        verdict = sg.check_grounding(code, "python", ctx)
        assert (verdict.ok, reads) == (True, []), (verdict.violations, reads)

    def test_a_build_reads_the_listing_again_before_it_refuses_the_code(self, tmp_curio, monkeypatch):
        """Build & validate and a plan row's Solve read the Data Catalog as a
        node's rounds start, with no Solve's base (``grounding._grounding_catalog``
        with none). The user deletes two of the three picks while the rounds
        run: before the code is refused for leaving them out, the listing is
        read again as the build's account, and code that loads the one left
        passes. The second review's head had no reader there, so it refused
        the code, naming the two deleted."""
        from utk_curio.backend.app.agents.application import source_grounding as sg
        from utk_curio.backend.app.agents.application.turns import grounding

        ids = (self.PARKS, self.SCHOOLS, self.LIBRARIES)
        listing = {"now": list(ids)}
        monkeypatch.setattr(grounding, "_catalog_listing_items", lambda project_id, user=None: list(listing["now"]))
        monkeypatch.setattr(grounding, "_catalog_grounding_refs", lambda project_id, items: self._listing(items))
        by_path, by_id, read, again = grounding._grounding_catalog("p-1", None)
        ctx = sg.GroundingContext(
            catalog_paths=by_path, catalog_ids=by_id, read_catalog=again, is_data_loading=True,
            requested_dataset_ids=set(ids), picked_dataset_ids=frozenset(ids), code_engine="python",
        )
        listing["now"] = [self.PARKS]
        verdict = sg.check_grounding(f'parks = curio_load_data("{self.PARKS}")\nreturn parks', "python", ctx)
        assert (read, verdict.ok) == (True, True), verdict.violations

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
