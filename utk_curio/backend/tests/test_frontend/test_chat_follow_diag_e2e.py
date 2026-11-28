"""DIAGNOSTIC ONLY (tmp/chat-follow-diag, never merged): the handoff e2e's
flow up to its follow-down check, with every decision of the transcript's
follow hook and what the page did around it recorded, then failed on purpose
so the record lands in the run's JUnit file.

``forced`` adds a layout read right after every change to the chat panel, as
a check of what is on screen can make at any moment between two frames.
"""
from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .utils import (
    api_json,
    dismiss_toasts,
    open_plan_more,
    require_owner_view,
    require_project_page,
    require_user_auth,
    script_agent_replies,
    stub_db_login,
    use_scripted_llm,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

DFB_COORD = "agent.curio.dataflow-builder@1"
DFB_NAME = "Dataflow Builder"
LOADER_TITLE = "Load pedestrians"
DATASET = "data.curio.example-pedestrians-by-hour"
PLAN = {
    "goal": "count pedestrians by hour",
    "nodes": [{
        "ref": "load", "nodeType": "curio.builtin/data-loading", "title": LOADER_TITLE,
        "intent": "load the pedestrians counted per hour on four streets",
    }],
    "edges": [],
}
PLAN_REPLY = "One loader for the counts.\n```curio.v1\n" + json.dumps({"dataflowPlan": PLAN}) + "\n```"
TITLE = "Pedestrians by hour"
DECLINE = "No source names the pedestrian counts yet: a dataset of them must be picked first"
CANDIDATES = json.dumps({"datasetCandidates": {"lanes": {
    "external": [],
    "catalog": [{
        "name": "Example table: pedestrians per hour", "sourceType": "catalog", "datasetId": DATASET,
        "fit": {"score": 95, "rationale": "the hourly counts the goal asks for"},
    }],
}}})
LOADER = f'import pandas as pd\nreturn pd.read_csv(curio_data_path("{DATASET}"))'
BUILD_S = 240.0

#: Recorded from the page's start: the agents' requests (and the build's
#: stream, event by event, to its end) and the room's agent words.
_INIT_JS = r"""
(() => {
  const log = (window.__curioPageLog = []);
  const now = () => Math.round(performance.now() * 10) / 10;
  window.__curioPageNote = (kind, extra) => log.push(Object.assign({ t: now(), kind }, extra || {}));
  const short = (u) => String(u).replace(/^https?:\/\/[^/]+/, "").replace(/[0-9a-f]{8}-[0-9a-f-]{27}/g, "<df>").replace(/[0-9a-f]{32}/g, "<att>");
  const origFetch = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const url = typeof input === "string" ? input : (input && input.url) || String(input);
    const watched = /\/api\/agents\//.test(url);
    const method = (init && init.method) || "GET";
    if (watched) window.__curioPageNote("fetch>", { what: method + " " + short(url) });
    const res = await origFetch(input, init);
    if (!watched) return res;
    window.__curioPageNote("fetch<", { what: method + " " + short(url), status: res.status });
    if (/\/simulate$/.test(url) && res.body) {
      const dec = new TextDecoder();
      const ts = new TransformStream({
        transform(chunk, ctl) {
          const text = dec.decode(chunk, { stream: true });
          const names = Array.from(text.matchAll(/event: *([\w-]+)/g)).map((m) => m[1]);
          if (names.length) window.__curioPageNote("sse", { names: names.join(",") });
          ctl.enqueue(chunk);
        },
        flush() { window.__curioPageNote("sse-end", {}); },
      });
      return new Response(res.body.pipeThrough(ts), { status: res.status, statusText: res.statusText, headers: res.headers });
    }
    return res;
  };
  const OrigWS = window.WebSocket;
  window.WebSocket = new Proxy(OrigWS, {
    construct(target, args) {
      const ws = new target(...args);
      ws.addEventListener("message", (e) => {
        if (typeof e.data === "string" && /agent_|chat_changed|attachments_changed/.test(e.data)) {
          window.__curioPageNote("ws", { data: e.data.slice(0, 140) });
        }
      });
      return ws;
    },
  });
})();
"""

#: Started on the open chat right before Build & validate plan: each change
#: to the panel (what and where), and the frame after it with where the
#: transcript, the plan line and the card stood.
_WATCH_JS = r"""
(forced) => {
  window.__curioFollowLog = [];
  window.__curioPageLog.length = 0;
  const panel = document.querySelector('[role="dialog"][aria-label^="Chat with Dataflow Builder"]');
  const note = window.__curioPageNote;
  const geo = () => {
    const t = window.__curioTranscript;
    const plan = panel.querySelector('[role="group"][aria-label="Dataflow Builder"]');
    const card = t && t.querySelector('[role="group"][aria-label="Sources for Load pedestrians"]');
    const use = card && Array.from(card.querySelectorAll("button")).find((b) => b.textContent.trim() === "Use this source");
    const pill = panel.querySelector('button[aria-label^="Jump to "]');
    return {
      top: t ? Math.round(t.scrollTop) : null, sh: t ? t.scrollHeight : null, ch: t ? t.clientHeight : null,
      plan: plan ? Math.round(plan.getBoundingClientRect().height) : null,
      card: card ? Math.round(card.getBoundingClientRect().height) + (use ? ":live" : /Closed/.test(card.textContent) ? ":closed" : ":other") : null,
      kids: t ? t.children.length : null,
      pill: Boolean(pill),
    };
  };
  const describe = (n) => {
    if (!n) return "";
    if (n.nodeType === 3) return "#t" + JSON.stringify((n.textContent || "").slice(0, 36));
    if (n.nodeType !== 1) return "#" + n.nodeType;
    const role = n.getAttribute("role"), label = n.getAttribute("aria-label");
    return n.tagName.toLowerCase() + (role ? "[" + role + "]" : "") + (label ? "{" + label.slice(0, 40) + "}" : "")
      + JSON.stringify((n.textContent || "").slice(0, 36));
  };
  const region = (n) => {
    const el = n.nodeType === 1 ? n : n.parentElement;
    const t = window.__curioTranscript;
    if (!el) return "?";
    if (t && t.contains(el)) return "T";
    if (el.closest('[role="group"][aria-label="Dataflow Builder"]')) return "P";
    if (el.closest("nav")) return "R";
    return "X";
  };
  let framePending = false;
  const mo = new MutationObserver((records) => {
    const parts = [];
    for (const r of records.slice(0, 10)) {
      const where = region(r.target);
      if (r.type === "childList") {
        const add = Array.from(r.addedNodes).slice(0, 2).map(describe).join("|");
        const rem = Array.from(r.removedNodes).slice(0, 2).map(describe).join("|");
        parts.push(where + " " + (add ? "+" + add : "") + (rem ? " -" + rem : ""));
      } else if (r.type === "characterData") {
        parts.push(where + " ~" + describe(r.target));
      } else {
        parts.push(where + " @" + r.attributeName + " " + describe(r.target).slice(0, 50));
      }
    }
    note("mut", Object.assign({ n: records.length, d: parts }, forced ? { forced: geo() } : {}));
    if (!framePending) {
      framePending = true;
      requestAnimationFrame(() => {
        framePending = false;
        note("frame", geo());
      });
    }
  });
  mo.observe(panel, { subtree: true, childList: true, characterData: true, attributes: true,
                      attributeFilter: ["disabled", "aria-label", "aria-expanded", "aria-hidden"] });
  note("watch", geo());
}
"""


def _record(page) -> str:
    data = page.evaluate("() => ({ follow: window.__curioFollowLog || [], page: window.__curioPageLog || [] })")
    rows = [("F", e) for e in data["follow"]] + [("P", e) for e in data["page"]]
    rows.sort(key=lambda r: r[1].get("t", 0))
    lines = []
    for source, entry in rows:
        t = entry.pop("t", 0)
        kind = entry.pop("kind", "")
        lines.append(f"{t:10.1f} {source} {kind:10s} {json.dumps(entry, separators=(',', ':'))}")
    return "\n".join(lines)


@pytest.mark.parametrize("fix", ["main", "anchor", "full"])
@pytest.mark.parametrize("attempt", [1, 2, 3, 4])
def test_chat_follow_diag(app_frontend: "FrontendPage", current_server: str, page, fix: str, attempt: int):
    forced = True
    require_project_page()
    require_user_auth()
    page.emulate_media(reduced_motion="reduce")
    page.add_init_script(f"window.__curioFollowFix = {json.dumps(fix)};")
    page.add_init_script(_INIT_JS)
    login = stub_db_login(
        page, frontend_url=app_frontend.base_url, backend_url=current_server,
        username=f"chat_follow_diag_{fix}_{attempt}", name="Handoff Owner", project_name="Pedestrians",
        project_spec={"dataflow": {
            "name": "Pedestrians", "task": "", "timestamp": 1789193389280, "provenance_id": "Pedestrians",
            "nodes": [], "edges": [],
        }},
    )
    token, project_id = login["token"], login["project"]["id"]
    use_scripted_llm(current_server, token)
    api_json(f"{current_server}/api/dataflows/{project_id}/datasets/install", token, method="POST",
             payload={"datasetId": DATASET})
    agents = f"{current_server}/api/agents/projects/{project_id}"
    api_json(f"{agents}/install", token, method="POST", payload={"coord": DFB_COORD})
    api_json(f"{agents}/attachments", token, method="POST",
             payload={"coord": DFB_COORD, "target": {"kind": "canvas"}})
    script_agent_replies(current_server, PLAN_REPLY, TITLE, DECLINE, CANDIDATES, LOADER, dataflow=project_id)

    page.goto(f"{app_frontend.base_url}/dataflow/{project_id}", timeout=120000)
    page.wait_for_url(f"**/dataflow/{project_id}", timeout=20000)
    require_owner_view(page)
    opener = page.get_by_role("button", name=re.compile(rf"^Open chat with {re.escape(DFB_NAME)}")).first
    expect(opener).to_be_visible(timeout=45000)
    opener.click()
    panel = page.get_by_role("dialog", name=re.compile(rf"^Chat with {re.escape(DFB_NAME)}"))
    expect(panel).to_be_visible(timeout=20000)
    panel.get_by_role("textbox", name=re.compile(r"^Message ")).fill("Count the pedestrians by hour.")
    panel.get_by_role("button", name="Send", exact=True).click()
    expect(panel.get_by_role("group", name=re.compile(r"^Change: Plan")).first).to_be_visible(timeout=90000)
    expect(panel).to_have_attribute("aria-label", re.compile(re.escape(TITLE)), timeout=30000)

    open_plan_more(panel)
    page.evaluate(_WATCH_JS, forced)
    panel.get_by_role("button", name="Build & validate plan", exact=True).click()
    card = panel.get_by_role("group", name=f"Sources for {LOADER_TITLE}")
    expect(card).to_be_visible(timeout=BUILD_S * 1000)
    expect(panel.get_by_text(
        f"{LOADER_TITLE} needs a source. Its Dataset Finder found 1 candidate: pick one with Use this source.",
        exact=True,
    )).to_have_count(1)
    expect(panel.get_by_role("button", name="Resume", exact=True)).to_be_visible(timeout=60000)
    expect(card.get_by_role("button", name="Use this source", exact=True)).to_be_disabled()
    rail = panel.get_by_role("navigation", name="Agents on this dataflow")
    expect(rail.get_by_role("button", name=f"Dataset Finder on {LOADER_TITLE}, waits for you")).to_be_visible(
        timeout=30000)
    badge = page.get_by_role("button", name="Open chat with Dataset Finder, waits for you", exact=True)
    expect(badge).to_have_count(1, timeout=30000)
    dismiss_toasts(page)
    in_view = True
    try:
        expect(card.get_by_role("button", name="Use this source", exact=True)).to_be_in_viewport(timeout=10000)
    except AssertionError:
        in_view = False
    pill = panel.get_by_role("button", name=re.compile(r"^Jump to ")).count()
    record = _record(page)
    pytest.fail(f"DIAG fix={fix} attempt={attempt} in_view={in_view} pill={pill}\n{record}", pytrace=False)
