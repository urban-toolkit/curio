/**
 * A dataflow on its canvas, with the node system that draws it. The gallery
 * loads this part ahead, once it is idle, so a dataflow opens from there at
 * once.
 */
import "../../registry/nodeSystem";
import React, { useEffect } from "react";

import { DataflowProviders } from "../../components/DataflowProviders";
import { MainCanvas } from "../../components/MainCanvas";
import { loadEditor } from "../../components/editing/Editor";
import { whenIdle } from "../../utils/whenIdle";
import { loadAhead } from "../pageParts";

// The code editor's files follow this part, which the canvas needs first.
void loadEditor();

const CanvasRoute: React.FC = () => {
  // Most people leave a canvas for the gallery.
  useEffect(() => whenIdle(() => void loadAhead("/projects")), []);

  return (
    <DataflowProviders>
      <MainCanvas />
    </DataflowProviders>
  );
};

export default CanvasRoute;
