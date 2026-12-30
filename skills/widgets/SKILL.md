---
name: widgets
description: >-
  Use this skill when a node declares, places or changes a widget, such as a threshold, a year or
  a dataset the user sets without editing code, or when several nodes share one value. It says how
  a node declares its widgets, how its code or spec places each by its reference, what a dataset
  widget holds, and how new values reach a node already on the canvas.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
  curio-behaviors: code data-export data-summary edit-features vega autk-grammar
---
## Widgets

A widget is a value a node's code reads that the user sets in the node's Widgets tab without editing the code: a threshold, a factor, a season, a list of years. A node declares at most {{widgets.max}} widgets in "metadata"."widgets", shaped as the Trill schema shows. Each has a "name" matching {{widgets.name_pattern}}, unique, never inputs or input_<k>; a "type" ({{widgets.kinds}}); a "label" of up to {{widgets.label_chars}} characters; a "default"; and "options" where its type takes them: "choices" for a choice, a checkbox group or a multi-select, "display" ("dropdown" or "radio") for a choice, and "min", "max", "step" and "units" for a number or a slider, which needs "min" and "max". A date is "YYYY-MM-DD", a datetime "YYYY-MM-DDTHH:mm:ss", a location {"lat": ..., "lon": ...}, a range [low, high], and a value up to {{widgets.value_chars}} characters as JSON.

The node's code or spec places each widget where its value is used, as its reference: `{{widgets.reference:threshold}}` for the widget named threshold. A run replaces the reference with the widget's value ("value" once the user set one, else "default"). On its own a reference becomes a value of the code's language: a number, a quoted text, a list, true or false. Inside a quoted text it becomes the value's text. Never type a widget's value into the code in its place, and never place a reference to a widget the node does not declare.

A dataset widget's value is the id of a Data Catalog dataset, layer group or collection, empty until a file or a dataset is dropped on its node; its reference becomes that id as a quoted text, so `curio_load_data({{widgets.reference:data}})` loads it. A run refuses code that reads an empty one. An input can pick the id, never code: "pickedBy" is input_0, or input_0.key for a key of its dict, and "choices" maps each text to an id. Change what the node on that input returns, never this widget's value.

A choice on a Python node can follow the data: "choicesFrom" names an input as "pickedBy" does, in place of "choices", and the node on that input returns the list of texts to pick from, a number as str() of it. A run stops at a value the list lacks, and a change to one is refused with the first texts it has: pick among those. Have the list start with a text that is right for any data, such as "all of them", and make that the default.

A value several nodes read is a widget on one {{template.label:curio.builtin/python-computation}} node that returns it, wired into each reader.

Only a node whose type has a Widgets tab holds widgets. A plan or a node.create that gives one to any other, such as a {{template.label:curio.builtin/edit-features}}, is refused: the widget goes on a step of its own, a {{template.label:curio.builtin/python-computation}} node whose code places it and changes the rows on their way into or out of that node.

A new node of a template that declares widgets starts with them: in a plan or a node.create, give one its name, its type and its value, and it keeps the template's default and options, which the value must fit. A duplicate's values may set them too.

A node already on the canvas takes new widget values through node.settings.write: its "widgets" maps each widget's name to the new value, which must fit the widget's type and options, and the node's code stays as it was. To change a value a node uses, look first for a widget that holds it, on the node or on one that feeds it, and set that one. A new widget, for a value none holds, comes with new code: the code a node.content.generate run writes, a Solve's among them, declares each widget it reads that the node does not hold, and they land, are refused and are undone together. A chart's or a map's spec declares none: it reads only the widgets its node holds. Otherwise the user adds one in the node's Widgets tab; a {{template.label:curio.builtin/vis-simple}} lacking "time_column" takes it with the value.

After a plan lands, its result names the widgets each new node holds, or says none holds one. Tell the user of a widget only when a result names it or a node lists it: an intent that mentions a widget declares none.
