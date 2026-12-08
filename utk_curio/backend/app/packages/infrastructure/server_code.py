"""Whether this Curio runs a package's server code: the handlers of a
package's backend part, and the workers that compile and preview a draft.

Where node code runs confined as an execution account
(``exec_folders.confined_uid``), as on a hosted Curio, it runs none: no
worker starts (``workspace.run_worker``), and a package with a backend part
is refused, saying why, at every install, at Apply, in an agent's draft, at
a handler's call and at a publish to the shared catalog. Anywhere else, a
launch on a person's own computer among them, a package's server code runs.
"""

from __future__ import annotations

from collections.abc import Mapping

from utk_curio.sandbox.isolation import exec_folders

#: What a worker refused here says.
NOT_HERE = "This Curio does not run a package's server code."

#: What a package with a backend part refused here says.
REFUSAL = NOT_HERE + " A package with a backend part can be used in Curio on your own computer."


def runs_here() -> bool:
    """Whether this Curio runs a package's server code: False where node code
    runs confined as an execution account, True anywhere else."""
    return exec_folders.confined_uid() is None


def refusal_for(manifest) -> str | None:
    """:data:`REFUSAL` when *manifest* declares a backend part and this Curio
    runs no package's server code (:func:`runs_here`), else None. *manifest*
    is a loaded manifest or a draft's, as written; a draft whose ``backend``
    is there at all declares one."""
    backend = manifest.get("backend") if isinstance(manifest, Mapping) else manifest.backend
    return REFUSAL if backend is not None and not runs_here() else None
