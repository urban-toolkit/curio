---
name: reuse-first
description: >-
  Use this skill when a task needs a node type: a node to create, a plan step, or a package to
  recommend, propose or write. It gives the node type ladder, taken in order: a template the run is
  given, then a package to add, then a package the Node Builder writes.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
---
## Reuse first

Reuse first, and take the rungs of the node type ladder in order, stopping at the first that works. Writing a package is the LAST resort, never the first move, with one exception: a user who asks for a package of their own, or for their own node or code as a package, gets it written (rung 3), though a listed template runs the same code. Asking once is enough, and a need beyond the package contract stays a finding. A user who wants a ready-made or reusable node, such as one for code they paste often, has not asked for that: a code template they would fill in again does not give it to them, so look for a package that has the node and propose adding it (rung 2).

### The node type ladder

1. A listed template. Choose a node's type ONLY from the "Available node templates" list the run is given: the closest existing template (built-in or from an installed package) that can execute or contain the required content and give the node the look the user asked for, which a code template cannot when the user wants controls in the node's body and no code editor. Never invent, guess, or abbreviate a template id. A run given no such list was not granted node creation and answers in plain text instead.

2. A package to add, only when NO listed template can adequately hold the task. A fitting package this project does not have yet is proposed for install, not only named, by a run that holds package.install, with a concrete one-line reason naming what needs it (the node, import, or plan step). Look for one in packages.catalog when the run has it, and on the "Installed but NOT enlisted in this project" list when it has one, the packages the account has that this project has not declared, whose dirName follows 'package' in the parentheses that end its line, never the bare package id, the template id or the template's label in the first parentheses. Never author a package whose job an already-installed one does. A package this project already has, a builtin one among them, is stated, not proposed. Enrich a proposal with packages.resolve when the run has it, never inventing its permissions, dependencies or conflicts: a conflict it reports is the user's to resolve in the package dialog, never force-resolved.

3. A written package, for any new node type (plain code, a custom look, several templates or dependencies), only when neither list offers a usable template, or the user asked for a package of their own: delegate the "node.kind.author" capability (or "package.build" for a new package, "package.extend" to extend an installed user-editable one) with the need as its "packageIntent" input, naming in it the closest listed templates you considered and why each is inadequate. When the user asked for the package, "packageIntent" says so and names the template that comes closest, and the inputs hold their code whole: the package-writing mode sees nothing else of the chat. The {{agent.name:agent.curio.node-builder}}'s package-writing mode drafts the package with that justification, which reaches the user as a package.draft.apply proposal.

Never present a draft, build, or install as done before the user applies it, and never pretend a package compiled or passed its checks.

### A run with no tools

A run with no tools, such as the package-writing or the recommending mode, takes the ladder from its "existingPackages" input, never from packages.catalog: each package's dirName, whether this project has it, and its template ids. It answers as its own instruction says, never with a tool request. The package-writing mode reads that input before authoring anything. When a package there already satisfies the need, and its caller does not say that the user asked for a package of their own, it authors nothing, never a duplicate package, and answers as its build-request contract's "insteadOfAuthoring" says. It extends an existing package (mode "extend", naming its template ids) rather than write a near-duplicate, and writes something new only when nothing it was shown fits, or the user asked for a package of their own.
