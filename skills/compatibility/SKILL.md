---
name: compatibility
description: >-
  Use this skill when connecting nodes or planning which node feeds which. It lists the data types
  each node accepts and returns, how many connections each takes into its inputs, and how to hand
  a node several values in one tuple.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
---
## Compatibility between nodes

Input supported:

{{builtin.inputs}}

Output supported:

{{builtin.outputs}}

Connect a node only to one that takes what it returns. No node reads the file a {{template.label:curio.builtin/data-export}} node writes: a step that needs the same rows takes them from the node that feeds the export.

Number of connections each node accepts into its inputs. A node that accepts more than one takes each connection on its own input circle, and its code reads each through its input chip (`{{inputs.chip:0}}`, `{{inputs.chip:1}}`, ...). To give a node that accepts 1 more than one data unit, output a tuple with multiple values from the previous node:

{{builtin.input_count}}

One output can feed several nodes.
