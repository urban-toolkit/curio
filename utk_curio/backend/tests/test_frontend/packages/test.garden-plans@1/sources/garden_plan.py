"""The plan of a garden, and the days to sow it, each from one document."""

from datetime import date, timedelta

import pandas as pd

__all__ = ["plan", "sowing_days"]

#: What each crop cannot stand beside.
APART = {"Beans": ("Onions",), "Onions": ("Beans",)}
DAYS_AFTER_FROST = {"Carrots": 7, "Peas": -21, "Radishes": 0}


class DoesNotGrow(ValueError):
    """A plan that no garden can have."""


def plan(document):
    """Each bed's plants, from the plan of a garden.

    One row for each bed: its crop, the bed beside it, its rows and how many
    plants they take at the plan's spacing.
    """
    beds = {bed["name"]: bed for bed in document["beds"]}
    for bed in document["beds"]:
        beside = bed.get("beside")
        if beside is None:
            continue
        if beside not in beds:
            raise DoesNotGrow(f"{bed['name']}: there is no bed {beside}")
        if beds[beside]["crop"] in APART.get(bed["crop"], ()):
            raise DoesNotGrow(f"{bed['name']}: {bed['crop']} do not grow beside {beds[beside]['crop']}. "
                              "They grow beside Maize or Squash")
    spacing = document.get("spacing", 25)
    plots = pd.DataFrame(document.get("plots", [{"name": name, "length": 4} for name in beds])).set_index("name")
    rows = pd.DataFrame([
        {"bed": name, "crop": bed["crop"], "beside": bed.get("beside"), "rows": bed.get("rows", 2),
         "plants": bed.get("rows", 2) * int(plots.loc[name, "length"] * 100 / spacing), "season": document["season"]}
        for name, bed in beds.items()
    ])
    print(f"{len(rows)} beds planned for {document['season']}: {', '.join(rows['bed'])}.")
    return rows


def sowing_days(document):
    """The first day to sow each crop."""
    frost = date.fromisoformat(document.get("frostEnds", "2027-04-15"))
    return pd.DataFrame([{"crop": crop, "sow": str(frost + timedelta(days=DAYS_AFTER_FROST[crop]))}
                         for crop in document["crops"]])
