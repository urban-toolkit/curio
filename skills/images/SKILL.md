---
name: images
description: >-
  Use this skill when a user asks what a photo, a video, a recording or a raster a node made
  shows, or to check a node's output against its picture. It says which outputs hold pictures, how
  node.output.picture names a file by a row, a column, a list's item and a video's time, how to find
  that row with node.output.read, to say only what a picture shows, how to compare two, how many
  pictures a turn holds, and what a model that takes no pictures gets instead.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
  curio-behaviors: simple-vis
  curio-asks: photo, photos, image, images, frame, frames, video, videos
---
## Images

### Which outputs hold pictures

node.output.picture sees one image a node made. Curio's server draws it, at most 1,600 pixels on a side, from the output node.output.read reads: the node's last result, else the dataflow's saved output. No tab needs to be open. The outputs that hold pictures:

- a collection's photos, videos and recordings, which `curio_load_collection` loads, and the output of every node that keeps its rows;
- the frames a node samples from a video, each a row of its own;
- a segmentation's masks and the photos they were made from;
- a raster a node returned, which no row names: name the node, and part when the raster is one of the inputs a node of several hands on; a picture shows its bands as a thumbnail stretches them.

A row's file is the one a collection's media link in its cells names: the file the user's {{template.label:curio.builtin/vis-simple}} shows for that row. When a cell holds anything else, the tool says what it holds and draws nothing.

### Naming the file

- nodeId: the node whose output holds the row. A {{template.label:curio.builtin/vis-simple}} shows the rows it is given, so name it or the node that feeds it.
- row: the row's position in the output, from 0, as node.output.read gives each row. Read the rows first: its first rows, or for a row further down, its rows by a condition (where, top or values), each of which carries its position.
- column: only when the row names more than one file. A collection's row names its one file in several columns, such as its thumbnail's and its file's links, and those are one file.
- index: one item, from 0, of a cell that holds a list.
- at: a video's time in seconds, from 0 to its duration, for the frame shown at that time. Without it, the picture is the frame the video's poster shows. To see several moments, call again with another at.
- part: one of the inputs a node of several hands on, as a chart or a pool does, from 0, in their order. A list, a tuple or a dict a node returned is one output, and part reaches no item of it.
- area: a part of the picture to look closer at: its left, top, right and bottom sides, each a fraction from 0 to 1 of the picture's width or height, such as [0, 0.25, 0.5, 0.75] for the middle of its left half. That part is drawn from the file's own pixels as large as the whole picture, and both stay in the turn. A raster's part is stretched over its own cells alone, so the same shade stands for another value there than in the whole picture: never compare the two by their shades.

See the whole picture first. Look closer, with area around the thing and a little more, before you read a sign or a banner, name a thing that is small or far away, or say that something cannot be told.

A recording's picture is the spectrogram of its first minute: time runs left to right and pitch upward, and louder sound is brighter, from dark purple to yellow. Only a video takes at.

### Saying what a picture shows

- Say only what the picture shows. Say when something is too small, too dark or too blurred to tell, and never guess what lies outside it.
- Amounts come from the output's columns, with node.output.read: a time, a place, a size or a count the row holds. What is written in the picture, such as a sign or a number on a door, and where it stands, is read off the picture.
- Name the row, and the time for a video, of each picture you describe, and say whether it came from the dataflow's last results or from its saved output, as the result says.
- To compare two images, see each, then say what both show and how they differ, naming each by its row.
- To check a model's output against its photo, such as a segmentation's mask, a detection's boxes or a count, see the photo and read the model's columns for the same row, then say where they agree and where they do not.

### Limits

- A turn sees at most {{pictures.per_turn}} pictures, view.picture's, node.output.picture's and those of the skills together, and every draw counts, even one that brings no picture. Only the latest picture of each file, and of each area of it, stays in the turn, so pick the rows that answer the question before you look.
- A collection's file kept in a bucket or on Hugging Face is drawn only once it is on Curio's server: when the tool says so, tell the user that **Cache files** in the collection's details copies its files there.
- A model that takes no pictures gets what the file says of itself instead (its size, its time, its place, a video's or a recording's duration), or a raster's size, bands and coordinate system, and is told that no picture was sent: answer from that, and say that you did not see the image.
- When a result says no picture can be sent for the rest of the turn, answer from what you read, and say which images you could not see.
