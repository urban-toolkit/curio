"""Build & validate goes over a plan's data connections only.

Step 7.4 of the agent chat plan, from the review of #1664 (finding 5). An
interaction link carries a selection, often from a chart below back up to a
map, and runs nothing: a node's run reads its upstream through data
connections alone (``run_plan.ancestors``). The build counted the link too:

- its order (``simulation._ordered_plan_refs``, the columns of
  ``plans._plan_depths``) put the chart before the map and the counts it
  draws, so the chart's run found them with no code yet, which the runner's
  strict upstream check refuses (``runner.py``): the build paused on a failure;
- its hold-back of what reads from a loader that waits for its source
  (``simulation._reading_from``) held back a map that reads nothing from it.

Each build here is the transition function driven as a build drives it, each
validation judged as the runner judges it: a node whose data upstream holds a
node not built yet fails, and the first failure pauses the build.
"""
from utk_curio.backend.app.agents.application.proposals import plans as agents_plans
from utk_curio.backend.app.agents.application.solve import simulation


def _plan(refs, data, linked):
    """A landed plan's nodes and connections, as its ledger lists them: the
    *data* connections, then the interaction links *linked*."""
    return {
        "nodes": [{"ref": ref} for ref in refs],
        "edges": [{"from": start, "to": end} for start, end in data]
        + [{"from": start, "to": end, "kind": "interaction"} for start, end in linked],
    }


def _data_upstream(plan, ref):
    """Every node *ref* reads from, however far up, through data connections."""
    above = {}
    for edge in plan["edges"]:
        if edge.get("kind") != "interaction":
            above.setdefault(edge["to"], []).append(edge["from"])
    found, frontier = set(), [ref]
    while frontier:
        for start in above.get(frontier.pop(), []):
            if start not in found:
                found.add(start)
                frontier.append(start)
    return found


def _build(plan, waiting=()):
    """The refs a build validates, in order, until it ends or pauses on a
    failure, with the ref it paused on (None when none failed). A validation
    fails while any node of its data upstream is not built yet."""
    states: dict[str, str] = {}
    validated: list[str] = []
    for _ in range(4 * len(plan["nodes"])):
        action = simulation._next_simulation_action(plan, {}, {"nodeStates": states}, waiting)
        if action is None:
            return validated, None
        ref = action["ref"]
        if action["action"] == "approve":
            states[ref] = "approved"
            continue
        if any(states.get(up) not in ("validated", "approved") for up in _data_upstream(plan, ref)):
            return validated, ref
        validated.append(ref)
        states[ref] = "validated"
    raise AssertionError(f"the build did not end: {validated}")


# The review's plan, its nodes listed as the agent wrote them: a loader, the
# counts per block, a cleaning step, a map and a chart. Data runs load, clean,
# map, counts, chart; the chart's selection goes back up to the map.
LINKED = _plan(
    ["load", "counts", "clean", "map", "chart"],
    data=[("load", "clean"), ("clean", "map"), ("map", "counts"), ("counts", "chart")],
    linked=[("chart", "map")],
)


def test_a_build_goes_down_the_data_connections_and_never_pauses_on_a_node_built_too_early():
    validated, paused_on = _build(LINKED)
    assert (validated, paused_on) == (["load", "clean", "map", "counts", "chart"], None)


def test_a_plans_columns_follow_its_data_connections_so_the_chart_lands_right_of_the_counts():
    depths = agents_plans._plan_depths(LINKED["nodes"], LINKED["edges"])
    assert depths == {"load": 0, "clean": 1, "map": 2, "counts": 3, "chart": 4}


def test_a_loader_waiting_for_its_source_holds_back_only_the_nodes_that_read_from_it():
    # Two loaders: the trees feed the map, the blocks feed the counts, which
    # read the map too; the chart draws the counts and selects on the map.
    plan = _plan(
        ["trees", "blocks", "map", "counts", "chart"],
        data=[("trees", "map"), ("blocks", "counts"), ("map", "counts"), ("counts", "chart")],
        linked=[("chart", "map")],
    )
    # The blocks wait for their source: the counts and the chart read from
    # them and wait too. The map reads only the trees, and goes on.
    validated, paused_on = _build(plan, waiting=("blocks",))
    assert (validated, paused_on) == (["trees", "map"], None)
