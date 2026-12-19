import React, {useEffect, useMemo, useState} from 'react';
import {baselineRunId, parseConfig} from './reviewModel';
import {localBackendUrl} from './resourceResolver';
import {WindowReview} from './WindowReview';
import type {NodeData} from './WindowReview';
import {PacketReview, checkReviewPacket, projectedTiles} from './PacketReview';
import bundled from './evidence/candidate-provenance.json';
import manifest from '../manifest.json';

const behaviorName = manifest.id + '/review';
const hint = {margin: 8, color: 'var(--curio-text-secondary)'};
// Match Curio's sandboxArtifactId, including restored and legacy outputs.
function inputReference(input: NodeData['input']): string | undefined {
  if (typeof input === 'string') return input.trim() || undefined;
  if (!input || typeof input !== 'object') return;
  const {path, filename, dataset} = input as {path?: unknown; filename?: unknown; dataset?: unknown};
  for (const ref of [path, filename, dataset]) {
    if (typeof ref === 'string' && ref.trim()) return ref.trim();
  }
}

interface ReviewNodeState {
  code: string;
  setOutput: (output: {code: 'success' | 'error'; content: string}) => void;
}

function useReview(data: NodeData, state: ReviewNodeState) {
  const config = useMemo(() => parseConfig(state.code, bundled, projectedTiles), [state.code]);
  const isBundled = config?.packet.packet === bundled.packet;
  const expected = isBundled ? bundled.baselineRunId : config?.expectedRunId;
  const reference = inputReference(data.input);
  const inline = reference ? undefined : data.input;
  const inlineRun = baselineRunId(inline);
  const [checked, setChecked] = useState<{reference: string; backend: string; runId?: string; failed?: boolean}>();
  const backend = localBackendUrl();

  useEffect(() => {
    let cancelled = false;
    if (backend && expected && reference) {
      const load = host.curio?.fetchData;
      if (!load) {setChecked({reference, backend, failed: true}); return;}
      void load(reference).then(
        response => {if (!cancelled) setChecked({reference, backend, runId: baselineRunId(response)});},
        () => {if (!cancelled) setChecked({reference, backend, failed: true});},
      );
    }
    return () => {cancelled = true;};
  }, [backend, expected, reference]);

  let status = '';
  let settled = true;
  if (!backend) status = 'Open the review with a local Curio page and backend.';
  else if (!config) status = 'Install a frozen Tile2Net review packet matching this workflow and area.';
  else if (isBundled && checkReviewPacket(config)) status = 'This packet does not match the packaged cases or baseline.';
  else if (expected) {
    if (!reference && !inline) {
      status = 'Waiting for the Tile2Net output.';
      settled = false;
    } else if (reference && (checked?.reference !== reference || checked.backend !== backend)) {
      status = 'Checking the Tile2Net baseline…';
      settled = false;
    } else if (reference && checked?.failed) status = 'The Tile2Net output could not be read.';
    else {
      const runId = reference ? checked?.runId : inlineRun;
      if (!runId) status = 'The upstream output has no Tile2Net run ID.';
      else if (runId !== expected) status = 'This review packet belongs to a different Tile2Net run.';
    }
  }
  const setOutput = state.setOutput;
  useEffect(() => {
    // The canvas restores its last browser error until this render settles.
    if (settled) setOutput({code: status ? 'error' : 'success', content: status});
  }, [setOutput, settled, status, reference, inlineRun, expected]);
  return {
    disablePlay: true,
    contentComponent: !status && config
      ? (isBundled ? <PacketReview key={config.packet.packet} config={config} data={data}/> : <WindowReview key={config.packet.packet} config={config} data={data}/>)
      : <p role="status" style={hint}>{status}</p>,
  };
}

interface CurioHost {
  registerBehavior: (name: string, hook: typeof useReview) => void;
  fetchData?: (reference: string) => Promise<unknown>;
}

const host = window as Window & {curio?: CurioHost; __curioPendingPackages__?: ((host: CurioHost) => void)[]};
const register = (curio: CurioHost) => curio.registerBehavior(behaviorName, useReview);
if (host.curio?.registerBehavior) register(host.curio);
else (host.__curioPendingPackages__ ??= []).push(register);
