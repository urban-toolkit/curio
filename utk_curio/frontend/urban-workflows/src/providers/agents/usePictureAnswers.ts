/**
 * This tab answers the pictures its dataflow's turns ask of its account's
 * tabs, heard through the room (`agent_turn`, `picture_asked`), whether or
 * not it shows the chat that asked (pictureAnswers). An ask of another
 * account's is no ask of this tab's.
 */
import { useEffect, useRef } from "react";

import { useCollab } from "../CollaborationProvider";
import { useUserContext } from "../userContext";
import { answerPictureAsk, PICTURE_ASKED_EVENT, pictureAskOf } from "./pictureAnswers";
import { AGENT_TURN_EVENT, isTurnEnvelope } from "./turnAsks";

export function usePictureAnswers(projectId: string | null): void {
  const { onRemote } = useCollab();
  const { user } = useUserContext();
  const projectRef = useRef(projectId);
  projectRef.current = projectId;
  const accountRef = useRef<string | null>(null);
  accountRef.current = user?.id != null ? String(user.id) : null;
  useEffect(
    () =>
      onRemote(AGENT_TURN_EVENT, (payload) => {
        if (!isTurnEnvelope(payload) || payload.event !== PICTURE_ASKED_EVENT) return;
        const project = projectRef.current;
        if (!project || payload.projectId !== project) return;
        const ask = pictureAskOf(payload.data);
        if (!ask || accountRef.current === null || ask.account !== accountRef.current) return;
        void answerPictureAsk(project, payload.attachmentId, payload.askId, ask);
      }),
    [onRemote],
  );
}
