"""The skills a run holds: the list its chat loads from, the skills it is handed, and ``skill.read``.

A skill (``domain/skills.py``, one folder of ``skills/``) tells an agent how
to do a specific task. A run holds its skills as agentskills.io's guide for
clients says (https://agentskills.io/client-implementation/adding-skills-support):

- **The agent's skills** are the ones its manifest names (``skills``), or
  every skill Curio ships when it names none, then what the account changed
  of them in the agent's details (``infrastructure/agent_skills.py``, read at
  the start of each run as the model chosen for it is): the ones it removed
  left out, the ones it added after the rest. Those its preamble holds
  already, as the default preamble holds the core skills, are in the system
  turn, so nothing below lists or hands them again. A name is a skill Curio
  ships or one the account holds of its own (:func:`account_skills`,
  ``repositories/user_skills.py``): one it imported, or its copy of one it
  added from the shared catalog, read leniently and held as written. A
  manifest also names a package's skill, ``<packageId>/<name>``, which its
  runs hold in every dataflow, from the package as it ships with Curio
  (:func:`named_skills`).
- **The packages' skills.** Every run on a dataflow also holds the skills of
  the packages the dataflow uses (``dataflow.packages``), each package's
  ``skills/`` (``packages.dataflow_skill_folders``), whatever its agent
  names, after the agent's own (:func:`package_skills`). They are read
  strictly, as the skills Curio ships are, and held as written: no marker of
  theirs is filled. A name shows once: Curio's skill, then the account's
  skill the agent holds, then the first package's, and a warning names each
  skill left out for it.
- **The catalog.** A chat run lists those skills, each by its name and
  description, under the guide's short instruction (the section
  ``skill-catalog`` of ``frames.md``), and is granted ``skill.read`` to load
  one when a task needs it (:func:`grants`). A run with nothing to list gets
  neither.
- **Handed skills.** A run is handed, in the same ``<skill_content>``
  wrapping and with no model call, the skills that serve what it works on,
  read from each skill's ``metadata``: ``curio-behaviors`` names the node
  behaviors it serves (a template's ``behavior``), ``curio-features`` the
  features of a dataflow it serves (:data:`FEATURES`), ``curio-refusals`` the
  checks whose refusal it answers, by the kind each check records
  (``map_edits.KIND`` and the like), and ``curio-templates``, in a package's
  skill, the templates of that package it serves, by their ids in its
  manifest (:func:`templates_served`), for a package whose templates share
  their behaviors with Curio's own.

  - A chat attached to a node, and a delegated run whose inputs name one, get
    the skills of that node's behavior and of its template.
  - A delegated run that writes code for no node, a package's, gets the
    skills of node code (:data:`CODE_BEHAVIOR`).
  - A delegated run of a mode that reads the dataflow (``dataflowContext``)
    gets the skills of its nodes' behaviors and templates and of its
    features. One whose inputs name a node gets, beside that node's, the
    skills of the features the node takes part in (:func:`node_features`):
    a delegate cannot load a skill, so a chart it writes downstream of a
    scenario box holds the scenario chips.
  - A Solve round after a check refused the round before gets the skills that
    answer that check (:func:`answering`).
  - Every run of a capability gets the capability's own ``skills``, whatever
    the agent's are.
  - Every run of the agent's instruction gets the instruction's own
    ``skills`` (``prompts.instruction.skills``), the procedures it follows: its
    chat, from its first message, and each capability with no instruction of
    its own, which runs the instruction.
- **Named skills.** A chat message that starts with ``/<name>``, a skill of
  the run's catalog, is handed that skill in its system turn, as the guide has
  a client do when a person activates a skill (``named``,
  ``skill_format.named_in``). A skill the run holds already is not handed
  again.
- **Asked-for skills.** A chat message that holds a word or phrase a skill of
  the run's catalog names in its ``curio-asks`` is handed that skill the same
  way, after the named ones (``asked``, ``skill_format.asked_in``): each word
  whole, in any case, never inside a longer word. Only a message a person
  wrote counts, for both hand-offs (``sessions.a_persons_message``): never the
  task the runtime records for a delegate, and never a delegated run's inputs,
  which :func:`for_delegated` reads for no word.
- **Picked skills.** Once the turn of a person's message is admitted, the
  chat's model is asked which skills of the catalog, of those the run does
  not hold (:func:`to_pick`), the message needs (``skill_picks.py``), and the
  run holds them after the asked-for ones (``picked``, :func:`hold_picked`).
  Its catalog then reads under the section ``skill-catalog-picked``, which
  has the chat load another only for what its work turns out to need. When
  that request did not answer, the run is as it was. A pick is for its one
  message: no later run is handed it, and the next message's is made anew.
- **Loaded skills.** What ``skill.read`` loads in a chat turn is recorded on
  the turn (``skillsLoaded`` in its execution record), and every later run of
  the conversation is handed it again (``kept``), so it outlives the trimming
  of older turns. One the conversation holds is not loaded again. A named or
  an asked-for skill is kept the same way. A result left out of a turn too
  long for its model's context window (``_RunConversation.shrink``) takes the
  skills and files it brought with it, and each can be read, or handed, again
  (:meth:`RunSkills.let_go`).
- **Skills a view hands.** A chat attached to the canvas, not to a node or a
  connection, that gets a view tool's result on a node whose template declares a view
  (:data:`VIEW_TOOLS`) gets with that result the skills of its catalog that
  serve the node's behavior and template, for its agent's category, and that
  it does not hold yet, as ``skill.read`` loads them, and they are recorded as
  loaded (:func:`handed_on_touch`).
- **For whom.** A skill whose ``curio-categories`` names agent categories
  serves only runs of agents of those categories (:func:`for_the_category`):
  only they are handed it for what they work on, for a check's refusal or
  with a view's result. The catalog of any agent that holds it lists it, so
  a chat may load it and a message may name it.

A chat run's skills ride its loop context (``skills``), where ``skill.read``
(:func:`read`) answers from them and records what it loads.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from utk_curio.backend.app.agents.application import askers as agents_askers
from utk_curio.backend.app.agents.application import dataflow_block as agents_dataflow_block
from utk_curio.backend.app.agents.application import tools
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.domain import builtin
from utk_curio.backend.app.agents.domain import dashboards
from utk_curio.backend.app.agents.domain import plan_topology
from utk_curio.backend.app.agents.domain import skills as skill_format
from utk_curio.backend.app.agents.domain import tool_names
from utk_curio.backend.app.agents.infrastructure import agent_skills as agent_skill_store
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.app.agents.repositories import user_skills
from utk_curio.backend.app.execution import run_plan
from utk_curio.backend.app.packages import service as packages_services
from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

log = logging.getLogger(__name__)

#: The tool a chat run loads a skill or one of its files with.
TOOL = tools.SKILL_TOOL
#: The keys of a skill's ``metadata`` that name what it serves, each a list of
#: names with a space between each: node behaviors, features of a dataflow,
#: the checks whose refusal it answers, and, in a package's skill, templates
#: of its package.
BEHAVIORS_KEY = "curio-behaviors"
FEATURES_KEY = "curio-features"
REFUSALS_KEY = "curio-refusals"
TEMPLATES_KEY = "curio-templates"
#: The features of a dataflow a skill can serve, by the names its
#: ``curio-features`` gives them: scenario boxes, interaction edges and nodes
#: pinned to the dashboard.
SCENARIO_BOXES = "scenario-boxes"
INTERACTION_EDGES = "interaction-edges"
PINNED_TILES = "pinned-tiles"
FEATURES = (SCENARIO_BOXES, INTERACTION_EDGES, PINNED_TILES)
#: The behavior of node code: what a run that writes code for no node writes.
CODE_BEHAVIOR = "code"
#: What a mode reads when it reads the whole dataflow (a capability's ``reads``).
DATAFLOW_CONTEXT = "dataflowContext"
#: The tools whose result on a node hands a chat on the canvas the skills of
#: that node's view it does not hold yet (:func:`handed_on_touch`).
VIEW_TOOLS = ("node.output.read", "node.output.picture", "view.picture", "view.select")
#: The sections of ``frames.md`` that hold the catalog's instruction, the one
#: it has once the pick of the run's message answered, and the line before a
#: skill's list of files.
CATALOG_SECTION = "skill-catalog"
PICKED_SECTION = "skill-catalog-picked"
FILES_SECTION = "skill-files"


@dataclass
class RunSkills:
    """The skills one run holds, each list in the order it is listed in."""

    #: What its chat may load with ``skill.read``, listed in its system turn.
    catalog: tuple[skill_format.Skill, ...] = ()
    #: What it is handed in its system turn.
    handed: tuple[skill_format.Skill, ...] = ()
    #: What earlier turns of its conversation loaded, handed again.
    kept: tuple[skill_format.Skill, ...] = ()
    #: What its message named, ``/<name>``, handed in its system turn.
    named: tuple[skill_format.Skill, ...] = ()
    #: What its message asked for in words a skill names (``curio-asks``),
    #: handed in its system turn.
    asked: tuple[skill_format.Skill, ...] = ()
    #: What the chat's model picked for its message (:func:`hold_picked`),
    #: handed in its system turn, and whether it answered at all.
    picked: tuple[skill_format.Skill, ...] = ()
    pick_answered: bool = False
    #: The skills its preamble holds already, by name.
    placed: frozenset[str] = frozenset()
    #: What ``skill.read`` loaded this turn, by name, in order, each once:
    #: what later turns are handed again (``kept``).
    loaded: list[str] = field(default_factory=list)
    #: The files ``skill.read`` read this turn, as ``(skill, path)``, whose
    #: results the conversation holds: a text, or a picture once it was sent.
    files_read: list[tuple[str, str]] = field(default_factory=list)
    #: The skills of :attr:`loaded` whose text the conversation lost with the
    #: result that brought it (:meth:`let_go`), and has not taken in again.
    left_out: set[str] = field(default_factory=set)
    #: What the latest call brought, until its result is kept (:meth:`brought`).
    bringing: list[tuple[str, str | None]] = field(default_factory=list)
    #: The category of the run's agent, its manifest's, which a skill's
    #: ``curio-categories`` is read against (:func:`serving`).
    category: str | None = None
    #: The package each package's skill of the catalog comes from,
    #: ``<packageId>@<major>``, by the skill's name (:func:`templates_served`).
    packages: Mapping[str, str] = field(default_factory=dict)
    #: Whether the run is a chat attached to the canvas, which a view tool's
    #: result on a node hands that node's skills (:func:`handed_on_touch`).
    on_the_canvas: bool = False

    @property
    def names(self) -> list[str]:
        """The names ``skill.read`` takes: the catalog's."""
        return [skill.name for skill in self.catalog]

    def holds(self, name: str) -> bool:
        """Whether the run's conversation holds the skill *name* already: in
        its preamble, handed, kept, named, asked for, picked, or loaded this
        turn and not left out of it since."""
        return (
            name in self.placed or (name in self.loaded and name not in self.left_out)
            or any(skill.name == name for skill in self.in_its_system_turn())
        )

    def in_its_system_turn(self) -> tuple[skill_format.Skill, ...]:
        """The skills its system turn holds beyond its preamble's, in order:
        those it is handed, those it kept, those its message named, those its
        message asked for, then those picked for its message."""
        return (*self.handed, *self.kept, *self.named, *self.asked, *self.picked)

    def held(self) -> list[str]:
        """The skills its system turn holds, by name: its preamble's, then
        the others (:meth:`in_its_system_turn`)."""
        return [*sorted(self.placed), *(skill.name for skill in self.in_its_system_turn())]

    def take_in(self, name: str, path: str | None = None) -> None:
        """The result of the call that runs now brings the skill *name* into
        the conversation, or with *path* its file at that path."""
        self.bringing.append((name, path))
        if path is not None:
            self.files_read.append((name, path))
            return
        self.left_out.discard(name)
        if name not in self.loaded:
            self.loaded.append(name)

    def brought(self) -> list[tuple[str, str | None]]:
        """What the latest call brought (:meth:`take_in`), told once, to
        whoever keeps its result."""
        found, self.bringing = self.bringing, []
        return found

    def let_go(self, name: str, path: str | None = None) -> None:
        """The conversation holds the skill *name*, or with *path* its file at
        that path, no more: the result that brought it was left out. It can be
        read, or handed, again. :attr:`loaded` keeps the skill, which later
        turns are handed whatever this one left out."""
        if path is None:
            self.left_out.add(name)
        elif (name, path) in self.files_read:
            self.files_read.remove((name, path))

    def pins(self) -> dict:
        """What the run's system turn held of its skills, for its record:
        the catalog's names, the skills it was handed, those it kept from
        earlier turns, those its message named, those its message asked for
        and those picked for it, each only when there is one."""
        found = {
            "catalog": self.names,
            "handed": [skill.name for skill in self.handed],
            "kept": [skill.name for skill in self.kept],
            "named": [skill.name for skill in self.named],
            "asked": [skill.name for skill in self.asked],
            "picked": [skill.name for skill in self.picked],
        }
        return {key: names for key, names in found.items() if names}


# --- Whose skills -----------------------------------------------------------------


def shipped_skills() -> dict[str, skill_format.Skill]:
    """Every skill Curio ships, read strictly, by name."""
    return {skill.name: skill for skill in skill_format.shipped_skills()}


def account_skills(user_key: str | None) -> dict[str, skill_format.Skill]:
    """The skills the account *user_key* holds of its own
    (``repositories/user_skills.py``): those it imported and its copies of
    skills from the shared catalog, read leniently, as a skill brought from
    elsewhere is, by name. One whose name is not its folder's, or is a skill
    Curio ships, is left out and logged, as is one that cannot be read."""
    if not user_key:
        return {}
    try:
        folders = user_skills.folders(user_key)
    except (OSError, ValueError) as exc:
        log.warning("Could not list the skills of account %s: %s", user_key, exc)
        return {}
    shipped = {folder.name for folder in skill_format.shipped_folders()}
    found: dict[str, skill_format.Skill] = {}
    for folder in folders:
        try:
            skill = skill_format.parse(folder, strict=False)
        except (OSError, ValueError) as exc:  # a SkillError, or a file that is not UTF-8
            log.warning("Runs go without the skill in %s, which cannot be read: %s", folder, exc)
            continue
        if skill.name != folder.name or skill.name in shipped:
            log.warning("Runs go without the skill in %s: its name, %s, is %s", folder, skill.name,
                        "a skill Curio ships" if skill.name in shipped else "not its folder's")
            continue
        found[skill.name] = skill
    return found


def usable_skills(user_key: str | None,
                  shipped: Mapping[str, skill_format.Skill] | None = None) -> dict[str, skill_format.Skill]:
    """Every skill an agent of the account *user_key* may hold, by name: the
    skills Curio ships, then the account's own (:func:`account_skills`)."""
    shipped = shipped_skills() if shipped is None else shipped
    return {**shipped, **account_skills(user_key)}


@dataclass(frozen=True)
class Named:
    """An agent and the skills its manifest may name, each by its own name
    (:func:`named_skills`)."""

    #: The manifest, a package's skill it names under the skill's name alone.
    manifest: object
    #: The skills it may name, by name: those an agent of the account may
    #: hold, and the packages' it names.
    usable: Mapping[str, skill_format.Skill]
    #: The package of each skill of a package it names, ``<packageId>@<major>``,
    #: by the skill's name.
    packages: Mapping[str, str] = field(default_factory=dict)


def named_skills(manifest, usable: Mapping[str, skill_format.Skill],
                 shipped: Mapping[str, skill_format.Skill]) -> Named:
    """The agent *manifest* defines with the skills it may name: *usable*,
    those an agent of the account may hold, and each skill of a package it
    names, ``<packageId>/<name>``, in its ``skills``, its instruction's or a
    capability's, read from the package as it ships with Curio
    (``packages.shipped_skill_folder``), so its runs hold it in every
    dataflow. A name Curio ships a skill by stays that skill's
    (:func:`first_of_each_name`), and one no shipped package has a skill for
    stays as written, the name of no skill."""
    capabilities = getattr(manifest, "capabilities", None) or ()
    lists = [getattr(manifest, "skills", None) or (), _instruction_skills(manifest), *(c.skills for c in capabilities)]
    refs = {name: ref for names in lists for name in names if (ref := tool_names.of_package(name)) is not None}
    if not refs:
        return Named(manifest, usable)
    own_names: dict[str, str] = {}
    packages: dict[str, str] = {}
    held = dict(usable)
    for name, ref in refs.items():
        folder = packages_services.shipped_skill_folder(*ref)
        for dir_name, skill in first_of_each_name([folder], shipped) if folder is not None else ():
            if skill.name not in packages:
                own_names[name], packages[skill.name], held[skill.name] = skill.name, dir_name, skill

    def by_own_name(names):
        return None if names is None else tuple(dict.fromkeys(own_names.get(name, name) for name in names))

    return Named(replace(
        manifest, skills=by_own_name(manifest.skills),
        capabilities=[replace(capability, skills=by_own_name(capability.skills)) for capability in capabilities],
        prompts={key: replace(asset, skills=by_own_name(asset.skills)) for key, asset in manifest.prompts.items()},
    ), held, packages)


def agent_skills(manifest, shipped: Mapping[str, skill_format.Skill] | None = None, *,
                 choice: agent_skill_store.SkillChoice | None = None,
                 usable: Mapping[str, skill_format.Skill] | None = None) -> tuple[skill_format.Skill, ...]:
    """The skills the agent *manifest* defines may hold, in its order: the
    ones it names, or every skill Curio ships when it names none (and when
    there is no manifest). With *choice*, what an account changed of them
    (:func:`account_choice`): the ones it removed are left out, and the ones
    it added follow the rest, in the order it added them. A name is found in
    *usable*, the skills an agent of the account may hold
    (:func:`usable_skills`), or only among the skills Curio ships without
    it; a name found nowhere is left out and logged."""
    shipped = shipped_skills() if shipped is None else shipped
    usable = shipped if usable is None else usable
    names = getattr(manifest, "skills", None)
    if names is None:
        found = list(shipped.values())
    else:
        unknown = [name for name in names if name not in usable]
        if unknown:
            log.warning("Agent %s names skills Curio does not ship and its account does not hold, so its runs go "
                        "without them: %s", getattr(manifest, "dir_name", "?"), ", ".join(unknown))
        found = [usable[name] for name in names if name in usable]
    if choice:
        found = [skill for skill in found if skill.name not in choice.removed]
        found += [usable[name] for name in choice.added
                  if name in usable and all(skill.name != name for skill in found)]
    return tuple(found)


def account_choice(user_key: str | None, manifest) -> agent_skill_store.SkillChoice:
    """What the account *user_key* changed of the skills of the agent
    *manifest* defines, by its id (``infrastructure/agent_skills.py``). A file
    that cannot be read changes nothing for a run: it is logged, and the run
    holds the skills the manifest names."""
    agent_id = getattr(manifest, "agent_id", None)
    if not user_key or not isinstance(agent_id, str):
        return agent_skill_store.SkillChoice()
    try:
        return agent_skill_store.default_store().choice(user_key, agent_id)
    except ValueError as exc:  # AgentSkillsError, or a key no store holds
        log.warning("Runs of %s hold the skills its manifest names: %s", agent_id, exc)
        return agent_skill_store.SkillChoice()


def placed_in(preamble: str | None, shipped: Mapping[str, skill_format.Skill]) -> frozenset[str]:
    """The skills *preamble* holds already, by name: each one whose body, as
    an agent reads it, is in the preamble's text."""
    if not preamble:
        return frozenset()
    return frozenset(name for name in shipped if agent_text.skill_text(name) in preamble)


def package_skills(user_key: str | None, spec, shipped: Mapping[str, skill_format.Skill],
                   held: Iterable[skill_format.Skill] = (), *, named: Mapping[str, str] | None = None,
                   project_id: str | None = None, asker=None) -> tuple[tuple[str, skill_format.Skill], ...]:
    """The skills of the packages the dataflow *spec* uses, as
    ``(<packageId>@<major>, skill)``: the packages in the lockfile's order,
    each one's skills by name (``packages.dataflow_skill_folders``), a name
    once, after a skill Curio ships (*shipped*) and a skill of the account
    the agent holds (*held*) (:func:`first_of_each_name`). A skill the agent's
    manifest names from the same package (*named*, :attr:`Named.packages`) is
    held already, as the package ships with Curio, so it is no other's here.

    A run for an editor the owner invited (*asker*, else the request's
    account) of the dataflow *project_id* holds only the skills of the
    packages its owner added to it herself, and the owner's runs every
    package's (``askers.holds_package``)."""
    holds = agents_askers.holds_package(user_key, project_id, asker)
    ids = {name: dir_name.partition("@")[0] for name, dir_name in (named or {}).items()}
    folders = [(dir_name, folder) for dir_name, folder in packages_services.dataflow_skill_folders(user_key, spec)
               if holds(dir_name) and ids.get(folder.name) != dir_name.partition("@")[0]]
    return first_of_each_name(folders, shipped, held)


def first_of_each_name(folders: Iterable[tuple[str, Path]], shipped: Mapping[str, skill_format.Skill],
                       held: Iterable[skill_format.Skill] = (), *,
                       quiet: bool = False) -> tuple[tuple[str, skill_format.Skill], ...]:
    """The skills of the packages' *folders*, each ``(<packageId>@<major>,
    folder)``, as ``(<packageId>@<major>, skill)``, each read strictly, as
    the skills Curio ships are. A name shows once, in this order: a skill
    Curio ships (*shipped*), a skill of the account's (*held*), then the
    first package's. A package's skill of a name taken so is left out, and a
    warning names it, its package and whose skill runs hold by that name.
    One that cannot be read is left out and logged. *quiet* logs none of it,
    for a reader that is no run: the Skill Catalog lists the packages'
    skills in this order (``skill_catalog.seen_skills``)."""
    warn = (lambda *_args: None) if quiet else log.warning
    held_names = {skill.name for skill in held}
    found: dict[str, tuple[str, skill_format.Skill]] = {}
    for dir_name, folder in folders:
        try:
            skill = skill_format.parse(folder)
        except (OSError, ValueError) as exc:  # a SkillError, or a file that is not UTF-8
            warn("Runs on this dataflow go without a skill of %s, which cannot be read: %s", dir_name, exc)
            continue
        if skill.name in shipped:
            warn("The skill %s of %s is left out of runs: its name is a skill Curio ships, which they hold",
                 skill.name, dir_name)
        elif skill.name in held_names:
            warn("The skill %s of %s is left out of runs: the agent holds the account's own skill of that "
                 "name", skill.name, dir_name)
        elif skill.name in found:
            warn("The skill %s of %s is left out of runs: %s ships a skill of that name, which they hold",
                 skill.name, dir_name, found[skill.name][0])
        else:
            found[skill.name] = (dir_name, skill)
    return tuple(found.values())


def _pool(user_key: str | None, manifest, preamble: str | None,
          spec=None, *, project_id: str | None = None,
          asker=None) -> tuple[Named, frozenset[str], tuple[skill_format.Skill, ...], dict[str, str]]:
    """The agent *manifest* defines with every skill it may name for the
    account *user_key* (:func:`usable_skills`, :func:`named_skills`), the ones
    *preamble* holds, the skills a run may hold that it does not (the
    agent's, after what the account changed of them, then those of the
    packages the dataflow *spec*, *project_id*, uses, :func:`package_skills`,
    for the run's *asker*), and the package each package's skill comes from,
    ``<packageId>@<major>``, by the skill's name."""
    shipped = shipped_skills()
    named = named_skills(manifest, usable_skills(user_key, shipped), shipped)
    placed = placed_in(preamble, shipped)
    agents = agent_skills(named.manifest, shipped, choice=account_choice(user_key, manifest), usable=named.usable)
    own = tuple(skill for skill in agents if skill.name not in placed)
    packaged = package_skills(user_key, spec, shipped, own, named=named.packages, project_id=project_id, asker=asker)
    return named, placed, (*own, *(skill for _, skill in packaged)), {
        **named.packages, **{skill.name: dir_name for dir_name, skill in packaged},
    }


# --- What serves what ---------------------------------------------------------------


def _named(skill: skill_format.Skill, key: str) -> set[str]:
    return set(str(skill.metadata.get(key) or "").split())


def serving(pool: Iterable[skill_format.Skill], *, category: str | None, behaviors: Iterable[str] = (),
            features: Iterable[str] = (), templates: Iterable[object] = (),
            packages: Mapping[str, str] | None = None) -> tuple[skill_format.Skill, ...]:
    """The skills of *pool*, in its order, whose metadata names one of
    *behaviors* (``curio-behaviors``) or of *features* (``curio-features``),
    or, for a skill a package ships (*packages* names the package of each by
    the skill's name), the template of one of the node types *templates*
    (:func:`templates_served`). A skill that names the categories of the
    agents it is for (``curio-categories``, ``skill_format.categories_of``)
    serves only a run of an agent of *category*, its manifest's."""
    behaviors, features = set(behaviors), set(features)
    node_types = {packages_services.canonical_template_id(t) for t in templates if isinstance(t, str) and t}
    packages = packages or {}
    return tuple(
        skill for skill in pool
        if for_the_category(skill, category) and (
            _named(skill, BEHAVIORS_KEY) & behaviors or _named(skill, FEATURES_KEY) & features
            or templates_served(skill, packages.get(skill.name)) & node_types
        )
    )


def for_the_category(skill: skill_format.Skill, category: str | None) -> bool:
    """Whether *skill* is for a run of an agent of *category*: one that names
    no categories is for every agent, and one that names them only for an
    agent of one of them."""
    categories = skill_format.categories_of(skill)
    return categories is None or category in categories


def templates_served(skill: skill_format.Skill, package: str | None) -> set[str]:
    """The templates *skill* serves, as canonical node types
    (``<packageId>/<templateId>``), when the package *package*
    (``<packageId>@<major>``) ships it: the templates its ``curio-templates``
    names, by their ids in that package's manifest. None for a skill no
    package ships, so a package's skill serves its own package's nodes and
    no other's."""
    if not package:
        return set()
    package_id = package.rsplit("@", 1)[0]
    return {f"{package_id}/{template}" for template in _named(skill, TEMPLATES_KEY)}


def answering(pool: Iterable[skill_format.Skill], kind: str,
              node_behaviors: Iterable[str] = (), *, category: str | None) -> tuple[skill_format.Skill, ...]:
    """The skills of *pool*, in its order, that answer the check whose
    refusal recorded *kind* (their ``curio-refusals`` names it), for a run of
    an agent of *category* (:func:`for_the_category`). Of those
    that serve node behaviors, only the ones serving one of *node_behaviors*,
    the behaviors of the node the refused round wrote, when they are known:
    the document check is answered by the Autark skill for an Autark node and
    by the Vega-Lite starter for a chart."""
    node_behaviors = set(node_behaviors)
    found = []
    for skill in pool:
        if kind not in _named(skill, REFUSALS_KEY) or not for_the_category(skill, category):
            continue
        serves = _named(skill, BEHAVIORS_KEY)
        if serves and node_behaviors and not serves & node_behaviors:
            continue
        found.append(skill)
    return tuple(found)


def handed_on_touch(user_key: str, project_id: str, run: RunSkills, spec,
                    node_id: object) -> tuple[skill_format.Skill, ...]:
    """The skills a chat on the canvas, *run*, is handed with a view tool's
    result on the node *node_id* of the dataflow *spec* (:data:`VIEW_TOOLS`):
    those of its catalog serving the node's behavior and template, for its
    agent's category, that its conversation does not hold yet, each recorded
    as loaded, as ``skill.read`` records one, so the turn's later results and
    the conversation's later turns hold them and none hands them again. None
    for a chat attached to a node, which holds its node's skills from its
    start, or to a connection, and for a node whose template declares no
    view."""
    if not run.on_the_canvas or not isinstance(node_id, str) or not node_id:
        return ()
    node_type = agents_dataflow_block.node_type_of(spec, node_id)
    if not node_type or TemplateGrammars.for_account(user_key).node(node_type).view is None:
        return ()
    found = tuple(
        skill for skill in serving(run.catalog, category=run.category,
                                   behaviors=behaviors_of(user_key, project_id, [node_type]),
                                   templates=[node_type], packages=run.packages)
        if not run.holds(skill.name)
    )
    for skill in found:
        run.take_in(skill.name)
    return found


def handed_text(node_id: str, handed: Iterable[skill_format.Skill]) -> str:
    """What a view tool's result says after its own words of the skills
    *handed* with it (:func:`handed_on_touch`): a line naming them, then
    each as ``skill.read`` loads it (:func:`content`)."""
    handed = tuple(handed)
    line = agent_text.message("skills.handed-with-a-view", node_id=repr(node_id),
                              names=", ".join(skill.name for skill in handed))
    return "\n\n".join([line, *(content(skill, readable=True) for skill in handed)])


def _dataflow(spec) -> dict:
    dataflow = spec.get("dataflow") if isinstance(spec, dict) else None
    return dataflow if isinstance(dataflow, dict) else {}


def _dicts(value) -> list[dict]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def behaviors_of(user_key: str, project_id: str, node_types: Iterable[object]) -> set[str]:
    """The behaviors the templates of *node_types* name, as a run finds each
    template (``packages.template_behavior``)."""
    found: set[str] = set()
    for node_type in sorted({t for t in node_types if isinstance(t, str) and t}):
        behavior = packages_services.template_behavior(user_key, project_id, node_type)
        if behavior:
            found.add(behavior)
    return found


def dataflow_features(spec) -> set[str]:
    """The features of :data:`FEATURES` the dataflow *spec* holds: a scenario,
    an interaction edge (``plan_topology.is_interaction_edge``), a node pinned
    to its dashboard (``dashboards.is_pinned``)."""
    dataflow = _dataflow(spec)
    found: set[str] = set()
    if _dicts(dataflow.get("scenarios")):
        found.add(SCENARIO_BOXES)
    if any(plan_topology.is_interaction_edge(edge) for edge in _dicts(dataflow.get("edges"))):
        found.add(INTERACTION_EDGES)
    if any(dashboards.is_pinned(node) for node in _dicts(dataflow.get("nodes"))):
        found.add(PINNED_TILES)
    return found


def node_features(spec, node_id: object) -> set[str]:
    """The features of :data:`FEATURES` the node *node_id* of the dataflow
    *spec* takes part in: a scenario box it is in or reads from, at any
    distance through data edges (``run_plan.ancestors``), an interaction edge
    of its own, its pin on the dashboard. Empty for a node *spec* does not
    hold."""
    dataflow = _dataflow(spec)
    node = next((n for n in _dicts(dataflow.get("nodes")) if n.get("id") == node_id), None)
    if node is None:
        return set()
    edges = _dicts(dataflow.get("edges"))
    boxed = {member for scenario in _dicts(dataflow.get("scenarios"))
             if isinstance(scenario.get("nodes"), list) for member in scenario["nodes"] if isinstance(member, str)}
    found: set[str] = set()
    if boxed & run_plan.ancestors(node_id, edges):
        found.add(SCENARIO_BOXES)
    if any(plan_topology.is_interaction_edge(edge) and node_id in (edge.get("source"), edge.get("target"))
           for edge in edges):
        found.add(INTERACTION_EDGES)
    if dashboards.is_pinned(node):
        found.add(PINNED_TILES)
    return found


def _reads(manifest, capability: str) -> tuple[str, ...]:
    """What a run of *capability* reads: the capability's own ``reads``, else
    the agent's (``inputs.reads``)."""
    if manifest is None:
        return ()
    declared = manifest.capability(capability)
    if declared is not None and declared.reads:
        return tuple(declared.reads)
    return tuple(manifest.inputs_reads)


# --- A run's skills ------------------------------------------------------------------


def _own(names: Iterable[str], usable: Mapping[str, skill_format.Skill], placed: frozenset[str],
         handed: list[skill_format.Skill], whose: str) -> list[skill_format.Skill]:
    """The skills *names* names, a capability's or an instruction's own, that
    *handed* and the preamble (*placed*) do not hold already, from every skill
    an agent of the account may hold (*usable*). A name of no such skill is
    left out and logged."""
    found: list[skill_format.Skill] = []
    for name in names:
        if name not in usable:
            log.warning("%s names a skill Curio does not ship and the account does not hold, %s, so its runs go "
                        "without it", whose, name)
        elif name not in placed and all(skill.name != name for skill in (*handed, *found)):
            found.append(usable[name])
    return found


def _instruction_skills(manifest) -> tuple[str, ...]:
    """The skills every run of the agent's instruction is handed (``prompts.instruction.skills``)."""
    return tuple(getattr(manifest, "instruction_skills", None) or ())


def for_chat(user_key: str, project_id: str, manifest, spec, target, preamble: str | None,
             prior_turns, *, message: str | None = None, asker=None) -> RunSkills:
    """The skills of a chat run of the agent *manifest* defines, on the
    dataflow *spec*, attached to *target*, whose preamble is *preamble*,
    after the turns *prior_turns* of its conversation, for its *message*: the
    catalog of its skills and of the dataflow's packages (for an editor who
    asks, *asker* else the request's account, those the owner added,
    :func:`package_skills`), the ones serving the behavior and the template of
    the node it is attached to, then its instruction's own, those its
    conversation took in before (:func:`loaded_before`), those *message* names
    (``skill_format.named_in``), then those it asks for in words a skill names
    (``skill_format.asked_in``), that it does not hold already. *message*
    counts only as a message a person wrote (``sessions.a_persons_message``):
    the task the runtime records for a delegate names and asks for none. The
    pick asks a model, so it comes later (:func:`hold_picked`)."""
    agent, placed, pool, packages = _pool(user_key, manifest, preamble, spec, project_id=project_id, asker=asker)
    manifest, usable = agent.manifest, agent.usable
    category = getattr(manifest, "category", None)
    node_id = target.get("targetId") if isinstance(target, dict) and target.get("kind") == "node" else None
    node_type = agents_dataflow_block.node_type_of(spec, node_id) if node_id else None
    handed = list(serving(
        pool, category=category, behaviors=behaviors_of(user_key, project_id, [node_type]), templates=[node_type],
        packages=packages,
    ) if node_type else ())
    handed += _own(_instruction_skills(manifest), usable, placed, handed,
                   f"The instruction of agent {getattr(manifest, 'dir_name', '?')}")
    by_name = {skill.name: skill for skill in pool}
    kept = tuple(
        by_name[name] for name in loaded_before(prior_turns)
        if name in by_name and all(skill.name != name for skill in handed)
    )
    held = {skill.name for skill in (*handed, *kept)}
    persons = message if sessions.a_persons_message({"role": "user", "text": message}) else None
    named = tuple(by_name[name] for name in skill_format.named_in(persons, by_name) if name not in held)
    held |= {skill.name for skill in named}
    asked = tuple(by_name[name] for name in skill_format.asked_in(persons, by_name.values()) if name not in held)
    on_the_canvas = isinstance(target, dict) and target.get("kind") == "canvas"
    return RunSkills(catalog=pool, handed=tuple(handed), kept=kept, named=named, asked=asked, placed=placed,
                     category=category, packages=packages, on_the_canvas=on_the_canvas)


def for_delegated(user_key: str, project_id: str, manifest, capability: str, inputs, spec,
                  preamble: str | None, *, refused: str | None = None, asker=None) -> RunSkills:
    """The skills a delegated run of *capability* of the agent *manifest*
    defines is handed, with *inputs*, in the dataflow *spec*: those serving
    what it works on, of its agent and of the dataflow's packages (for an
    editor who asks, *asker* else the request's account, those the owner
    added, :func:`package_skills`), those answering the check that refused
    its last round (*refused*, the kind that refusal records), then the
    capability's own, then, for a capability with no instruction of its own,
    which runs the agent's instruction, the instruction's. It lists none: it
    holds no tool. The words of *inputs* hand no skill: they are an agent's,
    and only a person's message asks for one (``skill_format.asked_in``)."""
    agent, placed, pool, packages = _pool(user_key, manifest, preamble, spec, project_id=project_id, asker=asker)
    manifest, usable = agent.manifest, agent.usable
    behaviors: set[str] = set()
    features: set[str] = set()
    templates: list[object] = []
    node_type = agents_dataflow_block.named_node_type(inputs, lambda: spec)
    node_behaviors = behaviors_of(user_key, project_id, [node_type]) if node_type else set()
    if node_type:
        behaviors |= node_behaviors
        templates.append(node_type)
        if DATAFLOW_CONTEXT in _reads(manifest, capability):
            features |= node_features(spec, agents_dataflow_block.named_node_id(inputs))
    elif capability in agents_dataflow_block.CODE_CAPABILITIES:
        behaviors.add(CODE_BEHAVIOR)
    elif DATAFLOW_CONTEXT in _reads(manifest, capability):
        templates = [n.get("type") for n in _dicts(_dataflow(spec).get("nodes"))]
        behaviors |= behaviors_of(user_key, project_id, templates)
        features |= dataflow_features(spec)
    category = getattr(manifest, "category", None)
    handed = list(serving(pool, category=category, behaviors=behaviors, features=features, templates=templates,
                          packages=packages))
    if isinstance(refused, str) and refused:
        handed += [skill for skill in answering(pool, refused, node_behaviors, category=category)
                   if skill not in handed]
    declared = manifest.capability(capability) if manifest is not None else None
    handed += _own(declared.skills if declared is not None else (), usable, placed, handed,
                   f"Capability {capability}")
    if declared is None or not declared.instruction:
        handed += _own(_instruction_skills(manifest), usable, placed, handed,
                       f"The instruction of agent {getattr(manifest, 'dir_name', '?')}")
    return RunSkills(handed=tuple(handed), placed=placed)


def to_pick(run: RunSkills) -> tuple[skill_format.Skill, ...]:
    """The skills a pick for the run's message chooses from
    (``skill_picks.py``): those of its catalog the run does not hold."""
    return tuple(skill for skill in run.catalog if not run.holds(skill.name))


def hold_picked(run: RunSkills, names: Iterable[str] | None) -> None:
    """The chat's model picked the skills *names* of the run's catalog for
    its message: the run holds them, in that order. No names is an answer
    too; None is no answer, and takes back what an earlier one gave."""
    by_name = {skill.name: skill for skill in run.catalog}
    run.picked = tuple(by_name[name] for name in names or ())
    run.pick_answered = names is not None


def loaded_before(turns) -> list[str]:
    """The skills *turns*, a conversation's, took in for the rest of it,
    oldest first and each once: of each turn, those its message named and
    those it asked for (``pins.skills.named`` and ``pins.skills.asked`` in its
    execution record), then those ``skill.read`` loaded (``skillsLoaded``).
    Those picked for a message (``pins.skills.picked``) were for it alone."""
    names: list[str] = []
    for turn in turns or ():
        execution = turn.get("execution") if isinstance(turn, dict) else None
        if not isinstance(execution, dict):
            continue
        pins = execution.get("pins")
        held = pins.get("skills") if isinstance(pins, dict) else None
        named = held.get("named") if isinstance(held, dict) else None
        asked = held.get("asked") if isinstance(held, dict) else None
        loaded = execution.get("skillsLoaded")
        for name in (*(named if isinstance(named, list) else ()), *(asked if isinstance(asked, list) else ()),
                     *(loaded if isinstance(loaded, list) else ())):
            if isinstance(name, str) and name not in names:
                names.append(name)
    return names


def grants(granted: Iterable[str], run: RunSkills) -> list[str]:
    """*granted* with ``skill.read`` exactly when *run* lists skills: a run
    loads from its catalog, and a run with none holds no such tool, whatever
    its manifest asks for."""
    others = [tool_id for tool_id in granted if tool_id != TOOL]
    return [*others, TOOL] if run.catalog else others


# --- What a run reads of them ---------------------------------------------------------


def listing(skills: Iterable[skill_format.Skill]) -> str:
    """*skills* as a model reads a list of them: ``<available_skills>``, with
    each one's name and description."""
    entries = "\n".join(
        f"  <skill>\n    <name>{escape(skill.name)}</name>\n"
        f"    <description>{escape(skill.description)}</description>\n  </skill>"
        for skill in skills
    )
    return f"<available_skills>\n{entries}\n</available_skills>"


def catalog_text(run: RunSkills) -> str | None:
    """The catalog a chat run's system turn lists: the guide's instruction,
    or the one that follows a pick that answered (:data:`PICKED_SECTION`),
    then its skills (:func:`listing`). None for a run that lists none."""
    if not run.catalog:
        return None
    instruction = agent_text.section(builtin.FRAMES_FILE, PICKED_SECTION if run.pick_answered else CATALOG_SECTION)
    return f"{instruction}\n\n{listing(run.catalog)}"


def text_of(skill: skill_format.Skill) -> str:
    """*skill*'s body as an agent reads it, without its final line breaks: a
    skill Curio ships rendered, its markers filled (``agent_text.skill_text``),
    and any other, a package's, as written."""
    if skill_format.is_shipped(skill):
        return agent_text.skill_text(skill.name)
    return skill.body.rstrip("\n")


def content(skill: skill_format.Skill, *, readable: bool) -> str:
    """*skill* as a run holds it: its body as an agent reads it
    (:func:`text_of`), its frontmatter left out, wrapped as
    ``<skill_content name="...">``. A run that can read the skill's files
    (*readable*) also gets their list, ``<skill_resources>``, without their
    text."""
    parts = [f"<skill_content name={quoteattr(skill.name)}>", text_of(skill)]
    if readable and skill.files:
        files = "\n".join(f"  <file>{escape(path)}</file>" for path in skill.files)
        parts += ["", agent_text.section(builtin.FRAMES_FILE, FILES_SECTION),
                  f"<skill_resources>\n{files}\n</skill_resources>"]
    parts.append("</skill_content>")
    return "\n".join(parts)


def skills_text(run: RunSkills) -> str | None:
    """The skills a run's system turn holds
    (:meth:`RunSkills.in_its_system_turn`), each wrapped (:func:`content`).
    None when it holds none."""
    held = run.in_its_system_turn()
    if not held:
        return None
    return "\n\n".join(content(skill, readable=bool(run.catalog)) for skill in held)


def read(run: RunSkills, params) -> tuple[str, str]:
    """``skill.read``: ``(status, text)``. The skill ``name`` names, one of
    the run's catalog, wrapped as :func:`content` gives it, or one of its
    files when ``path`` names one. A skill or file the conversation holds
    already is answered with a line that says so instead of its text, and
    what is loaded is recorded on *run* once its text is read: a read that
    raises records nothing, so its retry reads it. A name the catalog does
    not list, or a path the skill holds no file at, is refused
    (``refused``)."""
    params = params if isinstance(params, dict) else {}
    listed = {skill.name: skill for skill in run.catalog}
    name = params.get("name")
    if not isinstance(name, str) or name not in listed:
        return "refused", agent_text.message("skills.not-listed", name=repr(name), names=", ".join(listed))
    skill = listed[name]
    path = params.get("path")
    if path is None or path == "":
        if run.holds(name):
            return "ok", agent_text.message("skills.already-loaded", name=name)
        text = content(skill, readable=True)
        run.take_in(name)
        return "ok", text
    if not isinstance(path, str) or path not in skill.files:
        return "refused", agent_text.message(
            "skills.no-such-file", name=name, path=repr(path), files=", ".join(skill.files) or "none",
        )
    if (name, path) in run.files_read:
        return "ok", agent_text.message("skills.file-already-read", name=name, path=path)
    text = tools._truncate((skill.folder / path).read_text(encoding="utf-8", errors="replace").rstrip("\n"))
    run.take_in(name, path)
    return "ok", f"<skill_file name={quoteattr(name)} path={quoteattr(path)}>\n{text}\n</skill_file>"
