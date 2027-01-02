"""Whether WRF can lay the levels of a run, from the ground to the top of its air.

Its program ``real.exe`` lays them by a rule of its own (``levels``, in
``dyn_em/module_initialize_real.F``): the lowest is 50 m thick, each further one
thicker by a factor, and the rest of the way is shared out evenly. It stops when
they end below the top, or when those of the even part are too thick. Its older
rule, ``auto_levels_opt`` 1, is left to it.
"""
from __future__ import annotations

import math

__all__: list[str] = []

#: The most levels of a document (``grammars/wrf-ensemble.schema.json``).
MOST = 150
#: The settings of ``domains`` that say how the levels are laid.
LAID_BY = {"eta_levels", "auto_levels_opt", "p_top_requested", "max_dz", "dzbot", "dzstretch_s", "dzstretch_u"}


def reaches(levels: int, settings: dict) -> bool:
    """Whether *levels* come to the top of the air, none of them too thick. What *settings* leave out has WRF's own value."""
    pressure, thickest = settings.get("p_top_requested", 5000), settings.get("max_dz", 1000)
    if not (pressure > 0 and thickest > 0):
        return False
    layers, top = levels - 1, 287.0 * 290.0 / 9.81 * math.log(1e5 / pressure)
    thick, near, far = settings.get("dzbot", 50), settings.get("dzstretch_s", 1.3), settings.get("dzstretch_u", 1.1)
    height, laid = thick, 1
    while laid < layers:
        thick *= far + (near - far) * max(1 - thick / (thickest / 2), 0)
        if (top - height) / (layers - laid) < thick:
            return (top - height) / (layers - laid) <= 1.5 * thickest
        height, laid = height + thick, laid + 1
    return False


def problems_of_levels(levels: int, settings: dict) -> list[str]:
    """Why ``real.exe`` would stop at *levels* with the *settings* of ``domains``."""
    if "eta_levels" in settings:
        own = settings["eta_levels"] if isinstance(settings["eta_levels"], list) else [settings["eta_levels"]]
        # One list for all the domains, or one after the other where each has its own (vert_refine_method).
        lists = [own[at:at + levels] for at in range(0, len(own), levels)]
        if all(len(one) == levels and one[0] == 1 and one[-1] == 0 and all(a > b for a, b in zip(one, one[1:])) for one in lists):
            return []
        return [f"namelist: eta_levels takes a number for each of the {levels} levels, from 1 at the ground down to 0 at the top"]
    if settings.get("auto_levels_opt", 2) != 2 or reaches(levels, settings):
        return []
    fewest = next((more for more in range(levels + 1, MOST + 1) if reaches(more, settings)), None)
    return [f"domains.levels: WRF cannot fill the air up to its top with {levels}. "
            + (f"It takes {fewest} or more" if fewest else f"With these settings of namelist.domains no number up to {MOST} is enough")]
