import React from 'react';
import {Button, modelActionButtonStyle, ui} from './ui';

/** Each model supplies its own readiness and guarded explicit action. */
export interface ModelTrainingAction {
  disabled: boolean;
  title?: string;
  onClick: () => void;
}

export interface ModelTrainingActionsProps {
  saveLabels: ModelTrainingAction;
  train: ModelTrainingAction;
  apply?: ModelTrainingAction & {running?: boolean};
}

/** Shared controls only: label semantics, jobs and version activation stay with the model. */
export function ModelTrainingActions({saveLabels, train, apply}: ModelTrainingActionsProps) {
  return <div role="group" aria-label="Model training and prediction actions" style={{...ui.row, marginTop: 8}}>
    <Button style={modelActionButtonStyle} disabled={saveLabels.disabled} title={saveLabels.title}
      onClick={saveLabels.onClick}>Save training labels</Button>
    <Button style={modelActionButtonStyle} disabled={train.disabled} title={train.title}
      onClick={train.onClick}>Train Model</Button>
    {apply && <Button style={modelActionButtonStyle} disabled={apply.disabled} title={apply.title}
      onClick={apply.onClick}>{apply.running ? 'Applying model…' : 'Apply model'}</Button>}
  </div>;
}
