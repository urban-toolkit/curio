"""In-process driver for the reconstruction harness (memo dev/121).

A transport, not a runtime: it drives the SAME endpoints a browser drives --
create a project, install and attach the Dataflow Builder, send one turn, apply
the installs that came back, Solve, read the persisted spec -- through the Flask test client,
with the provider and the sandbox replaced the way every agent test replaces
them (``services.run_chat_turn`` and ``runner._http_exec``, with the runner's
read of a circle a dataset widget is picked by, ``runner._picked_values``, and a run's
read of an input's first row, ``run_tiles.read_first_row``). The weights a
model package's ``fetch`` names, which a node's first run downloads and no test
may, are a stand-in planted where Curio reads them, as example 31's e2e plants
its tiny SAM 3 (``/api/testing/fetched-weights``); the faked sandbox reads none.

It lives under ``tests/`` on purpose. The evaluation library itself
(``app/agents/evaluation``) takes values and returns values; anything that
knows about clients, tokens or monkeypatching belongs out here, so the
``app/agents`` boundary holds and the comparator stays testable without a
stack.

The user policy is fixed and written down, because a harness whose "user" makes
different choices from run to run measures nothing:

1. Send the fixture's prompt once. Never rephrase.
2. A plan lands whole, as the agent's change: there is nothing to apply.
3. Apply a dataset, package or project install proposal ONLY when the fixture
   required that resource; anything else is left pending and recorded.
4. Add no correction rounds of our own; the runtime's bound is the bound.
5. Add the selection tags the example's nodes hold to the nodes built for them,
   as only a user can, before Solve writes the code that reads them.
6. Solve every pending node once, with verification on.
7. Read the persisted spec, canonicalize, compare, score.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Mapping

from utk_curio.backend.tests._support.plan_answers import PLAN_LANDED, after_the_plan

REPO_ROOT = Path(__file__).resolve().parents[4]

DFB_COORD = "agent.curio.dataflow-builder@1"
RESEARCHER_COORD = "agent.curio.researcher@1"
DATASET_FINDER_COORD = "agent.curio.dataset-finder@1"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def first_choice_reads(spec, node) -> dict:
    """What the faked sandbox answers a run's read of each wired circle a
    dataset widget of *node* is picked by, or a menu lists
    (``runner._picked_values``): the value that picks the widget's first
    choice, or a list that holds the menu's pick, itself for ``input_<k>``, or
    in a dict under the key ``input_<k>.<key>`` names. A run writes the
    node's code with the dataset that value picks, and looks the pick up in
    that list (``workflow_spec.picked_inputs``)."""
    from utk_curio.backend.app.execution.code_references import (
        choices_from,
        effective_value,
        is_menu,
        is_picked,
        normalize_widgets,
        picked_by,
        picked_choices,
    )

    wired = set(spec.input_slots(node.id))
    reads: dict = {}
    for widget in normalize_widgets(list(node.widgets or [])):
        if is_menu(widget):
            address, held = choices_from(widget), {"dataType": "list", "value": [effective_value(widget)]}
        else:
            address = picked_by(widget) if widget.get("type") == "dataset" and is_picked(widget) else None
            choices = list(picked_choices(widget))
            held = {"dataType": "str", "value": choices[0]} if choices else None
        if address is None or held is None or address[0] not in wired:
            continue
        slot, key = address
        if key is None:
            reads[slot] = held
        else:
            reads.setdefault(slot, {"dataType": "dict", "value": {}})["value"][key] = held["value"]
    return reads


@dataclass
class TurnResult:
    """One agent turn: what it said, what it changed, and what it proposed."""

    reply: str = ""
    parts: list = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    status_code: int = 200

    @property
    def proposals(self) -> list:
        return [p for p in self.parts if p.get("type") == "proposal"]

    @property
    def changes(self) -> list:
        """The changes that landed with the turn, each its card."""
        return [p for p in self.parts if p.get("type") == "change"]

    def proposal_of(self, tool: str) -> dict | None:
        for part in self.proposals:
            if part.get("tool") == tool:
                return part
        return None

    @property
    def plan_change(self) -> dict | None:
        """The plan that landed with the turn, or None."""
        return next((p for p in self.changes if p.get("tool") == "dataflow.plan.write"), None)

    @property
    def refused(self) -> bool:
        return not self.proposals and not self.changes


@dataclass
class SolveResult:
    status_code: int = 200
    payload: dict = field(default_factory=dict)

    @property
    def results(self) -> dict:
        return self.payload.get("results") or {}


class InProcessDriver:
    """Drives one reconstruction attempt against the in-process backend."""

    def __init__(self, client, user, token, monkeypatch):
        self.client = client
        self.user = user
        self.token = token
        self.monkeypatch = monkeypatch
        self.project_id: str | None = None
        self.attachment_id: str | None = None
        self.calls: list = []
        self.exec_payloads: list = []
        self.applied: list = []
        self.left_pending: list = []
        self._no_pip_report = None

    # ── identity ───────────────────────────────────────────────────────────
    @property
    def user_key(self) -> str:
        from utk_curio.backend.app.projects.services import _user_dir_key

        return _user_dir_key(self.user)

    # ── setup ──────────────────────────────────────────────────────────────
    def use_scripted_provider(self) -> None:
        """Make a configuration on the in-process test provider the account's
        default, the way a live run makes a real endpoint's the default."""
        listing = self.client.get("/api/agents/llm", headers=auth(self.token)).get_json()
        config = next((c for c in listing["configs"] if c["label"] == "Scripted"), None)
        if config is None:
            created = self.client.post(
                "/api/agents/llm/configs",
                json={"label": "Scripted", "apiType": "testing", "model": "scripted"},
                headers=auth(self.token),
            )
            assert created.status_code == 201, created.get_json()
            config = created.get_json()["config"]
        chosen = self.client.put(
            "/api/agents/llm/default", json={"configId": config["id"]},
            headers=auth(self.token),
        )
        assert chosen.status_code == 200, chosen.get_json()

    def stub_pip(self, *, import_errors: Mapping | None = None) -> None:
        """Keep pip out of the deterministic suite.

        A real package install may fetch wheels for the libraries its manifest
        declares (``rasterio``, ``torch``), which is minutes of network in a
        test that is measuring a graph. The install SERVICE still runs -- the
        catalog copy, the store, the lockfile, the ``importErrors`` field -- so
        the dependency route is exercised; only the subprocess is stubbed, and
        the browser and live tiers install for real.
        """
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        report = pip_runner.InstallReport(installed=[], skipped=[])
        self._no_pip_report = report
        self.monkeypatch.setattr(
            pip_runner, "install_python_deps", lambda deps, **kw: report
        )
        failures = dict(import_errors or {})
        self.monkeypatch.setattr(
            pip_runner, "import_failures", lambda deps, **kw: dict(failures)
        )

    def create_project(self, name: str = "reconstruction", fixture_id: str | None = None) -> str:
        spec = {"dataflow": {"nodes": [], "edges": [], "packages": []}}
        if fixture_id:
            # Marked the way an evaluation marks the project it builds
            # (``evaluation/live.py``), so no run in it is shown the example
            # it is scored against.
            from utk_curio.backend.app.agents.evaluation import authorization as auth_mod

            spec = auth_mod.mark_spec(spec, auth_mod.new_marker(name, fixture_id))
        body = {"name": name, "spec": spec, "outputs": []}
        response = self.client.post("/api/projects", json=body, headers=auth(self.token))
        assert response.status_code in (200, 201), response.get_json()
        self.project_id = response.get_json()["id"]
        return self.project_id

    def install_and_attach_second(self, coord: str) -> str:
        """A second attachment on the same project.

        The install lanes live with the agents that own them -- ``dataset.install``
        with the Dataset Finder, ``package.install`` with the Researcher (dev/93's
        middle rung) -- so a resolution test drives the same two-agent flow a
        person does, rather than pretending the Dataflow Builder holds tools it
        was never granted.
        """
        response = self.client.post(
            f"/api/agents/projects/{self.project_id}/install",
            json={"coord": coord},
            headers=auth(self.token),
        )
        assert response.status_code in (200, 201), response.get_json()
        attached = self.client.post(
            f"/api/agents/projects/{self.project_id}/attachments",
            json={"coord": coord, "target": {"kind": "canvas"}},
            headers=auth(self.token),
        )
        assert attached.status_code in (200, 201), attached.get_json()
        return attached.get_json()["attachmentId"]

    def with_attachment(self, attachment_id: str):
        """Run the next calls against another attachment (a context manager
        would hide which attachment a line talks to; this reads plainly)."""
        previous = self.attachment_id
        self.attachment_id = attachment_id
        return previous

    def install_and_attach(self, coord: str = DFB_COORD) -> str:
        response = self.client.post(
            f"/api/agents/projects/{self.project_id}/install",
            json={"coord": coord},
            headers=auth(self.token),
        )
        assert response.status_code in (200, 201), response.get_json()
        attached = self.client.post(
            f"/api/agents/projects/{self.project_id}/attachments",
            json={"coord": coord, "target": {"kind": "canvas"}},
            headers=auth(self.token),
        )
        assert attached.status_code in (200, 201), attached.get_json()
        self.attachment_id = attached.get_json()["attachmentId"]
        return self.attachment_id

    # ── provisioning (production services only) ────────────────────────────
    def install_datasets(self, dataset_ids: Iterable) -> list:
        from utk_curio.backend.app.datasets.application.catalog_service import (
            DatasetCatalogService,
        )

        installed = []
        for dataset_id in dataset_ids:
            DatasetCatalogService(self.user).install_dataset(self.project_id, dataset_id)
            installed.append(dataset_id)
        return installed

    def install_packages_to_project(self, dir_names: Iterable) -> list:
        from utk_curio.backend.app.packages.application import project_packages
        from utk_curio.backend.app.packages.application import templates as packages_templates

        out = []
        for dir_name in dir_names:
            out.append(project_packages.install_to_project(
                self.user_key, self.project_id, dir_name
            ))
        return out

    def install_packages_to_account_only(self, dir_names: Iterable) -> list:
        """The account install without the project enlist -- the state the
        roster describes as *installed but NOT enlisted*, which is what makes
        the reuse ladder's middle rung reachable (dev/93)."""
        responses = []
        for dir_name in dir_names:
            response = self.client.post(
                "/api/packages/catalog/install",
                json={"dirName": dir_name},
                headers=auth(self.token),
            )
            assert response.status_code in (200, 201), response.get_json()
            responses.append(response.get_json())
        return responses

    def plant_fetched_weights(self, dir_names: Iterable) -> list:
        """A stand-in for the weights each model package of *dir_names* names
        in its ``fetch``, planted in the catalog's copy through the route
        example 31's e2e plants its tiny SAM 3 with
        (``/api/testing/fetched-weights``); the packages planted.

        Those weights download the first time a node runs the model, before
        the sandbox runs it (``packages/infrastructure/fetched_weights.py``),
        and no test may open a socket (``tests/netguard.py``). Curio reads
        their stamps, never their bytes, and the sandbox is faked, so the
        stand-in's bytes are a few of its own. Before the plant the weights
        must download on first use, so no earlier test left any.
        """
        from utk_curio.backend.app.packages.application import model_packages
        from utk_curio.backend.app.packages.repositories.catalog_dir import catalog_root
        from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

        # The route plants none under --model-weights-dir, which stacks share.
        self.monkeypatch.delenv("CURIO_MODEL_WEIGHTS_DIR", raising=False)
        planted = []
        for dir_name in dict.fromkeys(dir_names):
            folder = catalog_root() / dir_name
            manifest = load_package_manifest(folder)
            if manifest.kind != "model" or manifest.model is None or manifest.model.fetch is None:
                continue
            assert model_packages.weights_on_first_use(manifest, folder), (
                f"the weights of {dir_name} are here before their stand-in is planted"
            )
            files = {
                item.path: base64.b64encode(f"stand-in for {item.path}\n".encode()).decode("ascii")
                for item in manifest.model.fetch.files
            }
            response = self.client.post(
                "/api/testing/fetched-weights",
                json={"action": "plant", "dirName": dir_name, "files": files},
            )
            assert response.status_code == 200, response.get_json()
            planted.append(dir_name)
        return planted

    def remove_fetched_weights(self, dir_names: Iterable) -> None:
        """Take out what :meth:`plant_fetched_weights` planted. After it the
        weights download on first use again, so no later test sees them."""
        from utk_curio.backend.app.packages.application import model_packages
        from utk_curio.backend.app.packages.repositories.catalog_dir import catalog_root
        from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

        for dir_name in dir_names:
            response = self.client.post(
                "/api/testing/fetched-weights", json={"action": "remove", "dirName": dir_name},
            )
            assert response.status_code == 200, response.get_json()
            folder = catalog_root() / dir_name
            assert model_packages.weights_on_first_use(load_package_manifest(folder), folder), (
                f"the stand-in for the weights of {dir_name} is still in place"
            )

    def catalog_dataset_ids(self) -> set:
        from utk_curio.backend.app.datasets.application.catalog_service import (
            DatasetCatalogService,
        )

        listing = DatasetCatalogService(self.user).list_catalog(dataflow_id=self.project_id)
        return {
            str(item.get("id"))
            for item in (listing.get("items") or [])
            if isinstance(item, dict) and item.get("id")
        }

    def installed_dataset_ids(self) -> set:
        from utk_curio.backend.app.datasets.application.catalog_service import (
            DatasetCatalogService,
        )

        listing = DatasetCatalogService(self.user).list_catalog(dataflow_id=self.project_id)
        return {
            str(item.get("id"))
            for item in (listing.get("items") or [])
            if isinstance(item, dict) and item.get("installed")
        }

    def roster(self) -> list:
        from utk_curio.backend.app.packages.application import project_packages
        from utk_curio.backend.app.packages.application import templates as packages_templates

        return packages_templates.available_templates(self.user_key, self.project_id)

    def roster_ids(self) -> set:
        return {str(row["id"]) for row in self.roster()}

    def catalog_package_dir_names(self) -> set:
        return {
            path.name
            for path in (REPO_ROOT / "packages").iterdir()
            if (path / "manifest.json").exists()
        }

    # ── the model and the sandbox ──────────────────────────────────────────
    def script(self, responder: Callable) -> None:
        """Install a scripted provider that answers per call.

        A responder rather than a list: Solve asks for one node's content per
        call, in wave order, so a positional script cannot know which node it
        is answering. The responder reads the request it was given -- exactly
        what a model does.
        """
        from utk_curio.backend.app.agents.application.turns import titles as services_mod

        calls = self.calls

        def _fake_run(config, messages, **kwargs):
            if messages and messages[0].get("content") == services_mod.title_prompt():
                return "Reconstruction"
            calls.append(messages)
            return responder(messages, len(calls) - 1)

        self.monkeypatch.setattr(
            'utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn', _fake_run
        )

    def fake_sandbox(self, kind_for: Callable | None = None) -> None:
        """Every execution succeeds, reporting the kind the caller chooses,
        and a circle a dataset widget is picked by holds the value that picks
        the widget's first choice (:func:`first_choice_reads`), which a run
        reads of the sandbox before it writes the node's code. A run that
        brings a photo's map tiles reads the photo's one row first, which
        names its dataset: here the one that the code of the node loads.

        The deterministic suite is not testing the sandbox -- ``test_execution``
        and the browser matrix do that. It is testing that verified content
        reaches the persisted spec.
        """
        from utk_curio.backend.app.datasets.domain.code_refs import dataset_ids_in_code
        from utk_curio.sandbox.util.collections import TILES_EXT

        payloads = self.exec_payloads

        def _exec(endpoint, payload):
            payloads.append(payload)
            kind = kind_for(payload) if kind_for else "dataframe"
            return {
                "stdout": [],
                "stderr": "",
                "output": {"path": f"art-{len(payloads)}", "dataType": kind},
            }

        def _picked(spec, node, outputs, session_id, *, account, owners=()):
            return first_choice_reads(spec, node)

        def _first_row(name, **_asked):
            loaded = dataset_ids_in_code(payloads[int(name.removeprefix("art-")) - 1].get("code"))
            return {"ext": TILES_EXT, "dataset_id": loaded[0]} if loaded else None

        self.monkeypatch.setattr(
            "utk_curio.backend.app.execution.runner._http_exec", _exec
        )
        self.monkeypatch.setattr(
            "utk_curio.backend.app.execution.runner._picked_values", _picked
        )
        self.monkeypatch.setattr(
            "utk_curio.backend.app.execution.run_tiles.read_first_row", _first_row
        )

    # ── the turn, the review, the run ──────────────────────────────────────
    def run_turn(self, message: str, context: str | None = None) -> TurnResult:
        body = {"message": message}
        if context:
            body["context"] = context
        response = self.client.post(
            f"/api/agents/projects/{self.project_id}/attachments/{self.attachment_id}/run",
            json=body,
            headers=auth(self.token),
        )
        payload = response.get_json() or {}
        return TurnResult(
            reply=payload.get("reply") or "",
            parts=list(payload.get("content") or []),
            usage=payload.get("usage") or {},
            status_code=response.status_code,
        )

    def apply(self, proposal: Mapping) -> dict:
        proposal_id = proposal.get("proposalId")
        response = self.client.post(
            f"/api/agents/projects/{self.project_id}/attachments/"
            f"{self.attachment_id}/proposals/{proposal_id}/apply",
            json={},
            headers=auth(self.token),
        )
        payload = response.get_json() or {}
        payload["_statusCode"] = response.status_code
        if response.status_code == 200:
            self.applied.append(proposal.get("tool"))
        return payload

    def apply_under_policy(self, turn: TurnResult, *, required: Mapping) -> list:
        """Apply what the shared policy allows, through the test client.

        The DECISION is ``evaluation/policy.py``'s (memo dev/123) — the same
        one the remote CLI uses, so this tier cannot drift away from what a
        live run does. This method is the
        transport, and it keeps ``left_pending``'s ``(tool, target)`` shape so
        every existing assertion still reads.
        """
        from utk_curio.backend.app.agents.evaluation import policy as policy_mod

        policy = policy_mod.UserPolicy(
            required_datasets=frozenset(str(d) for d in required.get("datasets") or ()),
            required_packages=frozenset(str(p) for p in required.get("packages") or ()),
        )
        applied = []
        # A plan landed with the turn; only installs wait for review.
        for proposal in turn.proposals:
            decision = policy.decide(proposal)
            if decision.pending:
                self.left_pending.append((decision.tool, decision.target))
                continue
            applied.append((decision.tool, self.apply(proposal)))
        return applied

    def add_selection_tags(self, nodes: Iterable, titles: Mapping) -> None:
        """Give the built nodes the selection tags the example's *nodes* hold,
        as the user adds one in a node's Widgets tab: no agent can
        (``skills/selection-chips/SKILL.md``), and code that reads a tag its
        node does not have is refused. *titles* is the title each example
        node, by its id, was planned under; a tag names its view's built node."""
        from utk_curio.backend.app.collaboration import dataflow_docs

        tags = {
            titles[node["id"]]: held for node in nodes
            if (held := (node.get("metadata") or {}).get("selections"))
        }
        if not tags:
            return
        user = dataflow_docs.person(self.user_key, "edit")
        with dataflow_docs.writing(self.user_key, self.project_id, user) as spec:
            built = {node["title"]: node for node in spec["dataflow"]["nodes"]}
            for title, held in tags.items():
                built[title].setdefault("metadata", {})["selections"] = [
                    {**tag, "node": built[titles[tag["node"]]]["id"]} for tag in held
                ]

    def solve(self, node_ids: Iterable | None = None, *, verify: bool = True) -> SolveResult:
        body: dict = {"verify": verify}
        if node_ids is not None:
            body["nodeIds"] = list(node_ids)
        response = self.client.post(
            f"/api/agents/projects/{self.project_id}/attachments/{self.attachment_id}/solve",
            json=body,
            headers=auth(self.token),
        )
        return SolveResult(status_code=response.status_code, payload=response.get_json() or {})

    # ── what landed ────────────────────────────────────────────────────────
    def read_spec(self) -> dict:
        from utk_curio.backend.app.projects import storage as projects_storage

        return projects_storage.read_spec(self.user_key, self.project_id) or {}

    def session_turns(self) -> list:
        response = self.client.get(
            f"/api/agents/projects/{self.project_id}/attachments/"
            f"{self.attachment_id}/session",
            headers=auth(self.token),
        )
        return list((response.get_json() or {}).get("turns") or [])

    def system_prompt(self, call: int = 0) -> str:
        return self.calls[call][0]["content"] if len(self.calls) > call else ""

    # ── reading a request the way a model would ────────────────────────────
    @staticmethod
    def delegate_inputs(messages: Iterable) -> dict:
        """The inputs a delegated content request carries.

        A per-node content request arrives as ``[delegated task from ...]``
        followed by a JSON object holding ``nodeType``, ``intent``,
        ``nodeContext`` and (for a planned node) ``planSiblings``. A responder
        must key on THIS node's ``intent`` -- the sibling list names every
        other node in the plan, so matching anywhere in the message answers the
        wrong question. That mistake cost the first cut of this driver a
        grounding refusal it could not explain.
        """
        conversation = list(messages)
        if not conversation:
            return {}
        text = str(conversation[-1].get("content") or "")
        start = text.find("{")
        if start < 0:
            return {}
        try:
            parsed, _ = json.JSONDecoder().raw_decode(text[start:])
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}


def oracle_responder(plan_reply: str, contents: Mapping) -> Callable:
    """A scripted provider that plays the oracle.

    Call 0 is the planning turn and gets the plan tail, and the turn's call
    that brings the plan's result back gets the answer (:data:`PLAN_LANDED`).
    Every other call is a per-node content request, answered with the code
    for the node its OWN intent names -- so the reply depends on what was
    asked, exactly as a model's would.
    """
    refs = sorted(contents, key=len, reverse=True)

    def responder(messages, index):
        if index == 0:
            return plan_reply
        if after_the_plan(messages):
            return PLAN_LANDED
        inputs = InProcessDriver.delegate_inputs(messages)
        intent = str(inputs.get("intent") or "")
        for ref in refs:
            if ref in intent:
                return contents[ref]
        # No node matched: return something obviously inert rather than a
        # plausible guess, so a mis-scripted run fails loudly.
        return "# the harness had no content for this node\nreturn None"

    return responder


# ── one whole attempt, the way every tier runs it ──────────────────────────

@dataclass
class Attempt:
    """What one reconstruction attempt produced."""

    fixture_id: str
    turn: TurnResult | None = None
    solve: SolveResult | None = None
    spec: dict = field(default_factory=dict)
    scored = None                       # AttemptScore, once scored
    unrepresentable: str | None = None  # the declared need, when the oracle refused
    applied: list = field(default_factory=list)
    driver: object = None

    @property
    def score(self):
        return self.scored.score if self.scored else None


def _uninstalled_catalog_reads(expected: Mapping, *, example: Mapping, origins: Iterable,
                                installed: Iterable) -> dict:
    """``{ref: [dataset id, ...]}`` for the Data Catalog ids each example
    node's code reads that the attempt does not install (*installed*), found
    with the production scanner, as ``oracle.source_hints_for`` finds paths."""
    from utk_curio.backend.app.agents.application import source_grounding

    inner = example.get("dataflow")
    raw_nodes = list((inner if isinstance(inner, Mapping) else example).get("nodes") or [])
    order = list(origins)
    held = {str(dataset_id) for dataset_id in installed}
    reads: dict = {}
    for index, node in enumerate(expected.get("nodes") or []):
        if index >= len(order) or order[index] >= len(raw_nodes):
            continue
        content = raw_nodes[order[index]].get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        found = sorted({
            ref.literal for ref in source_grounding.scan_sources(content, "python")
            if ref.kind == "catalog-id" and ref.literal not in held
        })
        if found:
            reads[str(node.get("ref"))] = found
    return reads


def oracle_attempt(
    fixture,
    driver: InProcessDriver,
    *,
    templates: Mapping,
    example: Mapping,
    provision_datasets: bool = True,
    provision_packages: bool = True,
    account_only_packages: Iterable = (),
    responder: Callable | None = None,
    solve: bool = True,
    import_errors: Mapping | None = None,
    name_uninstalled_reads: bool = False,
) -> Attempt:
    """Drive one fixture through the production path with oracle replies.

    The reachability proof of memo dev/121 section 3.5: everything here is the
    real thing except the provider (scripted), the sandbox (faked) and the
    weights a model package's ``fetch`` names (a stand-in, planted for the
    turn and its Solve), so a score below 1.0 for an expressible fixture is a
    defect in the harness or in the runtime, never noise.

    *name_uninstalled_reads*: the plan's intent of each node names the Data
    Catalog ids its code reads that the attempt does not install, as a plan
    names the dataset a loader reads. A loader with none of them in its
    words asks its Dataset Finder first, which the oracle answers with no
    card, and a loader whose Finder found nothing is built only from a
    dataset tied to it (``grounding.datasets_tied_to``).
    """
    from utk_curio.backend.app.agents.evaluation import attempt as attempt_mod
    from utk_curio.backend.app.agents.evaluation import oracle
    from utk_curio.backend.app.agents.evaluation.canonical import canonical_graph_from_spec
    from utk_curio.backend.app.agents.evaluation.compare import Universe

    driver.use_scripted_provider()
    driver.stub_pip(import_errors=import_errors)
    driver.create_project(fixture_id=fixture.fixture_id)
    driver.install_and_attach()

    if provision_datasets:
        driver.install_datasets(fixture.required["datasets"])
    if account_only_packages:
        driver.install_packages_to_account_only(account_only_packages)
    if provision_packages:
        driver.install_packages_to_project(
            [p for p in fixture.required["packages"] if p not in set(account_only_packages)]
        )

    expected_graph = canonical_graph_from_spec(example, templates=templates)
    hints = oracle.source_hints_for(
        fixture.expected,
        example=example,
        origins=expected_graph.origins,
        paths=fixture.required.get("paths") or (),
    )
    if name_uninstalled_reads:
        reads = _uninstalled_catalog_reads(
            fixture.expected, example=example, origins=expected_graph.origins,
            installed=fixture.required["datasets"] if provision_datasets else (),
        )
        for ref, dataset_ids in reads.items():
            hints[ref] = sorted({*hints.get(ref, ()), *dataset_ids})
    try:
        plan = oracle.plan_for(
            fixture.expected,
            intents=fixture.intents,
            source_hints=hints,
            synthetic_refs=oracle.synthetic_refs_for(
                fixture.expected, example=example, origins=expected_graph.origins
            ),
            # #662: a planned node declares the widgets its code reads.
            widgets=oracle.widgets_for(
                fixture.expected, example=example, origins=expected_graph.origins
            ),
            # A planned Map Editor node names the edits it is to hold.
            edit_goals=oracle.edit_goals_for(
                fixture.expected, example=example, origins=expected_graph.origins
            ),
        )
    except oracle.Unrepresentable as gap:
        return Attempt(fixture_id=fixture.fixture_id, unrepresentable=gap.need, driver=driver)

    contents = oracle.content_replies(
        fixture.expected, example=example, origins=expected_graph.origins,
        only_executable=False,
    )
    kinds = {
        str(intent.get("ref")): str(intent.get("outputKind"))
        for intent in fixture.intents
        if intent.get("outputKind")
    }
    # #662: the runner dispatches a node's code with its chips resolved
    # (`[!! input_0 !!]` goes out as `input_0`), so the declared content is
    # matched in that form, resolved against the example's own circles.
    # Matched as written, fixture 08's JS join (whose code reads its inputs
    # through chips) fell through to the word heuristic below and was
    # answered "raster".
    from utk_curio.backend.app.execution.workflow_spec import (
        CodeReferenceError,
        parse_workflow_dict,
    )

    example_spec = parse_workflow_dict(example)
    parsed_by_id = {n.id: n for n in example_spec.nodes}
    inner = example.get("dataflow") if isinstance(example.get("dataflow"), Mapping) else example
    raw_nodes = [n for n in (inner.get("nodes") or []) if isinstance(n, Mapping)]
    refs = [str(n.get("ref")) for n in fixture.expected["nodes"]]
    node_id_of_ref = {
        ref: str(raw_nodes[origin].get("id")) for ref, origin in zip(refs, expected_graph.origins)
    }

    def _as_dispatched(ref: str, code: str) -> str:
        node = parsed_by_id.get(node_id_of_ref.get(ref, ""))
        if node is None or node.category != "code":
            return code  # only code nodes reach the sandbox
        language = "javascript" if node.engine == "javascript" else "python"  # as the runner picks
        try:
            # A dataset widget an input picks writes its first choice, as the
            # faked sandbox's read of that input picks it (fake_sandbox).
            return example_spec.node_code(node, language, code, picked=first_choice_reads(example_spec, node))
        except CodeReferenceError:
            return code

    code_to_kind = {
        _as_dispatched(ref, contents[ref]): kind for ref, kind in kinds.items() if ref in contents
    }

    # dev/125: matched by CONTAINMENT, not equality. The runtime wraps every
    # dispatched node in a determinism preamble (`_np.random.seed(42)` ...),
    # so the payload's `code` is never byte-equal to the content the fixture
    # declared -- an exact-match lookup silently never fired, and every node
    # fell through to the word heuristic below. That went unnoticed while the
    # heuristic happened to guess right; fixture 08's JS node returns a list of
    # layers and only MENTIONS "raster" in its comments, so the guess was
    # "raster", the downstream Autark grammar refused the type, and Solve
    # burned three correction rounds on a node whose content was never wrong.
    # Longest declared content first: a short snippet must not match inside a
    # longer one.
    # ... and whitespace-insensitively, because the wrapper also INDENTS the
    # node's code into a function body, so plain containment fails too.
    def _squeeze(text: str) -> str:
        return "".join(str(text).split())

    by_length = sorted(
        ((_squeeze(code), kind) for code, kind in code_to_kind.items()),
        key=lambda kv: len(kv[0]),
        reverse=True,
    )

    def kind_for(payload):
        code = _squeeze(payload.get("code") or payload.get("content") or "")
        for declared, kind in by_length:
            if declared and declared in code:
                return kind
        # A fake sandbox still has to answer plausibly: the runtime checks the
        # produced type against the DOWNSTREAM node's declared input ports, so
        # answering "dataframe" for code that plainly returns a GeoDataFrame
        # makes the runtime refuse a node the real sandbox would accept.
        lowered = code.lower()
        if "rasterio" in lowered or "raster" in lowered:
            return "raster"
        if "geopandas" in lowered or "geodataframe" in lowered or "gpd." in lowered:
            return "geodataframe"
        return "dataframe"

    driver.script(responder or oracle_responder(plan.as_reply(), contents))
    driver.fake_sandbox(kind_for=kind_for)

    # Taken out whatever happens, so no later test sees the stand-in.
    planted = driver.plant_fetched_weights([*fixture.required["packages"], *account_only_packages])
    try:
        turn = driver.run_turn(fixture.prompt, fixture.context)
        applied = driver.apply_under_policy(turn, required=fixture.required)
        if not turn.refused:
            driver.add_selection_tags(
                raw_nodes, {node_id_of_ref[node["ref"]]: node["title"] for node in plan.nodes}
            )
        solve_result = driver.solve() if solve else None
    finally:
        driver.remove_fetched_weights(planted)
    spec = driver.read_spec()

    universe = Universe(
        templates=frozenset(driver.roster_ids()),
        dataset_ids=frozenset(driver.catalog_dataset_ids()),
        package_dir_names=frozenset(driver.catalog_package_dir_names()),
        allowed_paths=frozenset(fixture.required.get("paths") or ()),
    )
    scored = attempt_mod.score_attempt(
        fixture,
        actual_spec=spec,
        templates=templates,
        example=example,
        universe=universe,
        solve_results=(solve_result.results if solve_result else {}),
        refused=turn.refused,
    )
    result = Attempt(
        fixture_id=fixture.fixture_id,
        turn=turn,
        solve=solve_result,
        spec=spec,
        applied=applied,
        driver=driver,
    )
    result.scored = scored
    return result
