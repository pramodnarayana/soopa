import { type ApiProblem, MonacoJsonDiffViewer, ReplayPayloadDialog } from '@soopa/ui';
import React, { useEffect, useState } from 'react';
import { useModifyAndReplayMutation } from '../../application/use-trace-queries';
import { ReplayStage, type ReplayStageValue } from '../../domain/enums';
import { extractModifiablePayloadSeed } from '../../domain/replay/derive-replay-eligibility';
import { parseJsonObject } from '../../domain/replay/parse-json-object';
import type { IpTrace } from '../../domain/trace';
import { isReplayStageValue } from '../../domain/type-guards';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { formatReplayStageLabel, stringifyJsonPretty } from '../shared/status-mapping';

export interface ModifyAndReplayModalProps {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  readonly trace: IpTrace;
  readonly modifiableStages: readonly ReplayStageValue[];
  readonly onReplayCreated: (newTraceId: string) => void;
}

export function ModifyAndReplayModal({
  open,
  onOpenChange,
  trace,
  modifiableStages,
  onReplayCreated,
}: ModifyAndReplayModalProps) {
  const defaultStage = modifiableStages[0] ?? ReplayStage.RETRY_INGEST;
  const [selectedStage, setSelectedStage] = useState<ReplayStageValue>(defaultStage);
  const seedJson = stringifyJsonPretty(extractModifiablePayloadSeed(trace, selectedStage));
  const [modifiedText, setModifiedText] = useState<string>(seedJson);
  const [problem, setProblem] = useState<ApiProblem | null>(null);
  const mutation = useModifyAndReplayMutation();

  useEffect(() => {
    setModifiedText(stringifyJsonPretty(extractModifiablePayloadSeed(trace, selectedStage)));
  }, [trace, selectedStage]);

  const parsedCandidate = parseJsonObject(modifiedText);

  const handleExecute = async (): Promise<void> => {
    if (!parsedCandidate.ok) {
      return;
    }
    setProblem(null);
    const res = await mutation.mutateAsync({
      traceId: trace.traceId,
      stage: selectedStage,
      modifiedPayload: parsedCandidate.value,
    });
    if (!res.ok) {
      setProblem(res.error);
      return;
    }
    onOpenChange(false);
    onReplayCreated(res.value.newTraceId);
  };

  const stageOptions = modifiableStages.map((stage) => ({
    value: stage,
    label: formatReplayStageLabel(stage),
  }));

  return (
    <ReplayPayloadDialog
      open={open}
      onOpenChange={onOpenChange}
      stages={stageOptions}
      selectedStage={selectedStage}
      onSelectStage={(val) => {
        if (isReplayStageValue(val)) {
          setSelectedStage(val);
        }
      }}
      alertBanner={<ApiProblemBanner problem={problem} />}
      canSubmit={parsedCandidate.ok}
      isSubmitting={mutation.isPending}
      onSubmit={() => void handleExecute()}
      validationError={
        !parsedCandidate.ok ? (
          <div className="rounded-lg border border-status-critical-border bg-status-critical-bg px-3 py-2 font-mono text-xs text-status-critical-fg">
            JSON Error: {parsedCandidate.reason}
          </div>
        ) : null
      }
    >
      <MonacoJsonDiffViewer
        height={380}
        originalValue={seedJson}
        modifiedValue={modifiedText}
        onModifiedChange={setModifiedText}
      />
    </ReplayPayloadDialog>
  );
}
