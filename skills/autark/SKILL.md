---
name: autark
description: >-
  Use this skill when writing or changing an Autark node's document, the JSON that loads map data,
  computes over its layers, and draws maps and plots. It gives what the Autark grammar Curio ships
  requires: the families a document names, how it reads the node's inputs as layers, and what each
  part requires.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
  curio-behaviors: autk-grammar
  curio-refusals: document-invalid
---
## Autark documents

{{autk.grammar}}

When a document links a map and a plot, say in the reply that a selection in one highlights the other.
