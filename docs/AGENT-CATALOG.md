# Agent Catalog

The Agent Catalog is where Curio's **hookable agents** live: the assistants you attach to a node, a connection, or the whole canvas.

Curio has seven catalogs: the [Node Catalog](NODE-CATALOG.md) holds the nodes you drop on the canvas, the [Data Catalog](DATA-CATALOG.md) the datasets they read, the [Model Catalog](MODEL-CATALOG.md) the models they run, the Agent Catalog the assistants you attach to them, the [Skill Catalog](SKILL-CATALOG.md) the skills those assistants read, the [Discovery Catalog](DISCOVERY-CATALOG.md) the portals, storage, services and models you take datasets and models from, and the [Scenario Catalog](SCENARIO-CATALOG.md) the scenarios saved in your projects.

This guide is in six parts, plus operator notes:

- [1. What is the Agent Catalog?](#1-what-is-the-agent-catalog): agents, the ones that ship, the skills each one holds and how each picks what to run, and the storage layers.
- [2. Surfaces and workflows](#2-surfaces-and-workflows): the three places you manage agents, the action matrix, walkthroughs, and catalog settings.
- [3. Using an agent in a dataflow](#3-using-an-agent-in-a-dataflow): adding, attaching, the difference between the two, and the editors the owner invites.
- [4. LLM configurations](#4-llm-configurations): which model answers, and where it is set.
- [5. Importing, publishing, and sharing](#5-importing-publishing-and-sharing): your own definitions and offering them to everyone, and an agent of your own that holds a skill of your own.
- [6. The manifest](#6-the-manifest): writing your own agent.
- [Operator notes](#operator-notes): Curio's own models and launcher flags.

---

## 1. What is the Agent Catalog?

### Concept

An **agent** in Curio is a small self-contained folder, shaped like a node package, named by its id and the major of its version:

```
<agentId>@<major>     e.g.   agent.curio.researcher@1
                             agent.curio.dataflow-builder@1
```

The folder holds a `manifest.json` (the contract) and the prompt files the manifest references:

```
agent.curio.researcher@1/
  manifest.json
  prompts/researcher_instruction.md
  prompts/researcher_notes_instruction.md
  prompts/research_instruction.md
```

Its manifest also names the preamble Curio shares with every agent, `curio:default_preamble.md`. An exported or added copy of the agent carries it as `prompts/default_preamble.md`.

An agent id is **`agent.`**, its publisher and its name (`agent.curio.researcher`, `agent.acme.heat-risk-summarizer`), as a dataset id is `data.` and its publisher (`data.utk.chicago-boundary`). The manifest's version is a full semver string, and a newer version of the same major replaces the older one in its folder.

### The agents

Agents build with Curio's own nodes, [functions](../skills/node-functions/SKILL.md), catalogs and chips, as you do, and read what you made with them.

An agent uses only what you have: the code it writes reads your Data Catalog's datasets, runs the models you added and uses the keys you saved, calling only the functions and importing only the modules its node gets.

**Nine agents ship with Curio.** Seven of them are the catalog: **Researcher**, **Node Builder**, **Dataset Finder**, **Dataflow Builder**, **Evaluator**, **View Analyst** and **Network Fixer**. Every account has these seven in all its dataflows from the start, the examples and every new dataflow among them. This guide uses four words for what an agent does and knows:

- **In chat:** what you can ask an agent where you dropped it.
- **Tools:** the actions an agent takes during a chat, such as reading the dataflow, searching the web, adding a node or asking to install a package. A change to your dataflow lands at once, as your own edit does, and you can undo it from the chat; an install waits for your review. [Agent tools](AGENT-TOOLS.md) lists every tool of Curio's. On a dataflow that uses a node package, agents also have the tools the package defines ([Tools from packages](AGENT-TOOLS.md#tools-from-packages)).
- **Modes:** what another agent, Solve or the agent itself can ask it to do. A mode runs as a separate call with no tools, on evidence Curio gathers for it, and has its own prompt when it needs one. You never chat with a mode. Each mode's capability id and prompt are listed under [Modes](#modes).
- **Skills:** what tells an agent how to do a specific task, such as writing a Map Editor node's edits. See [Skills](#skills), and the [Skill Catalog](SKILL-CATALOG.md) for every skill.

| Agent | In chat | Tools | Modes (who asks) | Skills |
|---|---|---|---|---|
| **Researcher** | Explains a node or the dataflow, diagnoses errors, helps define what to build, answers web questions as notes, checks facts | Read the dataflow, a node's code and a node's last run; search and read the web; place notes as Note nodes; propose a notes package | Notes from search results (Dataflow Builder); Check a fact (Node Builder, Dataset Finder, Dataflow Builder) | The feature skills, loaded in chat when a task needs one; `reuse-first`, `fact-checking` and `research-notes` from its chat's first message, and each mode is handed its own |
| **Node Builder** | Builds a node, rewrites a node's content, changes a node's settings, suggests nodes for a connection, finds or writes node types | Read the dataflow, a node's code, its last run and its history; search the Data and Model Catalogs; add a node, write a node's content or change its settings; propose a package install or a package draft | Write a node's content (Node Builder, Dataflow Builder, Solve); Recommend packages (Dataflow Builder); Write a package (Node Builder, Researcher, Dataflow Builder) | The feature skills, loaded in chat; `reuse-first` and `data-sources` from its chat's first message; its modes are handed those of what they write and their own |
| **Dataset Finder** | Finds datasets in the Data Catalog and in portals | Search the catalog and portals; propose a download | Find datasets (Node Builder, Dataflow Builder, Solve) | `catalogs` and `data-sources`, loaded in chat; `catalogs` handed to Find datasets |
| **Dataflow Builder** | Plans a whole dataflow a plan at a time, then solves its nodes | Read the dataflow, a node's code, runs and node histories; search the Scenario Catalog; make a plan, add a node, change a node's settings or duplicate a scenario; propose a package draft; read worked examples | None | The feature skills, `reuse-first` and `data-sources`, loaded in chat |
| **Evaluator** | Judges what a node or the dataflow made against its goal by testing it first: it runs each node it judges as it is and at its widgets' ends, with checks on what it makes, and backs each finding with what it tried, checked, read and saw. Advice only: it changes nothing | Read the dataflow, a node's code, its last run and its output; see a chart or map as your tab draws it; see an image a node made; check a node's output; read the dashboard and try its controls; try other values, which runs nodes on the server and keeps nothing | Check generated node content against its goal (Node Builder, Dataflow Builder): Curio first runs the node's own code once, on what its inputs show on your canvas, keeping nothing, while the builder's chat names the node and counts the run's time, and the check judges what it made and the code; a chart's or a map's spec is not run, and is judged against its inputs' columns. Only these two builders hand the check a run: another agent's hand-off gets the node's context alone | `evaluation` from its chat's first message; a chart's or a map's skills, `vega-lite-views` or `autark-views` among them, from the first message of a chat on that node, or on the canvas with its first look at the node or at an image of its output, or read of its output; the other feature skills it names, loaded in chat |
| **View Analyst** | Looks at what the dataflow made: reads outputs, sees charts and maps and selects in them for everyone, and reads, changes and tries the dashboard | Read the dataflow, a node's code, its last run and its output; see a chart or a map as your tab shows it, and select in it; see an image a node made; read the dashboard, change it and try its controls | None | `views` from its chat's first message; a chart's or a map's skills, `vega-lite-views` or `autark-views` among them, from the first message of a chat on that node, or on the canvas with its first look at the node or at an image of its output, read of its output or selection in it; the other feature skills it names, loaded in chat |
| **Network Fixer** | Checks, mends and saves the network of lines a map draws, such as sidewalks, streets or trails: finds where its lines do not join up, selects them for everyone, and fixes them when you ask | Read the dataflow, a node's code, its last run and its output; check a network of lines, and fix or save it; see a chart or a map as your tab shows it, and select in it | None | `views` and `network-fixes` from its chat's first message; a map's skills, `autark-views` among them, from the first message of a chat on that node, or on the canvas with its first look at the node, read of its output or selection in it; the other feature skills it names, loaded in chat |

The other two are helpers. They have modes only, never a chat: they are never listed, added or attached, and a catalog agent asks for their modes without them being added to the dataflow.

| Helper | Modes (who asks) | Skills |
|---|---|---|
| **Dataflow Planner** | Plan a follow-up from a node's run (Node Builder); bind the keywords of a description (Dataset Finder); plan a dataflow's tasks, refresh them, check a plan's coherence and extract a description's keywords (no agent asks for these) | Those of the features the dataflow holds, handed to the modes that read it |
| **Dataflow Reader** | Explain the whole dataflow (Dataflow Builder); suggest its next steps (Dataset Finder, Dataflow Builder) | Those of the dataflow's kinds of node and features |

Each of the nine is a folder in Curio's [`agents/`](../agents/), `agents/<agentId>@1/`, in the format of an agent you import ([The manifest](#6-the-manifest)). Its manifest's `catalog` says whether it is a catalog agent or a helper, and its place in the order the lists of who asks follow.

### Skills

A skill is a folder in the [Agent Skills format](https://agentskills.io/specification), which an agent reads when a task needs it. The [Skill Catalog](SKILL-CATALOG.md) lists every skill you see, Curio's, your own, the published ones and those of node packages, and is where you import, publish and remove your own, and export a skill to use elsewhere. How a call comes to hold a skill, in chat, in a mode or from your message, is in [Using a skill](SKILL-CATALOG.md#3-using-a-skill).

An agent's manifest names its skills ([`skills`](#6-the-manifest)). An agent of yours that names none lists every skill Curio ships but those its preamble holds. Every agent on a dataflow that uses a node package also lists the package's skills, after its own ([Skills from packages](SKILL-CATALOG.md#skills-from-packages)).

**Your changes.** In an agent's details, the **Skills** section lists the core skills first, then the agent's own, then those its chat, a mode of it or a call another agent asks it for always holds. **Add skill** gives the agent one of the skills it does not hold, and **Remove** takes one away. **Restore** brings back the list the agent ships with, Curio's for an agent Curio ships. Each change is yours alone: in every project, from the agent's next run, its chat lists what you added and never what you removed, and its modes are handed them the same way. **Add skill** offers no skill of a node package, which comes and goes with its package. A skill the agent's runs hold whatever its list says has no **Remove**, and its row says why: *Every call* for a core skill, *Always in chat*, *Always for* one of its modes, or *Always when another agent asks*. The Researcher's `reuse-first` is always in its chat, and the Dataset Finder's `catalogs` always in its Find datasets mode. A skill's name opens that skill's details over the agent's. A guest on a hosted Curio sees an agent's skills and changes none.

**Each agent's skills,** as its manifest names them, each skill as the [Skill Catalog](SKILL-CATALOG.md#what-ships-with-curio) describes it:

| Agent | Skills | Its modes are handed |
|---|---|---|
| **Researcher** | `node-functions`, `catalogs`, `widgets`, `selection-chips`, `autark`, `vega-lite-starter`, `autark-starter`, `vega-lite-maps`, `interaction-edges`, `map-edits`, `scenarios`, `dashboards`, `provenance`, `reuse-first`, `fact-checking`, `research-notes` | Notes from search results: `research-notes`. Check a fact: `fact-checking`. Each also those of a node its task names |
| **Node Builder** | `node-functions`, `catalogs`, `widgets`, `selection-chips`, `autark`, `vega-lite-starter`, `autark-starter`, `vega-lite-maps`, `interaction-edges`, `map-edits`, `scenarios`, `dashboards`, `provenance`, `reuse-first`, `data-sources`, `package-contract` | Write a node's content, Solve's included: the node's, and `data-sources`. Write a package: those of node code, `package-contract` and `reuse-first`. Build a node or a dataset's fetch for the Dataset Finder: those of node code, `reuse-first` and `data-sources`. Recommend packages: `reuse-first` |
| **Dataset Finder** | `catalogs`, `data-sources` | Find datasets: `catalogs` |
| **Dataflow Builder** | `node-functions`, `catalogs`, `widgets`, `selection-chips`, `autark`, `vega-lite-starter`, `autark-starter`, `vega-lite-maps`, `interaction-edges`, `map-edits`, `scenarios`, `dashboards`, `provenance`, `reuse-first`, `data-sources` | No modes |
| **Evaluator** | `node-functions`, `catalogs`, `widgets`, `selection-chips`, `autark`, `vega-lite-starter`, `autark-starter`, `vega-lite-maps`, `map-edits`, `images`, `vega-lite-views`, `autark-views`, `evaluation` | Check generated content: those of the node it checks |
| **View Analyst** | `views`, `images`, `dashboards`, `widgets`, `selection-chips`, `interaction-edges`, `vega-lite-starter`, `vega-lite-maps`, `autark`, `vega-lite-views`, `autark-views` | No modes |
| **Network Fixer** | `network-fixes`, `views`, `autark`, `autark-views`, `map-edits`, `interaction-edges`, `selection-chips` | No modes |
| **Dataflow Planner** | `interaction-edges`, `scenarios`, `dashboards` | The modes that read the dataflow: those of the features it holds |
| **Dataflow Reader** | `node-functions`, `catalogs`, `widgets`, `selection-chips`, `autark`, `vega-lite-starter`, `autark-starter`, `vega-lite-maps`, `interaction-edges`, `map-edits`, `scenarios`, `dashboards` | Explain and Suggest next steps: those of the dataflow's kinds of node and features |

### How an agent picks what to run

- Every model call is the shared preamble, the [skills](SKILL-CATALOG.md#3-using-a-skill) the call holds and one instruction, never two instructions combined.
- A message you type goes to the agent's chat instruction, and the model follows its rules: in the same call that answers you, it decides what you asked for and which tools to use.
- A mode runs only when another agent, Solve or the agent itself asks for it, as a separate call with no tools.
- Curio picks the file from what the call is for; the model does not.
- Curio finds the agent for a task by the capability its manifest declares, never by its name or id (see [Capabilities](#capabilities)). An agent of your own that declares what a shipped one does is picked where the shipped one would be, though an agent that asks for one of its own modes runs it itself.

Each agent's prompts, by the key its manifest gives them:

**Researcher**

| Key | File | When it runs |
|---|---|---|
| `system` | [`default_preamble.md`](../agents/agent.curio.builtin@1/default_preamble.md) | every call |
| `instruction` | [`researcher_instruction.md`](../agents/agent.curio.researcher@1/prompts/researcher_instruction.md) | a message you type |
| `research.notes.compose` | [`researcher_notes_instruction.md`](../agents/agent.curio.researcher@1/prompts/researcher_notes_instruction.md) | the Dataflow Builder asks for notes from search results |
| `research.verify` | [`research_instruction.md`](../agents/agent.curio.researcher@1/prompts/research_instruction.md) | another agent asks for a fact to be checked |

**Node Builder**

| Key | File | When it runs |
|---|---|---|
| `system` | [`default_preamble.md`](../agents/agent.curio.builtin@1/default_preamble.md) | every call |
| `instruction` | [`node_build_instruction.md`](../agents/agent.curio.node-builder@1/prompts/node_build_instruction.md) | a message you type |
| `node.content.generate` | [`new_content_prompt.md`](../agents/agent.curio.node-builder@1/prompts/new_content_prompt.md) | someone asks for a node's content |
| `autk-grammar` | [`new_content_autk_prompt.md`](../agents/agent.curio.node-builder@1/prompts/new_content_autk_prompt.md) | the same, for an Autark node |
| `package.recommend` | [`package_recommendation_instruction.md`](../agents/agent.curio.node-builder@1/prompts/package_recommendation_instruction.md) | the Dataflow Builder asks which packages a task needs |
| `package.build`, `package.extend`, `node.kind.author` | [`package_build_instruction.md`](../agents/agent.curio.node-builder@1/prompts/package_build_instruction.md) | someone asks for a package to be written |

**Dataset Finder**

| Key | File | When it runs |
|---|---|---|
| `system` | [`default_preamble.md`](../agents/agent.curio.builtin@1/default_preamble.md) | every call |
| `instruction` | [`discovery_instruction.md`](../agents/agent.curio.dataset-finder@1/prompts/discovery_instruction.md) | a message you type, and another agent or Solve asking for datasets |

**Dataflow Builder**

| Key | File | When it runs |
|---|---|---|
| `system` | [`default_preamble.md`](../agents/agent.curio.builtin@1/default_preamble.md) | every call |
| `instruction` | [`orchestration_instruction.md`](../agents/agent.curio.dataflow-builder@1/prompts/orchestration_instruction.md) | a message you type |

**Evaluator**

| Key | File | When it runs |
|---|---|---|
| `system` | [`default_preamble.md`](../agents/agent.curio.builtin@1/default_preamble.md) | every call |
| `instruction` | [`evaluator_instruction.md`](../agents/agent.curio.generated-content-evaluator@1/prompts/evaluator_instruction.md) | a message you type |
| `content.quality.evaluate` | [`evaluate_generated_content_prompt.md`](../agents/agent.curio.generated-content-evaluator@1/prompts/evaluate_generated_content_prompt.md) | the Node Builder or the Dataflow Builder asks for the code it wrote to be checked |

**View Analyst**

| Key | File | When it runs |
|---|---|---|
| `system` | [`default_preamble.md`](../agents/agent.curio.builtin@1/default_preamble.md) | every call |
| `instruction` | [`view_analyst_instruction.md`](../agents/agent.curio.view-analyst@1/prompts/view_analyst_instruction.md) | a message you type |

**Network Fixer**

| Key | File | When it runs |
|---|---|---|
| `system` | [`default_preamble.md`](../agents/agent.curio.builtin@1/default_preamble.md) | every call |
| `instruction` | [`network_fixer_instruction.md`](../agents/agent.curio.network-fixer@1/prompts/network_fixer_instruction.md) | a message you type |

### Walk-throughs

**Node Builder on a node: "turn this into a bar chart".**

1. Your message goes to the chat: the preamble and `node_build_instruction.md`, with the node, what feeds it, its last run and the Node Builder's tools. The model may read the node first, then asks for its content mode, with the node's id and what you asked for.
2. The content mode runs: the preamble and `new_content_prompt.md`, or the Autark prompt for an Autark node, with no tools. Curio hands it the node, what feeds it and the dataflow's task, and it replies with the node's new content.
3. Curio writes that content into the node, for everyone on the dataflow, and the chat runs again to tell you what changed. The chat shows the change with its **Undo**.

**Node Builder on a connection.**

1. Drop the Node Builder on the connection between two nodes and ask what could go there. The chat runs with `node_build_instruction.md`, told which node's output feeds which node's input, and suggests up to three nodes in prose.
2. Tell it which one you want. The chat adds that node, which you can undo from the chat. You connect the new node on the canvas yourself.

**Node Builder writing a node type: "score the sentiment of each review".**

1. The chat runs with `node_build_instruction.md`. No template on the dataflow does this and no catalog package fits, so the model asks for its package-writing mode, naming the templates it considered and why each falls short. Ask for a package of your own, such as one that holds a node you wrote, and it asks for that mode even when a template already runs the same code.
2. The writing mode runs: the preamble and `package_build_instruction.md`, with no tools. Curio hands it the packages you have and the shape of a draft, and it replies in JSON with a package draft and a justification: the closest existing templates and why each is inadequate.
3. Before building the draft, Curio checks each template it adds: the draft carries the justification, the template's label is not the label of a template the dataflow can use, each new node opens with its code, and that code reads only files and web addresses Curio can ground. A draft that fails a check goes back to the writing mode with what to change.
4. Curio builds the package, and the review card shows the justification first, then the files, dependencies and preview. The package installs, with the nodes the draft asks for, when you apply the card.

**Researcher on a failed node: "why did this node fail?"**

1. The chat runs with `researcher_instruction.md`, the node, its last run and the dataflow on screen. The model reads the node's last run with its read tool.
2. The chat runs again with what it read, and answers with the cause and the fix. It uses no web tools and places no notes.

**Researcher on a web question: "which open datasets give building heights for downtown Chicago?"**

1. The chat runs with `researcher_instruction.md` and searches the web; a further round reads a page it will cite.
2. It answers in prose and places notes as Note nodes: the question in yellow, then each answer in green with its sources. Each note can be undone from the chat.

**Researcher on a fact check: "is the dataset id abcd-1234 real?"**

1. The chat runs with `researcher_instruction.md` and fetches the dataset's address.
2. It answers in the chat, one labeled finding per line: VERIFIED, REPORTED or UNVERIFIED, with what it checked. It places no notes.

**Dataflow Builder asking the Researcher for notes.**

1. You ask the Dataflow Builder a research question. Its chat runs with `orchestration_instruction.md` and asks for the Researcher's notes mode, with your question.
2. Curio runs one web search. The notes mode runs: the preamble and `researcher_notes_instruction.md`, with no tools, given the search results, the notes templates the dataflow can use and the reply shape. It replies in JSON.
3. Curio places the reply's notes, each a change in the Dataflow Builder's chat with its **Undo**, and that chat runs again to state the answer.

### Categories

Every agent declares one **category**, which the browse page's rail counts:

| Category | What the agent acts on |
|---|---|
| `node` | One node: its content, its errors, its output. |
| `canvas` | The whole dataflow: planning, explanation, suggestion. |
| `view` | What the dataflow made: its outputs, its charts and maps, and its dashboard. |
| `data` | Datasets and data shape. |
| `evaluate` | Review, validation, and scoring. The Evaluator ships in it. |
| `package` | Node packages: recommending, resolving and writing them. No card ships in it. |

Each category has its own colour and glyph in the interface, so a card is identifiable at a glance.

### Storage layers

Agent state lives in files under `.curio/` and inside each project's spec; the agents Curio ships are read from its own `agents/` folder. Knowing which layer an action writes is the key to predicting what happens after **Add to project**, **Add to all projects**, **Remove from project**, or attaching an agent:

| Layer | On disk | Written by |
|---|---|---|
| **Shipped agents**, the nine Curio ships | `agents/<agentId>@<major>/` beside `utk_curio/` (`utk_curio/_shipped/agents/` in a pip install), each a `manifest.json` and `prompts/` | Nothing: Curio reads them. Adding one to a project copies it into your definition store. |
| **Shared catalog**, published agents | `.curio/agents-catalog/<agentId>@<major>/` | **Publish** adds one; **Unpublish** removes it. |
| **Definition store**, the agents themselves | `.curio/users/<user-key>/agents/<agentId>@<major>/` (`manifest.json` and `prompts/`) | **Import agent** adds one; adding a built-in or published agent copies it here. |
| **Per-user list**, the agents in all your projects | `.curio/users/<user-key>/imported-agents.json` | Curio adds each catalog agent it ships, once, so every account starts with them. **Add to all projects** and **Import agent** add an entry; **Remove from all projects** drops it, and Curio does not add it back. |
| **Catalog settings**, values you own | `.curio/users/<user-key>/catalog-settings.json` | **Settings** on `/catalog/agents` saves a setting you changed; **Restore default** removes it. See [Catalog settings](#catalog-settings). |
| **Agent skills**, the skills you changed on an agent | `.curio/users/<user-key>/agent-skills.json`, by agent id, so one change covers every version of the agent and every project | **Add skill** and **Remove** in an agent's details change its entry; **Restore** removes it. See [Skills](#skills). |
| **Per-dataflow lockfile**, the agents one dataflow has | `dataflow.agents` in the project's `spec.trill.json` | A new dataflow starts with the agents in your per-user list. **Add to project** and **Remove from project** in the drawer. **Add to all projects** and **Remove from all projects** change every project. |
| **Attachments**, an agent's instances bound to a target | `dataflow.agentAttachments` in the project's `spec.trill.json` | Attaching (dragging an agent onto a node, a connection, or the canvas) creates one. **Detach** deletes it and its transcript, and **Remove from project** deletes every attachment of that agent. |
| **Usage record** | `.curio/users/<user-key>/agents/ledger/<date>.jsonl` | Every run appends to it. It is not editable and not shown in the interface. |

The skills themselves, Curio's, the packages', yours and the published ones, are in the Skill Catalog's [storage layers](SKILL-CATALOG.md#storage-layers).

> [!NOTE]
> **Adding is not attaching.** Adding an agent to a dataflow makes it available
> in that dataflow's palette. Attaching it creates an instance of it bound to
> one node, one connection, or the canvas, with its own chat transcript. One
> added agent can carry many attachments. See
> [part 3](#3-using-an-agent-in-a-dataflow).

---

## 2. Surfaces and workflows

There are three places you work with agents, and as with the Data Catalog they are **not** interchangeable:

- **The `/catalog/agents` page** is the account-level library. Reach it from **Agent Catalog** in the top bar of `/projects` and every catalog page. It lists the built-in agents, every published one, and the ones you imported yourself. Filter by status (**All agents**, **In all projects**) and by category, search, and read an agent's full details. **Add to all projects**, **Publish**, **Unpublish**, **Settings** and **Import agent** live here. You cannot add an agent to just one dataflow from this page: the drawer does that. The skills the agents read are on the [Skill Catalog](SKILL-CATALOG.md) page, **Skill Catalog** beside it in the top bar.
- **The Agent Catalog drawer**, inside the canvas, is the working surface. Open it from the **Agent Catalog** button in the top bar, or from the left Tools panel's **Agent Catalog** dropdown and **Browse Agent Catalog +**. Its tabs are **Browse all** (the default) and **In project**, and everything scoped to the open dataflow happens here, including **Import agent** in its footer.
- **The Agent palette**, the **Agent Catalog** dropdown in the left Tools panel, holds the agents this dataflow has, the seven catalog agents from the start, ready to drag onto a node, a connection, or the canvas. It sits below the **Node Catalog** and **Data Catalog** dropdowns.

**View details**, on any agent card and beside each agent in the palette, opens the agent's details window. Its first four sections are named by the four words defined in [The agents](#the-agents): **In chat**; **Tools**, which lists what the agent reads before what it changes and what it proposes to install, then which tools of a package it also has on a dataflow that uses one; **Modes (who asks)**, each mode with the agents, or Solve, that ask for it, and the mode's capability ids beneath it; and **Skills**, the core skills first, then its own and those its chat, a mode of it or a call another agent asks it for always holds, with **Add skill**, **Remove** and **Restore** (see [Skills](#skills)); a skill's name opens the skill's details over the agent's. **Agent info** gives its identifier, version, category, publisher, what it attaches to and the model it runs on. **Prompts** shows each prompt file, labeled by when it runs: every call, a message you type, or the mode that reads it. **Requires** names the agents it cannot work without, and **Export** saves the agent as one file.

### Action matrix

| Action | Where | What it changes | What you see |
|---|---|---|---|
| **Add to project** | Drawer | This dataflow's lockfile, plus any agent it requires | The agent appears in this dataflow's **Agent Catalog** palette, ready to drag. |
| **Remove from project** | Drawer | This dataflow's lockfile and that agent's attachments | It leaves this dataflow's palette, and its attachments and their transcripts are deleted; the definition is **kept**. Refused while another added agent requires it. |
| **Add to all projects** | `/catalog/agents`, in the right-hand drawer or the right-click menu | Your per-user list and every project's lockfile | The agent is added to every dataflow you have, and new projects start with it. |
| **Remove from all projects** | `/catalog/agents`, in the right-hand drawer or the right-click menu | Your per-user list, every project's lockfile, and the agent's attachments | The agent leaves every dataflow, its attachments and their transcripts deleted, and new projects start without it; Curio does not add it back. The definition stays on disk. While another agent requires it in one of your dataflows, nothing is removed: the agent stays in all your projects, and the message names those dataflows and the agents that require it. |
| **Import agent** | Drawer footer, or the `/catalog/agents` header | Definition store and your per-user list | Your own `manifest.json` and prompt files are registered as a definition. It is not added to your existing dataflows and not published. |
| **Publish** | `/catalog/agents` drawer, for your own imports only | Shared catalog | Every user on this install can browse the agent. |
| **Unpublish** | `/catalog/agents` drawer | Shared catalog | It leaves the shared catalog. Other users who added it keep their copy. |
| **Attach** | Drag a palette row onto a node, a connection, or the canvas | Attachments | An instance with its own chat panel. The agent must be added first. |
| **Detach** | The attachment's own control | Attachments | The instance and its transcript are deleted. The agent stays added. |
| **Add skill** | An agent's details | Your agent skills | The agent's runs hold the skill in every project, from its next run: its chat lists it, and its modes are handed it when their task needs it. |
| **Remove** (a skill) | An agent's details | Your agent skills | The agent's runs go without the skill in every project, and a conversation that loaded it stops holding it. Not offered for the core skills, or a skill the agent's chat instruction, a mode or a call another agent asks for names as its own. |
| **Restore** (skills) | An agent's details | Your agent skills | The agent holds the skills it ships with again. |

Nothing in this table deletes an agent definition from disk. A skill's own actions, **Import skill**, **Export**, **Publish**, **Unpublish** and **Remove from your skills**, are in the Skill Catalog's [action matrix](SKILL-CATALOG.md#action-matrix).

### Workflows

**I want to use an agent in my dataflow.** Open the dataflow: the seven catalog agents are in the left Tools panel's **Agent Catalog** dropdown. Drag one onto a node, a connection, or empty canvas to attach it, then click its badge (or its avatar in the dock) to open its chat panel. For an agent the dataflow does not have, such as one you removed or imported, click **Agent Catalog** in the top bar, find the agent and click **Add to project**; it then appears in the dropdown.

**I want an agent in all my projects, present and future.** On `/catalog/agents`, click the agent's card and then **Add to all projects** in the drawer. It is added to every dataflow you have, and every project you create from then on starts with it.

**I want an agent out of all my projects.** On `/catalog/agents`, click the agent's card and then **Remove from all projects** in the drawer. It leaves every dataflow you have, every project you create from then on starts without it, and Curio does not add it back.

**I want to browse without opening a dataflow.** Go to `/projects` and pick **Agent Catalog** in the top bar. Filter by status or category in the left rail, and click **View details** on a card to read everything about it.

**I want to write my own agent.** Author a `manifest.json` and its prompt files ([part 6](#6-the-manifest)), then use **Import agent** in the drawer's footer. It is listed on `/catalog/agents` beside the built-in and published agents, where **Publish** offers it to everyone on the install. Adding it to a dataflow and publishing it are separate actions.

**I want an agent to use a skill it does not have.** On `/catalog/agents`, click **View details** on the agent, then **Add skill** in its **Skills** section and pick the skill. The agent's next chat lists it, in every project. **Remove** takes a skill away, and **Restore** brings back the agent's own list.

**I want an agent to use a skill for one message.** In its chat, type `/` at the start of the message and pick the skill, then write the rest: `/map-edits remove the two tallest towers`. The line under the reply names the skills its run used.

To read what a skill says, or to import one written for another tool, see the Skill Catalog's [workflows](SKILL-CATALOG.md#workflows).

### Catalog settings

Some values agents work with are yours to decide. They are **catalog settings**: open **Settings** on the `/catalog/agents` page to edit them. They belong to your account, so one edit applies in every project.

| Setting | What it holds | Read by |
|---|---|---|
| **Keyword types** | The types a keyword in a dataflow's description can take, each with a description and examples. | The Dataflow Planner, when it extracts the keywords of a description, binds them to nodes and edges, and refreshes a dataflow's task. |

Each setting lists the agents that read it. **Restore default** returns a setting to the value Curio ships, and only settings you changed are stored. A guest on a hosted instance can read the settings but not change them.

---

## 3. Using an agent in a dataflow

**Adding** an agent makes it available in the dataflow's palette. Nothing runs yet.

**Attaching** it creates an instance bound to a target:

| Target kind | Bound to | Reached by | Shown as |
|---|---|---|---|
| `node` | One node on the canvas | Dragging a palette row onto that node. | A badge under the node. |
| `connection` | One edge between two nodes | Dragging a palette row onto that edge. | A badge at the connection's midpoint, **and** an avatar in the dock. |
| `canvas` | The whole dataflow | Dragging a palette row onto empty canvas. | An avatar in the dock. |

While you drag a palette row across the canvas, the connection that would receive the drop is highlighted. A node under the pointer wins over any edge routed beneath it.

A connection agent is listed in **both** places. The badge says *which* connection the agent is about; the dock is the roster, always reachable. Detaching works from either.

An agent that waits for you has a dot on its badge and on its avatar in the dock, and its name and tooltip say which wait it is: *waits for you to pick a source* while a data-loading node's source waits for your pick, its Dataset Finder and every agent whose chat holds the card of that node's candidates, and *waits for you to ask for another search or add a dataset* while the node's Dataset Finder found no usable source, that Finder and every chat that asked it. The dot goes once the node waits for nothing of yours: a pick it can load from, a dataset added to the dataflow after a search found nothing, a skip, the node's removal or its Finder taken off. A portal file you pick keeps the dot until you import it.

An agent's chat opens on the window's right, under the top bar. Down its left side, the **agents rail** lists every agent on the dataflow in the order they were attached: each one's glyph in its category's color, its name, and under it what it is attached to. Hovering an entry names its conversation, as the agent's badge does (*Node Builder: Heat colors* once the conversation has a title), and what it is attached to. Two of one agent on one place whose conversations read the same are numbered, *Dataset Finder (1)* and *Dataset Finder (2)*. The open chat's agent is marked, an agent at work has a dot, and an agent that waits for you has a dot of its own, its name and tooltip saying which wait it is, as its badge does; a click opens that agent's chat. An agent attached three times or more, such as a Node Builder on each node of a plan, is one entry with their count, which shows each dot when any of its nodes has it, lists its nodes and marks the ones at work and the ones that wait for you; a click on one opens that node's chat. The chat's header is one row: the agent's glyph, the conversation's title, what the agent is attached to (*on the canvas*, *on* a node's name, or *from* one node *to* another for a connection, its ids on the tooltip), **More** and **Close**. The title is the agent's name, then the agent's name and the conversation's title, as *Node Builder: Heat colors*: Curio titles a conversation from your first message, and **Rename conversation** changes it. **More** holds **Rename conversation**, **Edit initial intent**, **Show run details**, **Clear conversation** and **Tokens used**, what the conversation used as the provider reported it, which pulses while a reply runs. **Show run details** is your own setting, kept in this browser for every chat: under each reply, the skills its run used, its time and tokens, and the tools it called; the cards of a run's trace, such as a task handed to another agent and the rounds of a node's Solve; and the tool behind each failed call. Escape closes **More** or a group's list, and the next Escape closes the chat.

Every agent's chat shows the dataflow's **Goal** under its header: what the dataflow is for, which the agents on it read. Write or change it there; Enter or **Save** keeps it, and Escape or **Cancel** leaves it as it was. Nothing written there is sent as a message. The goal is saved with the dataflow, and every agent's chat shows the same one. When the goal is empty, a plan the Dataflow Builder lands fills it with the plan's goal, and the plan's **Undo** takes it back while it still reads the plan's goal ([Solve](#solve)).

While an agent works on the dataflow, it is in the dataflow's room as one more participant, as people are (see [COLLABORATION.md](COLLABORATION.md)): from the moment a chat message, a task another agent hands it, a **Solve** or **Build & validate** starts it, until just before its reply ends. Before it writes a node's code, spec, widgets or settings, it waits while someone other than whoever asked it is editing that node, then holds the node while it writes and a second after, and every tab shows the node's code meanwhile. Every tab's dock has a chip for it, with its glyph in its category's color and a dot while it works, the tab of whoever asked it included, and a node agent's too, whose badge stays under its node. Hover the chip for who asked the agent, the nodes it is writing and the skills it is using: *Node Builder (asked by Ana), editing Map Editor, using map-edits*. A canvas or connection agent at work keeps its one chip in the dock, which shows the same and still opens its chat. Clicking an agent's chip opens its chat; on a watcher's canvas, it moves the view to the node the agent is writing. The dock's **Activity** list says when the agent joined and who asked it, and what it did as it left: *Dataflow Builder left: added 3 nodes and 2 connections*.

Not every agent accepts every target: an agent declares which kinds it works with. A `canvas` agent dropped on a node is refused. Of the seven catalog agents, the Node Builder is the one that accepts a connection.

With every message, the Researcher, the Dataflow Builder, the Evaluator, the View Analyst, the Network Fixer and a Node Builder on the canvas or on a connection read the dataflow as it is now, changes nobody saved included: each node's name, type, goal, widgets and settings and how long its code is, every connection, the scenarios and each node's last run. They read a node's code when they need it, a node at a time. An agent attached to a node also reads that node's content, what feeds it and its last run. The View Analyst, the Network Fixer and the Node Builder also read what you selected in charts and maps: for each view that holds a selection in your tab, the view, the field that names its rows, how many rows and up to 200 of their keys. When the rest of a message, such as a long node's content, leaves no room for even the dataflow's connections and scenarios, the dataflow is left out of that message, which says so, and the agent reads it with a tool.

An agent that writes code, in its chat or when Solve or another agent asks it, also reads what the dataflow can use: the datasets and models under **Datasets in project** and **Models in project**, each with the line that loads it and, for a dataset of several files, the names of its files, and the names of your Node code keys, never their values. When it writes a node's code, it reads that node's template too: its whole description, its starter, and the functions the node's code can import from the template's package and from the packages that package needs. When that is more than fits, it reads the first part and how much was left out.

Each attachment has its own chat transcript and its own **initial intent**, the first instruction its agent starts from, which starts as the definition's own prompt; **More > Edit initial intent** shows and changes it. An agent must be added to the dataflow before you can attach it.

The message box is yours: after a reply that suggests what to ask next, **Suggestions** lists them, and a pick puts one in the box for you to edit or send. A node's Solve or the search for its source, asked of this agent by another, reads as one line, such as *Asked by the Dataflow Builder: solve CPL branches.* or *Asked by the Dataflow Builder: find a source for CPL branches.*

A message you send is a turn of the agent, which runs on the server: closing or reloading your tab does not stop it, and its reply is in the chat when you come back. One turn of a chat runs at a time. A message sent while one runs, yours or someone else's, waits under the chat's last message (*Waiting its turn*) and starts when the turn before it ends, reading that turn's reply; until then, whoever sent it can **Withdraw** it. **Stop**, in **Send**'s place while a turn runs and nothing is typed, stops it at its next step, and within seconds while its model, or an agent it handed a task, is still writing: what its reply said and the changes it made until then stay, and the reply says who stopped it (*Stopped by Ana after 12s*). It stops a turn at once while the turn waits on nodes it runs on the server, the Evaluator's tries of other values and its check of a builder's code: nothing those nodes make is used or kept, and a node still running ends too, which frees its place among your Solves and tries. On a Curio started without isolated node execution, a Python node already running finishes first, and holds that place until then. A turn stopped while the check ran its node says so, and that the node's code stays as the builder wrote it (*Stopped while Grid ran for the check*). The agent works on a message until it answers, calling its tools as many times as it needs. A turn also ends after 15 minutes, after 4 rounds in a row that change nothing (calls refused, written as text, or made again with the result they had), or when the conversation, its older tool results left out, still grows past what the model can read at once: what its reply said and the changes it made until then stay, and a line at the reply's end says why it ended; ask again to go on. A change the agent made, or a task another agent did for it, asked for again with nothing changed since, is not made twice. A reply the model's server stops at its own limit keeps what it said and ends with a line that says it was cut off; when the model was still thinking, the line says that. What the model was asking for at that point does not run, and a task it handed another agent whose reply its server cut fails with the same reason, changing nothing. The chats of different attachments run their turns at the same time. Detaching an agent, or removing what it is attached to, withdraws its waiting messages and stops its running turn. A turn does not outlive a restart of the server.

When an agent changes your dataflow, by writing a node's code, setting a node's settings, adding a node, making a plan or pinning a node to the dashboard, the change lands at once, for everyone on the dataflow, as your own edit does. A node it adds, a note included, is dragged in from its tile in the tool rail, and lands as the drop ends. When someone is working in a node it changes, it waits for them to leave the node; after 30 seconds it gives up, and the agent is told who is in it. The chat shows each change as a card that says what it did to which node, as the node's header names it, such as *Replaced the code of CPL branches*, *Changed the settings of Pools* or *Added a Python Computation node*. A code change's card says on one line where its code reads from (*Source: Chicago Neighborhoods, Data Catalog*) and on another how it was checked (*Ran in the sandbox: a GeoDataFrame*, or *Valid: it follows its grammar, and only a browser runs it*), with every round and the code each ran under **Verification**, then the code's first lines and **Show all**. A settings change says each setting as the node's own controls do. Each card has **Undo**, which puts back what the change replaced: a node's code as it was, a new node taken away with its connections, settings back to their old values, the dashboard's tiles as they were, or the dataflow as it was before a plan, the nodes the plan removed and their connections included. Undo is your own change. When someone changed what Undo would put back after the agent did, Undo is refused, saying who, and nothing is undone. In the dataflow's history, each change is a point named after the agent and the person who asked, such as *Node Builder, asked by Ana*. A chart or a map an agent writes is checked against its grammar's schema before it lands.

An install changes your account, so it waits for you: a package, a package draft, a dataset, a download from the Discovery Catalog or an agent added to the dataflow appears as a **review card**, and applying it is a separate click, which first checks that what it installs has not changed since. Dismissing it leaves nothing behind. **Use this source** on a Dataset Finder's card is such a click itself: it downloads a row that has a **Download** button, adds an endpoint, whose button is **Add to Data Catalog**, to your Data Catalog, which downloads nothing, and adds a Data Catalog dataset the dataflow does not hold to the dataflow, at once. An editor the owner invited changes no account but his own, so his pick of such a dataset asks the owner instead, a dataset of the owner's own Data Catalog among them: it waits in the requests of her Data Catalog drawer, naming the loader it is the source of, and her Apply adds it and ends the pick's wait. Her Apply builds nothing: his pick named the button that builds the loader, and it is there once she applied.

A change an agent made to a node's code is an entry of the node's [Provenance](USAGE.md#provenance) drawer, named after the agent, with the code it left, and a node an agent adds with its code starts its history with one. You open the entry and put its code back as you would a run's; an agent never does that for you. The Node Builder and the Dataflow Builder read a node's history as it is, so you can ask either what changed in a node since a run.

A table an agent writes in its reply shows as a table; when it is wider than the chat, you scroll the table sideways. A reply of Node Builder or Dataflow Builder that carries no change and no review card says **No changes were made to the canvas** under it. A call that failed shows under the reply in plain words, with its reason, such as *A page read was refused by the egress policy*, unless a later call of the same tool in that reply succeeded. A tool call an agent writes into its reply as a request that did not run does not show in it: the reply says *Its reply held a tool call written as text, which did not run.* under its words, or *Its reply was a tool call written as text, which did not run.* when that call was all of it. A call it quotes as an example, such as how a web search is called, shows as written. With **Show run details**, a last, quieter line says the reply's run in one line: the [skills](SKILL-CATALOG.md#3-using-a-skill) it used, its time and tokens, and the tools it called, as in *skills reuse-first, data-sources · 14s · 38.3k tokens (36,104 in, 2,211 out) · tools dataflow.read, catalog.search*.

### Required agents

An agent may require others: the agents a task of its own runs without asking the model, such as the Node Builder and the Dataset Finder that the Dataflow Builder's Solve runs. The drawer says so before you click: the button reads **Add to project (+2 required)**, and its tooltip names what else will be added. Adding brings in all of them at once. A required agent that ships with Curio is added at its shipped version; one of your own at the highest version in your imports or the catalog.

The task itself goes to the agent in the dataflow that declares its capability: the one the requiring agent's `delegatesTo` names first, unless that one ships with Curio and an agent of your own in the dataflow declares the capability too, which then takes it; else any other that declares it and that `delegatesTo` does not name. So an agent of your own that requires your own copies of the Node Builder and the Dataset Finder runs them, and so does an agent Curio ships while the dataflow holds your copies beside its own.

The reverse holds too. Removing an agent that another added agent requires is refused, with a message naming the agent that needs it, so a dataflow never holds a broken reference.

### Invited editors

The editors the dataflow's owner invited (**Share > Invite editors**, see [COLLABORATION.md](COLLABORATION.md#who-edits-owner-editors-and-watchers)) work with its agents as the owner does: they add and attach agents, chat, undo what an agent changed and run **Solve**. Anyone else who opens the dataflow's link watches: no agent's badge or chat shows on their canvas, only the chip in the dock of an agent at work, and the server refuses their requests to the agents. A guest on a hosted Curio works with the agents of the examples, each guest on a copy of its own, and watches every other dataflow.

- **The owner's model and key.** An editor's runs answer with the owner's LLM configurations: the one the owner's **API Settings** choose for each agent, else the owner's default ([LLM configurations](#4-llm-configurations)). The agents' skills and the catalog settings they read are the owner's too.
- **The editor's own saved keys.** An agent in an editor's chat or Solve is told the names of the editor's Node code keys, never the owner's, and a key it names that only the owner saved gives it nothing. The Discovery Catalog sends the editor's own Data source keys, and an editor's searches of the Scenario Catalog and the Discovery Catalog read the editor's own account.
- **The datasets an editor's agents load.** In an editor's chat or Solve, an agent's Data Catalog searches, and the code it writes and runs, reach three kinds of dataset, collections among them: those the owner added to the dataflow, read from the owner's Data Catalog; those every account reads (the shared catalog's, Curio's sample data and the workspace's data); and the editor's own. The searches also list the dataflow's saved outputs, without a path. No other dataset of the owner's is listed or loaded.
- **What an agent reads of another member's run.** A node's last run, the context a build is handed and the failure a Solve starts from carry what a run printed only when the person the agent works for can read every dataset that run read, those its code loaded and those of the runs whose results it read: an editor's agents read what the owner's runs printed of the datasets the dataflow lists and of the shared catalog, and the owner's agents what an editor's runs printed of datasets she can read. A run that used another member's saved key is that member's alone. Otherwise the agent reads the run's status and times, none of its text, and that its text was withheld.
- **One chat per attachment.** The owner and every editor read and write the same chat, and each of their tabs follows every turn as it runs: its message, the reply as it is written, and the changes it makes. What Curio writes into a chat outside a message shows in each of their tabs as it lands, with no reload, in a chat open at the time and in one opened later: a pick, which its card says *Recorded*, the turns of **Solve** and **Build & validate**, a task another agent hands over, an **Undo** and a cleared chat. A message someone else wrote shows their name above it; yours show none. Any of them can stop a running turn; only whoever sent a waiting message can withdraw it.
- **The packages and models an editor's agents use.** The code an agent runs in an editor's chat or Solve runs a node of a package, and a model, the owner added to the dataflow with the owner's copy, and any other package or model with the editor's own. The skills of the packages the owner added to the dataflow reach its agents from the owner's copies, in an editor's chats, Solve and Simulation as in the owner's.
- **Installs wait for the owner.** An install an agent proposes changes an account, the owner's, so in an editor's chat its card reads *Waits for the dataflow's owner to review it* in place of **Apply** and **Dismiss**: a package, a package an agent drafted, a dataset for the dataflow, or a download from the Discovery Catalog. The owner reviews it in the same chat. Confirming a candidates card row that Curio would download waits for the owner too. A dataset, a collection, a package or a model of the editor's own that the editor drops, adds or drags onto the dataflow waits on the same card, under **Waiting for review** in the drawer of its catalog: the Data, Node or Model Catalog's ([COLLABORATION.md](COLLABORATION.md#who-edits-owner-editors-and-watchers)).
- **Agents an editor adds.** An editor adds the agents the owner's account holds: those Curio ships, and those the owner imported.
- **Provenance.** A change an agent makes in an editor's chat is named after the agent and the editor who asked, such as *Node Builder, asked by Ana*.

### Solve

The **Dataflow Builder** plans a whole dataflow, a plan at a time: it writes a plan, reads what came of it (the check of the dataflow the plan left, or why the plan was refused), and writes the next plan, which corrects or extends it, until the whole change is in, and only then answers you. It reads a node's code when it needs it, a node at a time. Each node it adds has a title no other node of the dataflow has, unless the two sit in different scenarios. Each plan is checked whole, then lands as one change you can undo from its card: first the nodes and connections it removes, then its nodes, with no code yet, each dragged in from its tile one after another, then its connections and its scenarios. Its card, titled as *Plan: 3 nodes, 2 connections*, lists the plan's nodes, one row each, and what it removed; its **Details** hold the plan's goal, its checks (whether the dataflow is left with a cycle, and the agents each node got), each node's template and what it reads and writes, its connections and its scenarios. When someone edits a node the plan removes while the plan waits for them to leave it, the plan is refused and nothing changes: ask the agent to plan again. When someone removes a node the plan connects while it lands, the plan stops there: what landed stays, and the card says what was left undone. When the dataflow's goal is empty, the plan fills it with its own goal, and the card's **Details** say *Goal set to* with it; a goal someone writes while the plan lands stays theirs, and if they write it before the plan fills the goal, the card says nothing of the goal. The plan's **Undo** takes back what the plan did and leaves the rest as it is now, such as the dataflow's description. It removes the plan's nodes with everything in them: code typed or solved there, their settings, and every connection to them, so a change to them, their removal among them, or a connection to them, made while the plan landed or after it, refuses it only by what it did to a scenario's shared outcomes, as below. When the plan's nodes hold lines someone typed into them after it landed, the **Undo** asks first, in its place on the card, naming those nodes and who typed: *You typed into Branch points and Library branch map after this plan landed. Undo removes them with what you typed.* **Keep**, the default, changes nothing. **Undo anyway** takes the plan away all the same, and the card then says that what was typed is kept in [Provenance](USAGE.md#provenance), in the version before the Undo. Lines that an agent's code or a code put back replaced since are not asked about, nor are the plan's or an agent's own lines, even when someone puts them back by hand. It is refused, and nothing changes, when, while the plan landed or after it, someone changed a node the plan did not add or a connection between two such nodes that the plan did not draw, or when, while it landed, someone changed anything else but the goal. If the plan wrote the scenarios, by saving some, by putting its nodes in one, or by changing one in more than its shared outcomes, as removing a node that a scenario holds or names in its context does, any change to the scenarios after the plan but to the plan's own refuses the Undo: a scenario renamed, made or removed, or shared outcomes that count as picked. If the plan changed only shared outcomes lists, by filling an empty one with what its connections made the scenario feed, or by cutting from one a node that its removals took away or left the scenario not feeding, the Undo puts those lists back as they were, with what the plan removed, and one of them that counts as picked after the plan refuses it. In that case, and when the plan changed no scenario, the Undo keeps every other change to the scenarios as it is, a rename or a removal of any scenario among them; it puts back as they were before the plan the shared outcomes that count as Curio's; and it is refused by a scenario that holds one of the plan's nodes, or names one in its context or in shared outcomes that count as picked, since the Undo would take that node out of the scenario, and by shared outcomes that count as picked and name a node only the plan's connections feed, which the Undo would take out of them with those connections. Curio keeps a scenario's shared outcomes as the dataflow changes: it takes out a node the scenario no longer feeds, one deleted among them, and fills empty shared outcomes with everything the scenario feeds. The Undo counts shared outcomes as Curio's when Curio, keeping once the ones the plan left, would give them: on the dataflow as it is now, or, for a change made while the plan lands, on the dataflow as the plan's next step finds it. It counts any others as picked, even when no one picked them, such as after a connection to one of the plan's nodes is deleted and drawn again, after a scenario that holds one of their nodes is made and then removed, after connections are drawn to two of the plan's nodes one at a time, or after someone empties them and Curio fills them again with more than keeping the plan's would give. The Undo takes back a goal the plan set while the goal still reads the plan's, and leaves any other goal as it is.

Once a plan has landed, the Dataflow Builder's chat has a plan line under its Goal. It says where the plan stands in a few words, such as *Planned · 3 nodes*, *Paused · CPL branches needs a source*, *Failed · Branch points* (the reasons on its tooltip), *Stopped · 2 left* or *Ready · 3 nodes built*, and holds one action: **Solve** (or **Retry**), **Stop** while a Solve or a build runs, **Show its sources** while the plan waits for you to pick a node's source (its tooltip says whether the sources are in this chat or in the node's Dataset Finder's chat), **Resume** when a build paused on anything else, or **Run workflow** once every node is built. A build's pause on a node whose check failed ends once that node is built another way, by its row's **Solve** among them. While a Solve or a build runs, the line names the node at work, how long it has run and how many nodes are built, and its tooltip says what that node is doing. A node that runs again only because a node below it is checked is not at work. Beside the action, **More plan actions** holds **Build & validate plan** and **Step** while the plan has nodes left to build and nothing runs over it. A key to add or an agent to add to the project stays in view under the line. Before any plan, its empty chat offers planning templates, which fill the message box for you to send.

Each row of the plan's card names its node, which opens the chat of the node's agent, and says where the node stands: a tick once a check ran on the code it holds, whose tooltip says how it was checked (*Solved*: its code ran in the sandbox; *Valid*: its document follows its grammar, and only a browser runs it; *Written*: it has no code to run); *Not checked* when its code is in but no check ran on it: its template's code, which landed with the plan, code its agent wrote in its chat, code that reads what only a browser makes, or code changed since its check; *Building…* while a build or a Solve works on it, what it does on its tooltip; *Needs a source*, which goes to that node's sources, or *Downloading its source* or *Needs its dataset installed*; *Failed*, with why on a line of its own; or *after* the node it waits for. Why the last **Solve** left a node pending, skipped or failed stays on its row, and the Solve's own reason on the line's tooltip, after a reload and in every tab. A row has **Solve** while its node can be built and **Run** once its code is in. A node that waits for your pick of its source has no **Solve**: the pick builds it. While a build, a Solve or a row's **Solve** runs over the plan, whether you pressed it or a pick went on with it, no row offers **Solve**, the line offers no build, and **Solve this node** in a node's chat waits, saying why. The server refuses each of these too, and a Solve or a build it refused, such as one pressed in another tab as a build began, says why under the plan line while what refused it runs, and no longer. A build or a row's **Solve** that a server left behind when it stopped holds nothing, and **Stop** clears a build that nothing drives. **Stop** ends a running build within seconds while the node's agent writes its code or the node's Dataset Finder looks for its source, and otherwise once the round of the node it is building ends: code that passed in that round stays, and otherwise that node is left as it was, and a later build builds it. A build that leaves every node built ends with one sentence in the chat: how each node's code was checked, that only a browser runs a chart's or a map's document, and that each node's code and checks are in its own agent's chat, such as *Built all 3 nodes. CPL branches and Branch points ran in the sandbox, and the chart of Library branch map is valid. Only a browser runs that document: run the dataflow to see it. Each node's code and checks are in its Node Builder.*

**Build & validate plan** then fills the plan's nodes in plan order. Each node's code is written and run in the sandbox, and code that passes lands as the agent's change, with its **Undo** in the chat of the node's agent, before the node is approved. At the first failure the build pauses with nothing written after it: the chat of the node's agent shows every attempt with the code it ran, and **Resume** continues from that node. **Step** does one action at a time. Each row of the plan's card has **Solve**, for that node alone, and **Run**, once its code is in. **Solve** on the plan line fills the planned nodes in one batch instead, and **Solve this node**, under the Goal in the chat of an agent attached to a node that writes node content, does the same for one node; its tooltip says what it does. A Dataset Finder's chat has none. A Solve and **Solve this node** run on the server in the background, at most 2 of yours at once, an Evaluator's try of other values counting among them while it runs: a third is refused, saying so, until one of them ends. Each dataflow's agents run their own, so a Solve in a copy of a dataflow runs beside one in the dataflow it copies. On a Curio started with `--deploy`, each guest has 2 of their own, and the guests together run at most 8 at once. A node **Solve this node** built, whose code passed, counts as built in its plan: the next **Build & validate plan** approves it and builds it no more.

Solve runs what it writes. A node with code is generated, run in the sandbox, corrected when the run fails, and written only once a run passes. The nodes run in waves, each after the nodes that feed it, so a loader runs after a node wired into it and before what reads it; with **Show run details**, the plan line says which wave is running (*wave 2 of 3*). A chart or map document is held to its grammar's schema and reported as validated, not executed: only a browser runs it, and the sentence that ends a Solve says how many of its nodes hold one. When an Autark document loads data of its own, such as an OpenStreetMap extract, the server loads that data too, once a try: a file that is not there, or an area the extract does not hold, is a failed try, whose reason the node's agent corrects it by. A node whose document only loads data ran, then, and the nodes below it run on what it loaded. Code below an Autark node that computes, or draws and loads, reads what only a browser makes: it is written and not run, and the chat says so. Once a run of the dataflow fails on it, **Solve this node** corrects it by that failure. A document whose maps and plots draw none of the tables its input gives is corrected as well, told which tables are there and the `workspace` they are in. A node with nothing to write, such as a Data Pool, is left wired as it is. A node of a template whose starter is its whole content ([Authoring nodes](AUTHORING-NODES.md#widgets-in-a-template)), such as each chart of the Vega-Lite package or a Spatial Join, starts with that starter and the template's widgets, set as the plan declares them, and Solve leaves it as it is too. Such a chart the **Node Builder** adds starts the same way, with the values it asked for in its widgets, and its card shows the template's spec as the node holds it.

When Solve cannot fix a node, nothing is written, and the chat shows every attempt as its own row: the exception, where it was raised, and the code that attempt ran. A chart's or a map's round whose document its grammar validated says so, with that document. The message names what stopped the loop, normally the time budget: the Solve's 15 minutes, or the node's own 15 minutes when you use **Solve this node**. When the Node Builder answers in one line instead of writing code, for example that two inputs cannot be joined, Solve stops there and gives that answer; a running Solve asks it again only once something the node reads changes, a node upstream of it or its own code. A Solve asks no Node Builder for a node while a node it reads from, directly or through others, has no code yet or waits for its source: the node waits *after* that node, as its row says, and the Solve goes on with it once that node is built, in the same run. When every node left waits after a node with no code that the Solve does not build, such as a node it was not asked to solve or two nodes that read each other, the Solve ends there, its line saying *Stopped · nothing left can move* and its tooltip naming them. When its model's server cuts off the code it writes, Solve stops that node there and says so, and nothing of that code runs. When a file the node reads cannot be downloaded, such as a dataset or a model's weights on their first use, Solve stops that node after the attempt that says why, rather than correcting its code, and the next Solve tries the download again. A plan's Solve asks for such a file once: its other nodes that read it stop with the same reason. Once the file is in place, saved by hand where the reason says or fetched with the command it names, the running Solve attempts those nodes again and reads it. While a file downloads, the plan's row, its Solve and its Run, says how far it has come, as **Solve this node** does. A Solve keeps working for up to 15 minutes, and runs on if you close the chat or reload the page. **Stop** ends it, as its 15 minutes do, within seconds while a Node Builder writes a node's code, and otherwise once the round of each node it is building ends: code that passed in that round stays, and otherwise that node is left as it was, as a build's **Stop** leaves it. What was written stays. What it did not reach stays *pending* with the reason, and **Solve** continues from there; after a failure or a server restart, the same button reads **Retry**.

A plan gives every node it creates the agent that writes its content, the one that declares `node.content.generate` (the **Node Builder**). Every node that loads a dataset, one whose template declares `loadsDataset` such as Data Loading, also gets the agent that finds datasets, the one that declares `dataset.discover` (the **Dataset Finder**). When such a node has no source it can load from, a Solve, **Build & validate plan**, a row's **Solve** or **Solve this node** asks that agent for candidates before any code is written for the node. They appear in its chat, and in the chat whose Solve or build asked for them, the Dataflow Builder's or the node's Node Builder's, as the same card, named for the node, under a line that asks for its source, such as *Pick a source for CPL branches. Its Dataset Finder found 4.*; there, **None fits? Ask its Dataset Finder** opens the Finder's chat. A chat whose Solve or build reaches the node while the candidates wait gets the same card too. The Finder's chat says who asked it, in one line, and its reply in its own words: the card shows the candidates. When none of the candidates it named can be offered, no card shows: its chat says what it found and why none is offered, such as *I found 2 candidates for Load boundaries, and none can be offered: 2 were rated under a fit of 50.*, and its reply keeps the candidates it named. When an agent asked the Finder from its own chat, the card is in that agent's chat, and the Finder's chat says where, such as *I found 3 candidates; they are in the Dataflow Builder's chat to pick from.*, while that chat holds it: once it is cleared or its agent leaves, the Finder's chat shows its reply as it wrote it. The node waits for you, *awaiting your dataset selection*: **Build & validate plan** goes on with every node that does not read from it and pauses once no other can go on. **Use this source** on any of these cards records your pick on the node's Dataset Finder, and the card you picked on then says *Recorded* in every chat that holds it, with what was picked, where it comes from and what comes of it, such as *Recorded: Chicago Neighborhoods (Data Catalog). The Dataflow Builder builds CPL branches from it.* A card stays open only while the Finder asks for its pick: one whose candidates a newer search replaced closes, with **Show the newest**, and one whose Finder or node is gone, or whose node needs no pick any more, closes and says why. When the pick ended a plan's wait, the loader is built from that source with nothing more to press: a build running on the plan builds it, or the Dataflow Builder goes on as you were going, with **Build & validate plan**, with one **Step** after a Step, or with the row's **Solve**. Outside a plan, the node's Node Builder writes it, and the chat says so; while a Solve that builds the node runs, or **Solve this node** runs on it, it writes it once that Solve ends, and while Solves and tries in the background are at their limit, once one of them ends, the card saying which it waits for. A pick of a Data Catalog dataset the dataflow does not hold adds it to the dataflow at once; an editor the owner invited asks the owner instead, for a dataset of hers that a card of her own run offered too, or one he imported himself, and the pick waits for her to add it from the requests in the Data Catalog's drawer. Her Apply starts no build, so the pick says what builds the loader once she adds it, and it is there then, in every tab: the plan's **Resume**, whose pause stays and says the source was added, however many of his picks one Apply ended, or **Build & validate plan** when the plan's line holds no **Resume**, and, while another loader of the plan still needs a pick, the added loader's row's **Solve**, the other's pick then going on with the plan; for a build that ran at his pick, **Resume**, or **Build & validate plan** (a **Step** after a Step) when the line holds no **Resume**; the row's **Solve** that left the loader waiting; or, outside a plan, **Solve this node** in the loader's Node Builder chat, or, with no Node Builder on the loader, a Node Builder to attach first. While the pause holds only loaders whose source was added, the plan line says so, such as *Paused · the source of CPL branches was added*, with **Resume**; while another loader of the plan still needs a pick, the line goes to that pick, and the added loader's row's **Solve** builds it. A pick of a dataset neither his Data Catalog nor hers holds is refused. A download of one of these portals, a row with a **Download** button, is titled as the portal titles the dataset, and joins the dataflow; the chat says so when the dataflow would not take it. A download that lands after the pick has waited for it is not built by itself: the chat says what builds the loader once it lands, for a plan paused on the loader **Resume** in the Dataflow Builder's chat, or **Build & validate plan** when the plan's line holds no **Resume**, and the row's **Solve** while another loader of the plan waits for a pick; the row's **Solve** that left the loader waiting; or, for a build that ran at the pick, **Resume**, or **Build & validate plan** (a **Step** after a Step) when the line holds no **Resume**; outside a plan, it says to Solve the node. When the Dataset Finder, asked before a loader's first round, finds nothing to pick, the loader's rounds build it only from a dataset of its dataflow, one its goal or the dataflow's task names, one picked or asked for by its id, or one its **Data** widget or its code names, and it keeps its failure otherwise; a loader whose **Data** widget holds a dataset's id, or whose goal writes one, only from that dataset, until you pick another source on its card. With none of these, and nothing else a round could build it from (synthetic data you asked for, a path, a URL a card verified or a number you typed in the chat that asked, or a connection key you saved), no round runs: the loader waits for you. With only one of those, its rounds stop after 3, and when they fail, it waits for you too, and the pause says both; a later build runs the 3 again while that source is still there. The plan's line says it needs a source and to ask its Dataset Finder for another search, and its **Open its Dataset Finder**, like the loader's row on the plan's card, opens that Finder's chat: ask it there for another search, then pick a source on the card it offers, whose pick builds the loader. The chat that asked and **Solve this node** say the same, and **Build & validate plan** goes on with every node that does not read from it. A dataset added to the dataflow, with **Add to project**, **Add to all projects** or the owner's Apply of an editor's request, ends the wait, and the plan's pause says its source was added, unless the loader names another dataset by its id; code of the loader's own that reads a source ends it once **Solve this node**, or **Build & validate plan** from the plan line's menu, builds it, unless the loader names another dataset by its id, which only a pick on its card or a change of what it names ends. A Dataset Finder whose candidates block is not valid JSON is asked once more for the block, with the error named, in its own chat too, before its answer counts as finding nothing. When the chat asked for datasets by their ids, the loader must read those, as always, and this rule stands aside. Each of these reads what the dataflow holds and what has landed before it starts, so a wait ends however the dataset came: the owner's Apply of the request, which ends it at once, **Add to project** in the Data Catalog, or an applied install. An install card of the Dataset Finder, applied in its chat, ends it at once too, and builds nothing either: the plan's pause stays and says the source was added, and **Resume** builds the loader.

A data-loading node has a source it can load from when you picked one, when its code or its **Data** widget reads a dataset of the Data Catalog, when its dataflow holds a dataset (**Add to project**), or when its goal names its source: a dataset you or Curio put in the Data Catalog, by its id or by its title, the title's words together and in order, in the singular or the plural (a node's saved output is not named this way); a path; a URL; the host of a connection key you saved; or synthetic data. The Dataflow Builder writes *synthetic* in the goal of a node whose rows you describe and name no source of, such as three squares with a value each, and the node's code makes them; facts of the real world, such as Chicago's population by ward, are searched for, however few. In a Solve, a goal that asks for synthetic data asks for its own node alone. A data-loading node whose **Data** widget holds a dataset's id, or whose goal writes one, is built from that dataset: an attempt that loads another one in its place is refused, until you pick another source on its card. A source you pick there that is no dataset of the Data Catalog, such as a URL, is its source then, and no dataset of the dataflow stands in for it either. A title in its goal names no dataset this way. When your Data Catalog does not hold the dataset it names by id, as for a mistyped id, or for a dataset of the owner's that her dataflow does not list when you edit it, nothing stands in for it, not even a dataset of the dataflow or a source you gave in the chat: its Dataset Finder is asked first, and the node waits for your pick on its card, or for you to change its **Data** widget or its goal. When its Dataset Finder cannot run, no attempt is made either: the Finder is asked once more, and the node fails, saying why. A running Solve asks for it again once its **Data** widget names another dataset, once its goal writes the id of another dataset you imported or saved, once the dataflow lists the one it names, or once you pick a source on its Finder's card. **Build & validate plan** and a row's **Solve** also read the chat that asked for them: a path you typed there, when the node's goal or title names its file, as *CPL branches* names `/data/cpl_branches.csv`, and values you typed there that the node's goal gives, two or more, each after a label of its own, as in *Loop 2450, Pilsen 1500*. A number after a label that is written before other numbers too, as in *ward 1 and ward 2*, is an id, and numbers with no label, such as zip codes or hours, are not such values; a year counts after a label of its own, as in *Loop 1925, Pilsen 1910*. A request for synthetic data in that chat, or a URL a candidates card there verified, is no node's source: the node's goal asks for synthetic data, and a candidate's URL is the node's source once you pick it. A request you say no to, as in *no synthetic data*, or sample data you uploaded, asks for no made-up data. A Solve and **Solve this node** read no chat. A dataset the Data Catalog only offers, such as one Curio ships, is the node's source once its goal names it. Such a node is written from its first attempt, and its Dataset Finder is asked only when its attempts are refused for their source. While a node waits for your pick, a dataset you put on its **Data** widget, or code of its own that reads one, ends the wait, and **Resume** or the node's **Solve** builds the node from it; what the node held before its card was offered does not. A data-loading node with no Dataset Finder of its own is first written against the whole Data Catalog; when its attempts are refused for their source, a Dataset Finder joins the node and is asked.

A node with several inputs reads each through its input chip, `[!! input_0 !!]`, `[!! input_1 !!]` and so on, in the order of its input circles (see [Several inputs](USAGE.md#several-inputs)), and the agent is told which dataset sits on each circle. Code that treats the inputs as one value is refused before it runs. A plan's connection that names a circle another connection holds is refused, with the node's free circles, unless the plan removes that connection; a chart that stacks its inputs takes it on its next free circle.

### Widgets and scenarios

A planned node can declare widgets: values you set in its **Widgets** tab, which its code reads through references such as `[!! threshold !!]` (see [Widgets](USAGE.md#widgets)). The plan's card lists each node's widgets, and Solve writes code that places them and is told their current values. A value several nodes read is a widget on one Python node that returns it, wired into each node that reads it. A node the **Node Builder** adds can declare widgets too, and so can the code Solve or the **Node Builder** writes for a node on the canvas: a widget that code reads and the node lacks, such as a height its goal asks to set, comes with it, and its **Undo** takes both back. A chart's or a map's spec declares none: it reads only the widgets its node holds. A widget a plan, a new node or new code declares is checked as the **Widgets** tab checks one you add. The **Dataflow Builder** names a widget only once a node holds it. A node of a type with no **Widgets** tab, such as a **Map Editor**, holds no widgets: the agent puts such a widget on a step of its own, a Python node that sets the value on the rows on their way into or out of that node.

A planned **Spatial Join** says how its inputs' shapes meet and what it outputs in its two widgets, **Operation** and **Output**, and the plan's card lists them. It arrives with its code, the call of `spatial_join` its widgets set. A Spatial Join the **Node Builder** adds carries them too. An agent can set only an operation and an output the widgets offer.

A planned **Data Pool** says how the selections that reach it combine, and a planned **Simple View** which image column it shows and its **Time column**. The plan's card names them as the node's own selects do, such as *Conflict between visualizations: Merge (AND)* or *Image column: overlay_url*, and the node arrives set that way. A Data Pool or a Simple View the **Node Builder** adds carries them too. A pool no agent sets starts at Overwrite, as one you drop does, and an agent can set only the modes the pool offers and a column name that is not empty.

The **Node Builder** and the **Dataflow Builder** also change a node already on your canvas: a Data Pool's modes, a Simple View's image column or Time column, a Spatial Join's operation and output, or the value of a widget. Ask, for example, to make a pool merge with AND, to show only the overlays, to show the full photos in place of their thumbnails, to use *within* instead of *intersects*, or to plot the maximum instead of the mean. The change's card names the node and says each change as the node's own controls say it, such as *Conflict between visualizations: Merge (AND)*, *Image column: overlay_url* or *Combine: max*. The change makes only what the card lists, as picking it in the node would: the pool resolves its selections again, a node whose widget value changed, a join among them, is out of date, and a Simple View's new Time column changes only which linked rows its player lights, so nothing runs. When **Run stale nodes automatically** is on, the node runs again once, from the tab whose chat asked, as a value you set there runs it; your other tabs and everyone else's show the node out of date, as they do for a value someone sets in another tab. Its **Undo** puts the old values back. A value the widget does not offer, one that is not in the list another node hands on for it, one for a dataset an input picks, or a setting the node does not have, is refused to the agent, and nothing changes.

A plan can also save [scenarios](USAGE.md#scenarios). A scenario in a plan is either a named selection of its nodes, or a duplicate of one: its nodes are copied with the connections between them and every connection entering them, as **Duplicate scenario** copies them on the canvas, and the copies can be given other widget values. A plan can also put in the box of a scenario already on the canvas the nodes it adds, and a node already on the canvas in no box, which keeps its code and connections and moves under the box's nodes. The plan's card names each scenario with its nodes, for a duplicate the scenario it copies and the values it changes, for a scenario on the canvas that the nodes listed join it, and for a new scenario that joins a set on the canvas that set; each copy is listed as a node with its scenario beside its title.

A plan saves its scenarios as it lands, each in a scenario set, with the shared context and shared outcomes Curio finds from its connections. A new scenario that feeds the shared outcomes of a set on the canvas joins that set; one that feeds no set's outcomes, or only reads a set's shared context, goes in a new set, and a plan whose new scenario would feed the shared outcomes of two sets is refused. Until Solve writes the code of its new nodes, the set's outcomes show nothing of it. A node belongs to one scenario: a scenario that would take a node another scenario holds is not saved, and a plan puts in no box a node another scenario lists in its shared context or outcomes. The plan's **Undo** takes a scenario it saved back out of its set, and puts a node it took into a box back where it was, out of the box. A plan's scenario takes a name no scenario of the dataflow has. A duplicate copies nodes the plan adds. The **Dataflow Builder** copies a scenario already on the canvas as **Duplicate scenario** copies it, with the widget values you ask for in the copies, as its own change, which **Undo** in its chat takes back. It then plans the changes in the copy, such as a step that sets a building height in the copy's box, with the connections that step takes over moved onto it, and connects the copy to the set's shared outcomes. The **Dataflow Builder** tells you a chart, a map or a table compares a scenario only once data connections from the scenario's box reach it without passing through another scenario's box. Solve writes a copy's code as it writes any planned node's, so the two can differ; compare them before relying on the comparison.

An agent that reads the dataflow sees each scenario with its scenario set, its scenario-specific nodes, its shared context and its shared outcomes, each node's widget values, each node's [selection tags](USAGE.md#selection-tags), with the view each reads and how many ids it holds, and what each Spatial Join, Data Pool and Simple View is set to when it is not the node's default. For a scenario dragged in from another project, it sees the project and the scenario it came from, by their names now, or that the project or the scenario is gone.

The **Dataflow Builder** finds the scenarios in your [Scenario Catalog](SCENARIO-CATALOG.md). Asked for a scenario of another project, such as *Towers removed* from *Loop shadow*, it names the scenario and its project and tells you to drag it in from **Scenario**, **Browse all**, where it arrives with its saved results, rather than rebuilding it.

### Map Editor

An agent writes a Map Editor node's code as the node writes it: one call that holds the node's edits, which the node lists and shows on its map. Code the node cannot read is refused, and the agent is told why in the node's own words. An edit names its features by ids their layer holds, or by a condition; when a run says an edit names ids no feature has, Solve corrects it. Solve makes edits in an empty Map Editor node only when its goal names them, such as *Remove the two tallest towers*; otherwise the node gets its call with no edits, as when you drop it, and you make the edits on the map. An agent writing a node beside a Map Editor node reads its edits. A change an agent made to a Map Editor node is an entry named after the agent in the node's Provenance drawer, as on any node, and the nodes below it are out of date until they run again, as when you edit the node yourself.

### Dashboards

An agent knows which nodes are tiles of the dataflow's [dashboard](USAGE.md#dashboards), so it can tell you whether a chart is on it. You pin and unpin nodes with **Pin to dashboard** in a node's menu, and the View Analyst pins and unpins them when you ask it to. It places and sizes tiles only when the dataflow's owner asks: an editor's View Analyst pins what the editor asks and says that placing tiles is the owner's. Its change lands at once, for everyone in the dataflow, and you can undo it from its chat. It never pins a node that loads its own data. It and the Evaluator also try the dashboard's controls: each runs the dashboard with values it picks, as a visitor's change of a control does, and reads the rows each tile then draws from, naming the tiles only the page can draw. A try draws nothing, so the agent tells you what those rows hold, never how a tile would look. A try changes nothing and keeps nothing, and like a visitor's run it uses none of your keys. A spec an agent writes for a pinned Autark node is sent back when it loads its own data, which the dashboard cannot carry, and the agent is told to load that data in a node upstream of the tile instead. Solve stops on such a node, says why, and leaves it for you. The card of a plan that removed pinned nodes marks each tile it removed and says how many left the dashboard.

The View Analyst selects rows in a chart or a map for everyone in the dataflow when you ask it, such as the buildings over 200 m: rows you name by their values, the rows a condition on a column holds, or those with the largest or the smallest values of a column. It names each row by the view's own key field, the `fields` of a Vega-Lite chart's point selection, an Autark view's `selectFields`, or for a view a package's node draws, the field its document names where the package's template says ([Extending Curio](EXTENDING.md#1-anatomy-of-a-package)); a view that selects rows by their position has none, and the agent says how to give it one. It picks the rows from the dataflow's last results, whoever ran them, or from its saved output when it has none, and its card says which, and how many of them your view shows. Only you see a result that a key you saved made: on a dataflow you do not own, it picks from what everyone sees instead, and the card says why. Every tab shows the selection in that view over its own rows, marked as the agent's, until **Clear** below the view or **Undo** on the card takes it off. On a map whose [tiles you select](USAGE.md#select-tiles-on-a-map), it selects tiles by their ids, up to 10,000 at the zoom the map selects at, and its card says how many. A map that loads its own data takes only the values the owner's agent gives it, which it cannot count.

### Networks of lines

Ask the Network Fixer whether the lines of a map join up, such as "Check the sidewalk network", and it finds the places where they do not, shows how many there are of each of five kinds on a card, and selects their lines on the map for everyone in the dataflow ([Checking a network of lines](USAGE.md#checking-a-network-of-lines)). It says which places are no mistake, such as a path that ends at a wall, by what the lines' own values and the map show. It checks a map's lines from the same results it picks a selection's rows from, the dataflow's last ones or its saved output, and says which.

Ask it to fix them, such as "Fix the problems you found", and it checks again, mends the places that are a mistake, and says which it left and why. Its fixes are edits in the Map Editor that feeds the map: the map shows them at once, and the nodes below take them at that node's next run, or when you click **Commit edits**. The card lists the fixes, and you can undo one of them or all. With no Map Editor between the node that gives the lines and the map, it changes nothing and a card says to put one there. Ask how to mend a place by hand, and it tells you which of the Map Editor's tools does. None of them gives two lines one corner where they cross, or where one ends on the other; its own fixes do.

Ask it to save the network, and it turns on the Map Editor's **Save output**: from its next run on, each run of that node by the dataflow's owner keeps the network in the owner's Data Catalog, where **Add to project** adds it to another dataflow.

### The Evaluator's report

The Evaluator answers your question in a short paragraph that starts with what it tested and what failed, then shows its report as a card under it: its verdict, such as "Mostly right", followed by the problems and gaps its findings hold, which the card counts itself ("Mostly right: 2 problems, 1 gap"); each finding, a problem or a gap, with its evidence: the rows it read, a line of the code or the spec, or the picture it saw of a chart or a map, or of an image a node made; the checks it ran on each node, each passed or failed, with the rows a failed check finds; and the values it tried, with what each node made at each value and whether its checks passed. A picture shows in the chat of whoever asked, and everyone else reads that it showed that person's view, or for an image a node made, the node's output as that person's canvas shows it. Everyone in the dataflow reads the chat, so when a key you saved made the result and you do not own the dataflow, the rows a failed check finds are left out, and the card says so. **Run the checks again**, under the chat's newest report, sends that message, and the Evaluator runs the same checks and tries, each try with its values and its checks, on what the dataflow makes now. A verdict, a finding or a note longer than the card takes is cut short, ending in "…", and the card holds at most 8 findings and 20 notes on the tries. The report is advice: the Evaluator changes nothing and keeps nothing.

### Pictures an agent sees

The View Analyst, the Evaluator and the Network Fixer see a chart, a map or a plot as your open tab draws it now: the agent asks a tab of yours that has the dataflow open, which draws the view with the view's own code and sends the picture. With no such tab open, or a view that has drawn nothing yet, the agent gets no picture and reads the node and its output instead. The View Analyst and the Evaluator also see an image a node made, a photo, a video's frame, a recording's spectrogram or a raster, which Curio draws on the server. A turn sees at most 6 pictures ([Agent tools](AGENT-TOOLS.md) says more of `view.picture` and `node.output.picture`).

Each picture is a card in the chat, *Looked at* and the node's name, and only whoever asked sees the picture on it: everyone else in the dataflow reads that it showed that person's view. Pictures go after 30 days, when the chat is cleared, or when the agent or the dataflow is removed.

A model that does not see pictures, as Curio's check of it finds ([Default and each agent](#default-and-each-agent)), is sent text instead: the view's node as the agent reads it, or what an image's file says of itself, such as its size. When a model's server refuses a request that carries a picture, the agent goes on without pictures until the turn ends.

### Finding data in portals

The **Dataset Finder** can search the portals in the [Discovery Catalog](DISCOVERY-CATALOG.md) as well as your own datasets, and propose downloading one. It finds the catalog's endpoints too, such as an aerial photo, tells by the area each covers whether it holds your place, and proposes adding one, which downloads nothing. Nothing is downloaded or added until you apply the proposal. See [DISCOVERY-CATALOG.md part 6](DISCOVERY-CATALOG.md#6-the-dataset-finder). In its chat it searches with its tools. When Solve or another agent asks it for datasets, it runs as its Find datasets mode, with no tools: Curio lists your Data Catalog and searches the portals for the node's goal, or for what the other agent asks for, as you, and hands it both, with the catalog's endpoints, so a row it offers from a portal carries that portal's own id for the dataset, and has a **Download** button once the portal describes it. An endpoint's row has **Add to Data Catalog** in its place. An agent of your own that declares `dataset.discover` is handed the portals' rows and the endpoints only when it has the `discovery.search` tool, as its chat would search them only with that tool. In any agent's chat, the Data Catalog rows of a candidates card are only datasets your Data Catalog holds, and a card left with no dataset says so. A row its agent rates under a fit of 50 is not the data, only its context, and is not offered; a card left with no row says why each went. The card lists its rows as one list, the row you can use most directly first. Confirming a row reads it from your Data Catalog again. Solve and the other agents ask the agent in the dataflow that declares `dataset.discover`, yours before Curio's, so an agent of your own that declares it, with the same tools, searches in its place.

---

## 4. LLM configurations

Every agent, on every dataflow, answers with what is chosen for it in **API Settings**, else your default: one of your **LLM configurations**, or one of the models the operator of your Curio offers. Configurations and choices belong to your account. On a dataflow you edit at its owner's invitation, the agents answer with the owner's ([Invited editors](#invited-editors)). **API Settings** is in the top bar: on `/projects` and the catalog pages it opens the settings page; on the canvas and the dashboard it opens on the right side, and the dataflow stays open. The **API Settings** button in the Agent Catalog drawer's header opens it on the **Agent configuration** tab. Configurations are the rows of kind **Language model** on the **API keys** tab. A configuration is:

| Field | What it is |
|---|---|
| Label | Your name for it, unique in your account. |
| Provider | OpenAI, Anthropic, Gemini or Custom (any OpenAI-compatible endpoint). |
| Base URL | Only for Custom: Ollama, LM Studio, vLLM, Groq, Azure. |
| API key | Write-only, and held for this configuration's endpoint only. Editing leaves it in place unless you type a new one or remove it; changing the provider, or the base URL's scheme, host or port, needs it again. |
| Model | Which model answers. For OpenAI, Anthropic and Gemini the empty box shows the provider's default model in grey; type it or another model. **Fetch models** suggests what the endpoint serves. |

To add a configuration:

1. Get an API key from the provider (see [USAGE.md](USAGE.md#your-configurations) for each provider's link).
2. Open **API Settings** from the top bar (on the canvas it opens on the right).
3. On the **API keys** tab, click **+** (**Add configuration**) at the end of the table's header.
4. In **Kind**, choose **Language model**.
5. Type a **Label**, choose the **Provider**, paste the **API key**, and type the **Model** (the provider's default model is shown in grey), or click **Fetch models** and pick one. **Custom** also asks for the **Base URL**.
6. Click **Add configuration**. The configuration's row shows in the list, with **Key saved** under its name when you gave a key.

**Make this my default** is ticked for your first configuration. Each row of yours ends with **x** (**Remove**) and a pencil (**Edit**); the editor's **Duplicate** makes a copy that keeps the key. An account holds up to 32. A row's **Details** show the provider, the model and the host, and **Chosen for** lists the agents chosen to run on it. The **My default** badge marks your default.

When the operator offers models of its own, the list starts with one read-only **Curio** row per endpoint of the operator's, with **Provided by** and the endpoint's name under it and the endpoint's models in its **Details**. The **Curio default** badge marks **Curio's default**, the model that answers while you have no default of your own; removing your own default goes back to it.

### Default and each agent

The **Agent configuration** tab chooses what answers. It names what answers your agents (**Answering now:** a label and a model) and sets your default in **Default for my agents**. Below it, **Each agent** lists the seven catalog agents plus your imported and published agents, each with a select whose first choice, **Follows my default**, runs it on your default. A change is saved at once. Both offer, in order:

| Choice | What it runs on |
|---|---|
| **Curio's default** | The first model the operator lists, beside it in the list; it follows the operator's list. |
| A model under **Curio ·** and an endpoint's name | That model on that endpoint of the operator's, with its key, which you never see. |
| A configuration under **My configurations** | That configuration. |

Without models of the operator's, only your configurations are offered. Which choice answers a run:

| Run | Choice |
|---|---|
| An agent you attach (chat, Solve, Simulation, the per-node Solve) | Its choice, else your default, else Curio's default |
| A mode another agent asks for | Its agent's choice, else its caller's |
| A helper (the Dataflow Planner or the Dataflow Reader), and the Evaluator's check of the code a builder writes | Always its caller's |
| A guest on a `--deploy` instance | The guest configuration, for every agent |

A choice that names nothing, such as a removed configuration, or a model or endpoint the operator took out of the endpoint file, refuses the run with **Open API Settings**, which opens the **Agent configuration** tab on that agent's row; it never falls back to another configuration. Such a model shows **(no longer offered)** in the list until you pick another. Removing a configuration sends the agents chosen for it back to the default, and its confirmation names them.

A Solve of the Dataflow Builder runs on the Builder's configuration, and writes each node's content through Node Builder's content mode and each source through Dataset Finder, each on its own choice. The choices a Solve needs are checked before it starts, and one that names nothing refuses it. After a dataset selection, the node is built on its builder's configuration, not the Dataset Finder's.

The choice is per account, for every version of the agent and every project. A shared project carries none, so it runs on the configurations of whoever runs it. An agent's details show what it runs on, with **Change in API Settings**, which opens the **Agent configuration** tab on its row; a reply's status line says, on hover, which configuration and model answered it; and a mode another agent asked for names, in the chat, what it ran on.

An agent's tools (reading the dataflow, searching the Data Catalog, the Model Catalog or the Scenario Catalog, reading a shipped example dataflow, adding a node or making a plan, asking another agent for one of its modes) work the same on every configuration: every change lands with its **Undo**, and every install waits for your review. For a Custom endpoint, Curio asks once per model whether it calls tools, the first time an agent with tools runs on it: one short request, and a second with room to think when the model spent the first one thinking, billed like any other and kept in the usage record. On every configuration, Curio also asks whether the model sees pictures, the first time an agent would send it one: a short request of its own, with a picture of a number to read, billed like any other and kept in the usage record. Your account keeps the answer for that endpoint and model. A model that reads the number wrong, or an endpoint that refuses the picture, is sent text in place of pictures; when the check gets no answer, the agent sends text this time and the next run asks again.

### Choosing the model

**Fetch models**, under the Model field, asks the endpoint on screen what it serves, using the provider, base URL and key currently in the form, so you can choose a model for an endpoint you have not saved yet. While you edit a saved configuration, a blank key box asks with its saved key, as long as the endpoint on screen is still the configuration's own. What comes back is offered as suggestions in the Model box.

It is a convenience, not a gate: the field stays free text. Two sources fill the suggestions:

| Source | What it is |
|---|---|
| *From this endpoint* | What the endpoint reported just now. For Gemini, only models that support `generateContent` are offered. |
| *Last reported by this endpoint (on <date>)* | What it reported the last time it could be asked, shown when it cannot be asked now: no key pasted yet, offline, or a key without permission to list models. |

Until a key has listed an endpoint's models, there are no suggestions: the Model box shows the provider's default model in grey, and you type the model. A model you type by hand is always accepted.

The operator's models need no configuration and no **Fetch models**: they are picked on the **Agent configuration** tab. Whoever runs the install lists them in the file `--llm-endpoint-file` names (see [Operator notes](#operator-notes)). The list is not stored in your account, so when the operator changes it, the **Curio** rows and the choices change with it.

**Curio does not meter, cap, or bill agent runs.** There is no quota screen and no spend limit: the tokens are billed to whoever's key is in use. Curio keeps a local, per-day record of what ran (see [Storage layers](#storage-layers)), and calls no usage or billing API.

---

## 5. Importing, publishing, and sharing

**Import agent**, in the drawer's footer or the `/catalog/agents` header, takes a `manifest.json` and its `.md` or `.txt` prompt files, not an archive. The prompt files must match what the manifest references, except a `curio:<path>` path, which names a page of Curio's own and takes no file; size limits apply; and a manifest that sets `catalog` is refused. An agent whose id and major you already have replaces yours when its version is newer, and is refused otherwise.

**Publish**, on `/catalog/agents`, copies one of your own imported definitions into the shared catalog, where every user on the install can browse it. Built-in agents cannot be published. **Unpublish** removes it from the shared catalog, and only the publisher can do it; only the publisher can publish over it, too. Other users who added the agent keep their copy and keep running it, and a newer version of the same major reaches them the next time they add the agent to a dataflow.

Skills are imported, published, removed and exported the same way, on the Skill Catalog ([Importing, publishing, and sharing](SKILL-CATALOG.md#5-importing-publishing-and-sharing)). A guest on a hosted Curio imports, publishes, unpublishes and removes no agent.

### Add skills and agents

Write a skill and an agent, import both, and connect them: the agent holds the skill, and its chat loads the skill when a task needs it. The worked example is in Curio's repository: the skill [`street-trees`](examples/skills/street-trees/SKILL.md), by a parks team, with its file [`references/species.md`](examples/skills/street-trees/references/species.md), and your agent **Tree Counter**, [`agent.you.tree-counter@1`](examples/agents/agent.you.tree-counter@1/manifest.json), whose manifest names the skill.

1. **Write the skill.** A folder named as the skill holds its `SKILL.md`, in the [Agent Skills format](https://agentskills.io/specification): frontmatter with its `name` and a `description` that says when to use it, then the body, the instructions an agent follows. A file the body links, such as `references/species.md`, sits one level below the folder, and a chat reads it when the body says to. [The skill format](SKILL-CATALOG.md#6-the-skill-format) lists its fields, and [EXTENDING](EXTENDING.md#9-writing-a-skill) gives the format's rules.
2. **Import the skill.** On the **Skill Catalog** page, **Import skill** takes its folder or a `.zip` of it ([Importing a skill](SKILL-CATALOG.md#importing-a-skill)). In the review, untick each agent that should not hold it, then **Import**.
3. **Write the agent.** A folder named `<agentId>@<major>` holds its `manifest.json` and, in `prompts/`, its prompt files ([The manifest](#6-the-manifest)). Its id is `agent.`, you as its publisher and its name. The manifest names its instruction, the tools it uses and, in `skills`, your skill.
4. **Import the agent.** **Import agent** takes its `manifest.json` and its prompt files.
5. **Chat with it.** Add the agent to a dataflow and attach it to the canvas. Its chat lists the skill and loads it with **skill.read** when your message asks for its task, and the line under the reply names it.

An agent holds a skill in three ways: its manifest names the skill in `skills`, as Tree Counter's names `street-trees`; the skill's import review left the agent ticked; or **Add skill** in the agent's details gave it the skill. An agent of yours whose manifest has no `skills` holds every skill Curio ships and none of yours until you give it one. A skill the instruction names in its own `skills` (`prompts.instruction.skills`) is in the chat from its first message, with no **skill.read**.

---

## 6. The manifest

An agent package is a folder named `<agentId>@<major>`, the major of its version, holding a `manifest.json` and a `prompts/` directory. The agents Curio ships are such folders in its [`agents/`](../agents/), read the way an imported agent is. The manifest uses **camelCase** field names; [`docs/schemas/agent-package.v1.json`](schemas/agent-package.v1.json) (JSON Schema Draft 2020-12) is the full reference.

A minimal, complete manifest:

```json
{
  "$schema": "../../docs/schemas/agent-package.v1.json",
  "id": "agent.you.my-helper",
  "name": "My Helper",
  "category": "node",
  "version": "1.0.0",
  "purpose": "Explain what a node or its output does.",
  "roles": ["explanation"],
  "capabilities": [
    { "id": "node.explain", "contractVersion": "1" },
    { "id": "node.output.interpret", "contractVersion": "1" }
  ],
  "prompts": {
    "system": { "path": "curio:default_preamble.md", "variables": [] },
    "instruction": { "path": "prompts/explain_node.md", "sha256": "<sha256>", "variables": ["nodeContext"] }
  },
  "compatibleTargets": [{ "kind": "node" }],
  "inputs": { "reads": ["nodeContext"], "requiredConfig": [] },
  "outputs": ["explanation"],
  "runtime": { "execution": "foreground", "reviewPolicy": "report-only" },
  "provenance": { "publisher": "you", "license": "MIT", "trust": "imported" }
}
```

| Field | Required | What it declares |
|---|---|---|
| `id` | Yes | `agent.`, the publisher and the agent's name, each kebab-case: `agent.you.my-helper`. With the major of `version` it forms the folder name `<id>@<major>`. |
| `version` | Yes | Semver-style version string. A newer version of the same major replaces an older one. |
| `name` | Yes | Human-readable name shown in the catalog. |
| `category` | Yes | One of `data`, `node`, `canvas`, `view`, `package`, `evaluate`. See [Categories](#categories). |
| `capabilities` | Yes | Non-empty list of `{ id, contractVersion }`: the contracts this agent implements. A capability that also names an `instruction` is a mode; see [Modes](#modes). A capability's own `skills` are handed to every run of it, whatever the agent's `skills` are. |
| `provenance` | Yes | `{ publisher, license?, trust? }`; `trust` is one of `built-in`, `global`, `imported`. |
| `purpose`, `roles` | | One-line description and display roles. |
| `delegatesTo` | | Other `agent.` ids this agent may call, in preference order. An entry `{ "id", "capabilities": [...] }` delegates only those capabilities of that agent. An entry may name the agent itself only in that form, with capabilities that are its own [modes](#modes). A preference only: it grants nothing and never adds or imports anything. |
| `requiresAgents` | | A subset of `delegatesTo`: the agents this one cannot work without. See [Required agents](#required-agents). |
| `prompts` | | Prompt files by package-relative `path`, `sha256`, and declared `variables`. Absolute paths and `..` are rejected. A path `curio:<path>` names one of [the pages Curio shares](../agents/agent.curio.builtin@1/) with every agent, by its path there: `curio:default_preamble.md`, the preamble Curio's own agents run, or `curio:rules/plan-rules.md`, the rules of a dataflow plan. Curio reads the page from its own, an import takes no file and no digest for it, and an export carries it as `prompts/<path>`. A `curio:` path that names no page, or leads out of them, is refused. The `instruction` entry may name `skills`: the procedures it follows, which its chat holds from its first message, and so does a call of a capability with no instruction of its own, whatever the agent's `skills` are. No other prompt names skills. |
| `compatibleTargets` | | Where the agent can attach: `{ kind: node\|canvas\|connection, requires: [...] }`. For `node`, `requires` lists what the node may be, any one of them enough: a flag its template declares, such as `loadsDataset` for a node that loads a dataset ([Node Catalog](NODE-CATALOG.md#6-the-manifest)), or a template id, such as `data-loading`. Empty means any node. |
| `inputs`, `outputs` | | The context the agent reads (`inputs.reads`), the [catalog settings](#catalog-settings) every run of it receives (`inputs.requiredConfig`), and the named outputs it produces. |
| `runtime` | | `execution` (`foreground` or `background`) and `reviewPolicy` (`report-only` or `review-before-apply`). |
| `providerRequirements` | | Provider *capability* requirements such as `structured-output`, as a preference: an agent runs on the configuration chosen for it whatever these say. Credentials and configurations are never in a manifest. |
| `tools` | | Typed, allowlisted tool **requirements**, not a permission grant, by the ids [Agent tools](AGENT-TOOLS.md) lists, or `<packageId>/<toolId>` for a tool of a node package that ships with Curio, which the agent then has in every dataflow ([Tools from packages](AGENT-TOOLS.md#tools-from-packages)). A chat that lists skills holds **skill.read** whatever this names. |
| `skills` | | The [skills](SKILL-CATALOG.md#what-ships-with-curio) the agent's calls may hold, by name: skills Curio ships, [your own](#add-skills-and-agents), and a skill of a node package that ships with Curio, as `<packageId>/<name>`. Its chat lists those its preamble does not hold and loads one when a task needs it; its modes are handed the ones their task needs. Without this field, every skill Curio ships; an empty list, none, and then its chat lists no skills and holds no skill.read. |
| `settingsDefaults` | | Non-secret seed suggestions. |
| `catalog` | | `{ listed, order }`, set by the agents Curio ships only: `listed` is `true` for a catalog agent and `false` for a helper, and `order` is the agent's place in the order the lists of who asks follow. A catalog agent is also in every account's projects by default. No other key is accepted, and an import that sets it is refused. |
| `workedExamples` | | `true` gives a run of the agent's instruction worked examples, the shipped dataflows closest to its task. A mode says so for itself, with `workedExamples` on its capability. Read for the agents Curio ships. |

### Capabilities

A **capability** is a contract, meaning *what* an agent does, separate from the prompt file that implements it. A capability id is two or more dot-separated lowercase segments:

```
node.explain            dataflow.orchestrate       package.recommend
node.output.interpret   dataset.fetch.author       research.verify
```

Capability ids drive catalog discovery, orchestration and substitution, and are **never** used for authorization. A capability id must not contain a prompt filename, a path separator, an underscore, `.txt` or `.md`: `node.explain` is valid, while `explain_node_prompt` and `prompts/explain.txt` are rejected. A prompt can then be edited or replaced without changing the contract.

Curio finds the agent for each of its own tasks by the capability it declares:

| Capability | Curio picks the agent that declares it to |
|---|---|
| `node.content.generate` | write a node's content in Solve; it is attached to every node a plan creates |
| `dataset.discover` | find the datasets a node loads; it is attached to every node a plan creates that loads a dataset |
| `dataset.select` | record the source you confirm for a node, from its chat on that node |
| `dataflow.orchestrate` | plan a dataflow; its chat has the plan line, with **Solve**, and API Settings lists the agents its Solve runs |
| `node.build` | build nodes on the canvas; its chat says when a reply changed nothing on it |

When several agents in the dataflow declare a capability, one you imported or published answers before one Curio ships, and of yours, the first by id. The asking agent's `delegatesTo` says whom it asks first: an agent of yours that an entry names answers as named, and an agent Curio ships that an entry names answers unless one of yours in the dataflow declares the capability. When none of those is in the dataflow, an agent in it that `delegatesTo` does not name at all takes the capability, so adding an agent of your own lets the others hand it that work. An agent `delegatesTo` names takes only the capabilities its entry names, and an agent that asks for one of its own modes runs it itself.

### Modes

A capability can run an instruction of its own. Add the prompt under `prompts` and name its key as the capability's `instruction`:

```json
"capabilities": [
  { "id": "node.explain", "contractVersion": "1" },
  { "id": "node.output.interpret", "contractVersion": "1",
    "instruction": "interpret", "reads": ["nodeContext"], "requiredConfig": ["keywordTypes"] }
],
"prompts": {
  "system": { "path": "prompts/default_preamble.md" },
  "instruction": { "path": "prompts/explain_node.md" },
  "interpret": { "path": "prompts/interpret_output.md" }
}
```

When another agent delegates `node.output.interpret`, the run uses `prompts/interpret_output.md` in place of the `instruction` prompt, and receives the [catalog settings](#catalog-settings) named in that capability's `requiredConfig` as well as those in `inputs.requiredConfig`. An attached run, and a delegated run of a capability without an `instruction` of its own, uses the `instruction` prompt. A setting key Curio does not define is skipped.

An agent can also hand work to one of its own modes. List the agent itself in `delegatesTo`, naming only those capabilities:

```json
"delegatesTo": [{ "id": "agent.you.my-explainer", "capabilities": ["node.output.interpret"] }]
```

A chat with the agent then runs the `instruction` prompt, and when the model asks for `node.output.interpret`, that mode runs as a second call, with no tools, and its answer comes back to the chat. A task for no node opens no chat of its own: it shows in the agent's reply. A capability of its own that no such entry names is never handed back to the agent.

A definition that declares `node.content.generate` may also declare an `autk-grammar` prompt. A run that writes an Autark document on a provider that takes a reply schema uses it in place of the capability's instruction, and holds the reply to the Autark schema. Without that prompt, its runs are never held to the schema.

The agents Curio ships also name their modes in plain words. A capability's `label` is what the details window lists it by, and capabilities with one label are one mode. A prompt that is neither the preamble, the instruction nor a mode's says when it runs with `runs`, as the Node Builder's `autk-grammar` prompt does. Curio reads `label`, `runs` and `workedExamples` for the agents it ships; the details window lists each capability of an imported agent by its id.

The modes of the agents Curio ships, each with its capability id and its prompt in the agent's folder in [`agents/`](../agents/):

| Mode | Capability id | Prompt |
|---|---|---|
| Researcher: notes from search results | `research.notes.compose` | `researcher_notes_instruction.md` |
| Researcher: check a fact | `research.verify` | `research_instruction.md` |
| Node Builder: write a node's content | `node.content.generate` | `new_content_prompt.md`, or `new_content_autk_prompt.md` for an Autark document |
| Node Builder: recommend packages | `package.recommend` | `package_recommendation_instruction.md` |
| Node Builder: write a package | `package.build`, `package.extend`, `node.kind.author` | `package_build_instruction.md` |
| Dataset Finder: find datasets | `dataset.discover` | its own `discovery_instruction.md`, with no separate prompt |
| Evaluator: check generated content | `content.quality.evaluate` | `evaluate_generated_content_prompt.md` |
| Dataflow Planner: plan a dataflow's tasks | `workflow.plan.create` | `new_subtasks_prompt.md` |
| Dataflow Planner: plan a follow-up from a node's run | `execution.followup.plan` | `new_subtask_from_exec_prompt.md` |
| Dataflow Planner: refresh a task | `workflow.plan.refresh` | `task_refresh_prompt.md` |
| Dataflow Planner: check a plan's coherence | `workflow.coherence.validate` | `evaluate_coherence_subtasks_prompt.md` |
| Dataflow Planner: bind keywords | `workflow.keyword.bind` | `keywords_binding_prompt.md` |
| Dataflow Planner: extract keywords | `workflow.keywords.extract` | `syntax_analysis_prompt.md` |
| Dataflow Reader: explain the dataflow | `dataflow.explain` | `explanation_prompt.md` |
| Dataflow Reader: suggest next steps | `workflow.suggest` | `workflow_suggestions_prompt.md` |

Once written, import the package with the drawer's **Import agent** button ([part 5](#5-importing-publishing-and-sharing)).

---

## Operator notes

Curio ships with **no default LLM endpoint**. Until an operator names an endpoint file, or a user adds an LLM configuration on the **API keys** tab of **API Settings**, that user's agents stop with the error *"No LLM configuration answers this run."* and a link to API Settings.

| Variable | Flag | Effect |
|---|---|---|
| `CURIO_DEFAULT_LLM_ENDPOINT_FILE` | `--llm-endpoint-file` | The file of this Curio's own LLM endpoints, one section each, with its key, its models and, optionally, its URL and provider ([DEPLOYMENT.md](DEPLOYMENT.md#llm-configurations)). Only the backend reads it. Each section is a **Curio** row on the **API keys** tab, provided by the section's name, and users can pick any of its models on the **Agent configuration** tab. The first section's first model is Curio's default and the guest configuration. Without it there is no Curio's default. |
| `CURIO_SEARCH_URL` | `--agent-search-url` | Where the web-search tool looks, as a URL template with `{q}`. Defaults to DuckDuckGo's keyless Instant Answer API; point it at a local SearXNG, SerpAPI, or Google Programmable Search for ranked results. |
| `CURIO_SOLVE_MAX_ATTEMPTS` | `--solve-max-attempts` | How many times Solve may try one node, counting the first generation. Default 40. |
| `CURIO_SOLVE_NODE_BUDGET` | `--solve-node-budget` | Wall-clock seconds Solve may spend repairing a node solved on its own, as with **Solve this node**. Default 900. |
| `CURIO_SOLVE_SESSION_DEADLINE` | `--solve-session-deadline` | Seconds one Solve session keeps managing the dataflow. A node in the session gets what is left of it as its repair budget. Default 900. |
| `CURIO_SOLVE_BATCH_DEADLINE` | `--solve-batch-deadline` | Seconds a Solve batch may run in all. Default 2700. |
| `CURIO_VALIDATION_EXEC_TIMEOUT` | `--validation-exec-timeout` | Seconds one node may run when an agent validates code. Default 300. |
| `CURIO_VALIDATION_NODE_LIMIT` | `--validation-node-limit` | How many nodes one validation run may execute. Upstream nodes whose earlier output is reused do not count. Default 25. |
| `CURIO_ALLOW_FACTORY_CATALOG_PUBLISH` | `--allow-publish` (default), `--no-allow-publish` | Allows or forbids **Publish** and **Unpublish** of agents, as it does for node packages, datasets and skills. When forbidden, both are refused and their buttons are hidden on `/catalog/agents`. |

Run `python curio.py start --help` for the current list. A flag writes its variable only when passed, so a value already in the environment is not cleared by a start that omits it. `--allow-publish` is the exception: `curio.py start` sets it on every start.

**On a multi-user install, start with `--no-allow-publish`.** Otherwise any signed-in user can publish an agent they imported into the shared catalog.

**The usage record needs no care.** The per-day files under `.curio/users/<key>/agents/ledger/` are append-only and rotate by date. Deleting a day's file loses that day's history and nothing else, and nothing expires the files automatically.

---

## See also

- [`docs/SKILL-CATALOG.md`](SKILL-CATALOG.md): the skills agents read, how a call holds them, and importing, publishing and removing your own.
- [`docs/AGENT-TOOLS.md`](AGENT-TOOLS.md): every tool, what it does, its kind and the agents that use it.
- [`docs/NODE-CATALOG.md`](NODE-CATALOG.md): the node package catalog, whose storage and publish model this one mirrors.
- [`docs/DATA-CATALOG.md`](DATA-CATALOG.md): the dataset catalog, the closest peer to this one.
- [`docs/DISCOVERY-CATALOG.md`](DISCOVERY-CATALOG.md): the data portals the Dataset Finder can search.
- [`docs/ARCHITECTURE.md`](ARCHITECTURE.md#agent-runtime): how Solve, source grounding, node code keys and evaluation work, the agent routes, and the backend layout.
- [`docs/schemas/agent-package.v1.json`](schemas/agent-package.v1.json): the manifest JSON Schema.
- [`docs/examples/prompts/README.md`](examples/prompts/README.md): the prompt fixtures, a reviewed prompt for each shipped example, and how to write one.
- [`utk_curio/backend/app/agents/`](../utk_curio/backend/app/agents/): the implementation.
