"""Roster and template blocks handed to the model: available, enlistable, executable.

Application layer of the agents package (memo dev/142, B2; re-derived on enh/agent-catalog): cut from
``services.py`` by responsibility; every function keeps its name and body. Sibling modules are reached
module-qualified (``agents_<module>.name``) so a test that patches the owner is seen by every caller,
and import order between siblings cannot matter.
"""

from __future__ import annotations

import logging

from utk_curio.backend.app.agents.domain import agent_text, builtin

log = logging.getLogger(__name__)


def _node_is_executable(node_obj: dict | None, templates: dict | None = None) -> bool:
    """dev/118 (DEC-075) → dev/119 (DEC-076): the ONE executability predicate
    the batch, the per-node Solve and validate-node consult. With the roster
    snapshot the template's own facts decide; without one the legacy tables
    are the fallback."""
    from utk_curio.backend.app.execution.workflow_spec import is_executable_kind

    return is_executable_kind(str((node_obj or {}).get("type") or ""), templates)


def _roster_templates(user_key: str, project_id: str) -> dict | None:
    """dev/119: the roster snapshot for a project, or None when unreachable."""
    from utk_curio.backend.app.packages import service as _pkg

    return _pkg.roster_templates(user_key, project_id)


# Bounds for the run-time template roster (dev/48): plenty for every real
# project, small enough to never crowd the context.
_TEMPLATES_BLOCK_MAX_ENTRIES = 60


_TEMPLATES_BLOCK_DESC_CHARS = 140


# The grants that earn the run-time template roster: putting a template on the
# canvas (node.create), planning one (dataflow.plan.write), enlisting a package
# that provides one (package.install), or authoring a new one
# (package.draft.apply). This set covers every built-in that declares the
# `installedTemplates` read, which is what let dev/93 commit 4 retire the
# duplicate client-composed roster — the one that spelled ids VERSIONED while
# this one spelled them unversioned, and listed palette templates the project
# could not actually instantiate.
ROSTER_GRANTS = frozenset({
    "node.create", "dataflow.plan.write", "package.install", "package.draft.apply",
})


def _template_line(entry: dict, *, suffix: str = "") -> str:
    """One template, its description cut to the roster's length, the widgets
    a package template declares (a plan sets their values by name), and that
    it holds a document, when a function of its package takes one."""
    desc = (entry.get("description") or "")[:_TEMPLATES_BLOCK_DESC_CHARS]
    widgets = entry.get("widgets") or []
    if widgets:
        suffix = f" (widgets: {', '.join(widgets)})" + suffix
    if entry.get("runs"):
        suffix = f" ({_frame('template-document')})" + suffix
    return f"- {entry['id']} ({entry['label']})" + (f": {desc}" if desc else "") + suffix


def _frame(name: str) -> str:
    """The section *name* of the base entry's ``frames.md``: a roster's
    heading, or what a run is told when it has none."""
    return agent_text.section(builtin.FRAMES_FILE, name)


def _left_out_line(listed: int, total: int) -> str:
    """The line a roster half ends with when it lists fewer templates than it
    has, ``frames.md``'s ``templates-left-out`` with its ``{count}`` the
    number left out: a run shown part of a list is told it is part. Raises
    ``agent_text.AgentTextError`` when the section names ``{count}`` other
    than once."""
    if total <= listed:
        return ""
    line = _frame("templates-left-out")
    if line.count("{count}") != 1:
        raise agent_text.AgentTextError(
            f"{agent_text.PAGE_PREFIX}{builtin.FRAMES_FILE}, section templates-left-out, names "
            f"{{count}} {line.count('{count}')} times, where it names it once"
        )
    return "\n" + line.replace("{count}", str(total - listed))


def _available_templates_block(
    project_id: str, landscape: dict | None, *, notes_agent: bool = False
) -> str | None:
    """The grant-aware node-template listing appended to a node.create or
    dataflow.plan.write run's system content, composed from the
    packages-domain helpers so it is never stale (memo dev/48).

    Two sections, because one bucket could not express the difference that
    matters (memo dev/93 D4). "Available" is what this project can
    instantiate right now. "Installed but not enlisted" is what the user
    already owns and could enlist with one reviewed ``package.install``:
    without it, a template the user has looks identical to a template that
    does not exist anywhere, and an agent told to reuse concludes "there is
    no installed notes template on your canvas" and authors a duplicate
    package. The second section is offered only to a run that can act on it
    (a ``package.install`` grant); everyone else sees the roster unchanged.
    Its heading and lines are ``frames.md``'s (:func:`_frame`).
    """
    entries = [t for t in (landscape or {}).get("available", []) if t.get("authorable")]
    shown = entries[:_TEMPLATES_BLOCK_MAX_ENTRIES]
    if len(entries) > len(shown):
        log.warning(
            "Template roster truncated for project %s: %d of %d available "
            "templates listed",
            project_id, len(shown), len(entries),
        )
    if not shown:
        # dev/105 S1: an EMPTY roster is said, not omitted. The live failure:
        # this project's only available template was a Python compute node
        # (not authorable, so filtered out above), the section vanished, and
        # the model reached for the node type it could see on the canvas via
        # dataflow.read: refused, one round spent. Silence read as "no rule
        # here"; the explicit line names the rule and the way out.
        return _frame("no-templates")
    block = (
        _frame("templates") + "\n" + "\n".join(_template_line(t) for t in shown)
        + _left_out_line(len(shown), len(entries))
    )
    # dev/105 S1: the live roster held twelve built-in CODE templates and no
    # note template; the model took the post-it compute node it saw on the
    # canvas: refused, one round spent. A note-composing run is told, in the
    # roster itself, that nothing here renders a note and where the rung is.
    if notes_agent and not any(t.get("presentation") for t in shown):
        block = f"{block}\n{_frame('no-note-template')}"
    return block


def _enlistable_templates_block(project_id: str, landscape: dict | None, budget: int) -> str | None:
    """The "installed but not enlisted" half of the roster (memo dev/93 D4).

    Separate function, one shared line format: the sections are composed
    together but only this one is grant-gated, and it names the dirName the
    ``package.install`` proposal takes so the model never has to guess it.
    Its heading is ``frames.md``'s (:func:`_frame`).
    """
    if budget <= 0:
        return None
    rows = [
        r for r in (landscape or {}).get("notEnlisted", []) if r.get("authorable")
    ]
    shown = rows[:budget]
    if len(rows) > len(shown):
        log.warning(
            "Enlistable roster truncated for project %s: %d of %d listed",
            project_id, len(shown), len(rows),
        )
    if not shown:
        return None
    lines = [
        _template_line(r, suffix=f" (package {r['dirName']})") for r in shown
    ]
    return (
        _frame("templates-not-enlisted") + "\n" + "\n".join(lines)
        + _left_out_line(len(shown), len(rows))
    )


def _available_template(user_key: str, project_id: str, node_type: object) -> tuple[dict | None, str]:
    """Resolve ``node_type`` for node.create against the packages-domain gate
    (dev/48 reuse-first: the agents module owns no template knowledge).

    Thin wrapper over ``resolve_template`` since dev/93 D3 — the versioned
    tolerance added here for dev/90 A14 lived ONLY here, which is why the plan
    path kept refusing ids the model was handed. One gate now serves both;
    node.create is the caller that needs authored content, so it is the one
    that asks for ``require_authorable``.
    Returns ``(entry | None, error_text)``."""
    from utk_curio.backend.app.packages import service as packages_services

    return packages_services.resolve_template(
        user_key, project_id, node_type, require_authorable=True
    )


class _LazyRoster:
    """The Discovery Catalog sources this deployment has, by ``dirName``, read off disk
    on first use, so a pass with no coordinate never touches the roster and
    costs no web budget. An unreadable roster is an empty one."""

    def __init__(self, sources: dict | None = None) -> None:
        self._sources = sources
        self._described: dict[tuple[str, str], bool | None] = {}
        #: The name each source gave a resource it described (:meth:`describes`).
        self._names: dict[tuple[str, str], str] = {}
        #: Whom its describes are asked as (:meth:`asked_by`); None for the
        #: request's account.
        self.asker = None
        #: The lock its describes read what the asker holds under
        #: (:meth:`asked_by`); None when no Solve batch gives one.
        self.lookups = None

    def asked_by(self, user, *, lookups=None) -> "_LazyRoster":
        """This roster, its describes asked as *user*: the person a job's
        thread runs for, which holds no request, as a Solve's threads run for
        its ``acting_user``. A portal limits and keys its requests by the
        account that makes them, so a describe asked as no one shares one
        bucket with every other and never sends a token. None leaves them the
        request's account's. A describe ends with a read of what that account
        holds of the resource, made under *lookups* when given: the lock a
        Solve batch's threads take around their reads of the account's store
        (``SolveBatch.dataset_lookups``), held for that read alone."""
        self.asker = user
        self.lookups = lookups
        return self

    def get(self, dir_name: object) -> dict | None:
        if self._sources is None:
            self._sources = {}
            try:
                from utk_curio.backend.app.discovery.service import DiscoveryService

                listing = DiscoveryService().list_catalog()
            except Exception:  # noqa: BLE001 - an unreadable roster means "not actionable"
                log.warning("Could not read the Discovery Catalog roster", exc_info=True)
                listing = {}
            for source in listing.get("sources") or []:
                if source.get("dirName"):
                    self._sources[source["dirName"]] = source
        return self._sources.get(dir_name) if isinstance(dir_name, str) else None

    def declared(self, dir_name: object, resource_id: object) -> dict | None:
        """The resource *resource_id* the source *dir_name* declares, as its
        row of the roster says it, or None: what a portal holds is found by a
        search of it, so its row declares none."""
        resources = (self.get(dir_name) or {}).get("resources") or []
        return next((row for row in resources if row.get("resourceId") == resource_id), None)

    def direct(self) -> str | None:
        """The source that downloads a plain link, when the roster has one."""
        self.get(None)
        for dir_name, source in (self._sources or {}).items():
            if source.get("provider") == "direct" and (source.get("capabilities") or {}).get("download"):
                return dir_name
        return None

    def portal_coordinate(self, url: str) -> tuple[str, str] | None:
        """The coordinate of the dataset the link *url* names on a portal of
        the roster, which the portal's own export downloads whole: a source
        whose provider's base URL is on the link's host, and whose provider
        recognizes in the link a dataset id it takes (the provider modules'
        ``recognize``, as ``verify.py``'s refinements use it, and their
        ``RESOURCE_ID_RE``, which a describe and a download validate the id
        with). None for a link on no such portal, one that names no dataset
        id its provider takes (a CKAN or WFS recogniser answers with the
        whole link), and one that asks for more than the dataset: a link with
        a query, such as a Socrata ``$where`` or ``$limit``, which an export
        built from the id would drop, so such a link is downloaded as it is."""
        from urllib.parse import urlparse

        from utk_curio.backend.app.discovery.providers import RECOGNISERS

        parsed = urlparse(str(url or ""))
        host = (parsed.hostname or "").lower()
        if not host or parsed.query:
            return None
        self.get(None)
        for dir_name, source in (self._sources or {}).items():
            base = (urlparse(str(source.get("baseUrl") or "")).hostname or "").lower()
            if base != host:
                continue
            provider = next(
                (m for m in RECOGNISERS if getattr(m, "PROVIDER_TYPE", None) == source.get("provider")), None,
            )
            resource_id = str(provider.recognize(url) or "") if provider is not None else ""
            takes = getattr(provider, "RESOURCE_ID_RE", None)
            if resource_id and takes is not None and takes.match(resource_id):
                return dir_name, resource_id
        return None

    def describes(self, dir_name: str, resource_id: str, ask, *, budget=None) -> bool | None:
        """Whether the source *dir_name* describes *resource_id*, as *ask*
        answers it, called with the source, the resource, :attr:`asker` and
        :attr:`lookups`: the caller's describe through the Discovery Catalog
        (``proposals.acquire._source_describes``), asked once per resource in
        a pass. With *budget*, the run's web budget, each ask spends one call,
        and once it is spent the source is not asked: None, unconfirmed. A
        source that gave no answer (*ask* answers None) leaves the resource
        unconfirmed too, for the rest of the pass. What a source described
        keeps the name it gives the resource (:meth:`described_name`)."""
        key = (dir_name, resource_id)
        if key not in self._described:
            if budget is not None:
                if budget.exhausted:
                    return None
                budget.spend()
            answer = ask(dir_name, resource_id, self.asker, self.lookups)
            self._described[key] = None if answer is None else bool(answer)
            if isinstance(answer, dict) and str(answer.get("name") or "").strip():
                self._names[key] = str(answer["name"]).strip()
        return self._described[key]

    def described_name(self, dir_name: object, resource_id: object) -> str | None:
        """The name the source *dir_name* gave *resource_id* when it described
        it in this pass (:meth:`describes`), or None."""
        return self._names.get((dir_name, resource_id))
