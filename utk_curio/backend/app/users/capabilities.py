"""Account capability predicates.

One place to answer "may this account do X?" for rules that turn on WHO the
caller is rather than on what they own. Ownership questions stay with the
resource (``CatalogMutations._assert_is_publisher``); this module answers the
prior question of whether the account may touch shared state at all.

Lives under ``users/`` so datasets, packages and agents can all import it
without the circular-import dance ``packages/services.py`` works around with a
local copy of ``_user_dir_key``.
"""
from __future__ import annotations


def is_shared_guest(user) -> bool:
    """True for the one account every guest sign-in resolves to.

    ``users.services.signin_guest`` always returns the row named by
    ``CURIO_SHARED_GUEST_USERNAME``, so every visitor browsing as a guest is
    literally the same ``User``. Any rule that compares identity therefore
    cannot tell two guests apart -- including ``manifest.publisher ==
    str(user)``, because ``User.__repr__`` yields the same string for all of
    them.
    """
    from utk_curio.backend.config import CURIO_SHARED_GUEST_USERNAME

    return bool(
        user is not None
        and getattr(user, "is_guest", False)
        and getattr(user, "username", None) == CURIO_SHARED_GUEST_USERNAME
    )


def is_curio(user) -> bool:
    """Whether *user* is Curio's own account, which owns the dataflows Curio
    ships (``users.services.ensure_curio_account``): told by its marker, as
    ``repositories.curio_account`` finds it, so an account a person named
    ``curio``, or gave that type, is not it."""
    from utk_curio.backend.app.users.models import CURIO_TYPE

    return bool(
        user is not None and getattr(user, "type", None) == CURIO_TYPE
        and not getattr(user, "password_hash", None) and not getattr(user, "is_guest", False)
    )


def runs_as_curio(user, owner) -> bool:
    """Whether *user*'s runs of a dataflow of *owner*'s are Curio's own: the
    local user's, on a Curio started without ``--deploy``, of one of the
    dataflows Curio ships, whose results they store. On any other Curio its own
    account alone runs them so (``curio examples run``)."""
    from utk_curio.backend import config

    return bool(config.CURIO_NO_AUTH) and is_shared_guest(user) and is_curio(owner)


def is_hosted_guest(user) -> bool:
    """A guest on a Curio started with ``--deploy``, an account every visitor shares.

    The rule the page applies as ``isHostedGuest`` (``useHostedGuest.ts``): a
    guest, with sign-in on. Such a guest saves no dataflow and edits no other
    account's dataflow. Without ``--deploy`` the shared guest is the one local
    user and saves like any account.

    Read at call time so tests and a reloaded config are honoured.
    """
    from utk_curio.backend import config

    return bool(user is not None and getattr(user, "is_guest", False)) and not config.CURIO_NO_AUTH


def can_manage_shared_catalog(user) -> bool:
    """Whether *user* may publish to, or remove from, a shared catalog tree.

    A shared catalog is global: one directory tree every account reads. A write
    there is not scoped to the writer, so it needs an account the platform can
    hold responsible for it. The shared guest is not one -- it is a single row
    shared by every anonymous visitor, so "the publisher" and "some other
    guest" are the same principal and an ownership check cannot separate them
    (#222).

    Note this is NOT a check on the *dataset*: a guest may still import and
    compute datasets in the guest store, and the local guest delete them. A
    hosted guest may not delete one, nor add one to all projects or remove
    one from all projects (:func:`catalog_entry_refusal`): every guest reads
    that store and starts its dataflows from that list. What this withholds
    is reaching into state other accounts can see.

    ``None`` passes. It is the internal/system caller -- the context that
    publishes as ``"Data Catalog"`` rather than as a user -- and it cannot
    arrive from a request, because every dataset route is behind
    ``@require_auth``. Authentication is the route's job; this predicate only
    answers the question authentication cannot: whether a real, distinguishable
    account is behind the call.
    """
    return not is_shared_guest(user)


def install_refusal(user, *, noun: str = "packages") -> str | None:
    """Why *user* may not trigger a pip run here, or ``None`` if they may.

    One rule for every install path. It used to be two: the ``/libraries``
    routes checked the guest rule (#309) and the eight package routes that reach
    the same chokepoint checked nothing at all (#332). The question is the same
    either way, because the interpreter is the same.

    Two parts, in this order, and the order matters:

    1. **No auth means a local run, and a local run always may.** Without
       ``--deploy`` there is no auth, the single local user is signed in as the
       guest, and there is no isolation. One person, one interpreter, their own
       machine: nothing to scope, and nobody to protect them from. Installing
       and removing libraries there is the everyday path.
    2. **A hosted guest may not.** Every anonymous visitor resolves to one
       account, so one visitor's install changes what every other visitor's
       nodes import, and the disk it costs has no owner to account it to.

    There used to be a third: nobody may on a hosted instance that cannot scope
    installs. ``--deploy`` now requires isolated node execution and refuses to
    start without it (``cli/environment.py::_refuse_unisolated_deploy``), so a
    signed-in user's install lands in their own overlay, unless an operator
    sets ``CURIO_ISOLATION=off``, when installs share one interpreter. The flag
    that lifted the rule (``--allow-shared-installs``) went with it.

    ``None`` passes, as it does for :func:`can_manage_shared_catalog`: that is
    the launcher installing every manifest's dependencies at boot, which has no
    request and no user, and refusing it would refuse startup.

    Read at call time so tests and a reloaded config are honoured.
    """
    from utk_curio.backend import config

    if config.CURIO_NO_AUTH:
        return None
    if user is None:
        return None
    if getattr(user, "is_guest", False):
        return (
            f"Installing {noun} is not available for guest users, because every "
            f"guest shares one account. Sign in with an account to install one."
        )

    return None


def settings_refusal(user) -> str | None:
    """Why *user* may not change the account's catalog settings, or ``None``.

    The same two parts as :func:`install_refusal`: a local run always may, and
    a hosted guest may not, because every guest shares one account and one
    visitor's keyword types would become every visitor's.
    """
    from utk_curio.backend import config

    if config.CURIO_NO_AUTH or user is None:
        return None
    if getattr(user, "is_guest", False):
        return (
            "Changing catalog settings is not available for guest users, because "
            "every guest shares one account. Sign in with an account to change them."
        )
    return None


def agent_skills_refusal(user) -> str | None:
    """Why *user* may not add a skill to an agent or remove one, or ``None``.

    The same two parts as :func:`settings_refusal`: a local run always may,
    and a hosted guest may not, because every guest shares one account and
    one visitor's change would reach every visitor's agents.
    """
    from utk_curio.backend import config

    if config.CURIO_NO_AUTH or user is None:
        return None
    if getattr(user, "is_guest", False):
        return (
            "Changing an agent's skills is not available for guest users, because "
            "every guest shares one account. Sign in with an account to change them."
        )
    return None


def catalog_entry_refusal(user, action: str) -> str | None:
    """Why *user* may not *action*, such as "import agents" or "publish
    skills", or ``None``: importing, removing, publishing or unpublishing an
    entry of the Agent or Skill Catalog, an agent or a skill; and deleting a
    dataset, or adding one to all projects or removing one from all projects.

    The same two parts as :func:`settings_refusal`: a local run always may,
    and a hosted guest may not, because every guest shares one account, so
    what one visitor imports or removes would be every visitor's, and what it
    publishes would have no account behind it.
    """
    from utk_curio.backend import config

    if config.CURIO_NO_AUTH or user is None:
        return None
    if getattr(user, "is_guest", False):
        return (
            f"Guests on this Curio cannot {action}, because every guest shares one "
            f"account. Sign in with an account to {action}."
        )
    return None


def run_refusal(user) -> str | None:
    """Why *user* may not start a run of a dataflow on the server (Run All,
    a run of stale nodes), or ``None``.

    Such a run runs the saved dataflow and records its outputs in it, so it
    needs the right to save one. A hosted guest has none: its own runs stay
    in the browser. Its agents' Solve and their runs of a node are not such
    runs: they run the guest's own copy of the dataflow on the server
    (``projects/visitor_copies.py``). Without ``--deploy`` the shared guest
    is the one local user.
    """
    from utk_curio.backend import config

    if user is None or config.CURIO_NO_AUTH:
        return None
    if getattr(user, "is_guest", False):
        return (
            "Guests on this Curio run dataflows in the browser, and their agents run each "
            "guest's own copy on the server. Sign in with an account to run dataflows on the server."
        )
    return None


def llm_config_refusal(user) -> str | None:
    """Why *user* may not change LLM configurations, or ``None``.

    A hosted guest may not: every visitor shares the one guest account, so it
    runs on the guest configuration the operator set. Without ``--deploy`` the
    shared guest is the one local user and owns its configurations, like any
    account.
    """
    from utk_curio.backend import config

    if user is None or config.CURIO_NO_AUTH:
        return None
    if getattr(user, "is_guest", False):
        return (
            "LLM configurations are not available to guests on this Curio, because "
            "every guest shares one account and uses the model its operator set. "
            "Sign in with an account to add your own."
        )
    return None


def token_refusal(user, noun: str) -> str | None:
    """Why *user* may not save a personal token (*noun*, such as "a HuggingFace
    token"), or ``None``.

    A hosted guest may not: every visitor shares the one guest account, so a
    token saved on it would be everyone's. Without ``--deploy`` the shared
    guest is the one local user and saves its tokens like any account.
    """
    from utk_curio.backend import config

    if user is None or config.CURIO_NO_AUTH:
        return None
    if getattr(user, "is_guest", False):
        return (
            f"Guests on this Curio cannot save {noun}, because every guest shares "
            "one account. Sign in with an account to save your own."
        )
    return None


def library_install_refusal(user) -> str | None:
    """Why *user* may not install or remove a library. See :func:`install_refusal`."""
    return install_refusal(user, noun="libraries")


def package_install_refusal(user) -> str | None:
    """Why *user* may not install a package. See :func:`install_refusal`."""
    return install_refusal(user, noun="packages")
