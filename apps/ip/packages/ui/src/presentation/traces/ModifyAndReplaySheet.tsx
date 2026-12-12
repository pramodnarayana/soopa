import {
  type ApiProblem,
  Button,
  Label,
  MonacoJsonDiffViewer,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from '@soopa/ui';
import { AlertTriangle, Loader2, RotateCcw } from 'lucide-react';
import React, { useState } from 'react';
import { useModifyAndReplayMutation } from '../../application/use-trace-queries';
import { type JsonRecord, ReplayStage, type ReplayStageValue } from '../../domain/enums';
import {
  extractModifiablePayloadSeed,
  isUnhydratedInboundPayload,
} from '../../domain/replay/derive-replay-eligibility';
import { parseJsonObject } from '../../domain/replay/parse-json-object';
import type { IpTrace } from '../../domain/trace';
import { isReplayStageValue } from '../../domain/type-guards';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { formatReplayStageLabel, stringifyJsonPretty } from '../shared/status-mapping';

export interface ModifyAndReplaySheetProps {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  readonly trace: IpTrace;
  readonly modifiableStages: readonly ReplayStageValue[];
  readonly seedCanonicalData?: JsonRecord;
  readonly targetRecordId?: string;
  readonly onHydrateS3?: () => void;
  readonly isHydratingS3?: boolean;
  readonly hydrationProblem?: ApiProblem | null;
  readonly onReplayCreated: (newTraceId: string) => void;
}

export function ModifyAndReplaySheet({
  open,
  onOpenChange,
  trace,
  modifiableStages,
  seedCanonicalData,
  targetRecordId,
  onHydrateS3,
  isHydratingS3 = false,
  hydrationProblem = null,
  onReplayCreated,
}: ModifyAndReplaySheetProps): React.JSX.Element {
  const defaultStage = modifiableStages[0] ?? ReplayStage.RETRY_INGEST;
  const [selectedStage, setSelectedStage] = useState<ReplayStageValue>(defaultStage);
  const seedJson = stringifyJsonPretty(
    extractModifiablePayloadSeed(trace, selectedStage, seedCanonicalData),
  );
  const [modifiedText, setModifiedText] = useState<string>(seedJson);
  const [wasOpen, setWasOpen] = useState<boolean>(open);
  const [wasInboundUnhydrated, setWasInboundUnhydrated] = useState<boolean>(
    isUnhydratedInboundPayload(trace),
  );
  const [problem, setProblem] = useState<ApiProblem | null>(null);
  const mutation = useModifyAndReplayMutation();

  const isSelectedStageUnhydrated =
    selectedStage === ReplayStage.RETRY_INGEST && isUnhydratedInboundPayload(trace);

  // Re-seed draft strictly when transitioning closed -> open so background React Query
  // refetches never clobber active operator edits. Also re-seed once when S3 hydration completes.
  if (open && !wasOpen) {
    const initialStage = modifiableStages[0] ?? ReplayStage.RETRY_INGEST;
    setWasOpen(true);
    setSelectedStage(initialStage);
    setWasInboundUnhydrated(isUnhydratedInboundPayload(trace));
    setModifiedText(
      stringifyJsonPretty(extractModifiablePayloadSeed(trace, initialStage, seedCanonicalData)),
    );
    setProblem(null);
  } else if (!open && wasOpen) {
    setWasOpen(false);
  } else if (open && wasInboundUnhydrated && !isUnhydratedInboundPayload(trace)) {
    setWasInboundUnhydrated(false);
    if (selectedStage === ReplayStage.RETRY_INGEST) {
      setModifiedText(
        stringifyJsonPretty(
          extractModifiablePayloadSeed(trace, ReplayStage.RETRY_INGEST, seedCanonicalData),
        ),
      );
    }
  }

  const parsedCandidate = parseJsonObject(modifiedText);

  const handleStageChange = (value: string): void => {
    if (!isReplayStageValue(value)) {
      return;
    }
    setSelectedStage(value);
    setModifiedText(
      stringifyJsonPretty(extractModifiablePayloadSeed(trace, value, seedCanonicalData)),
    );
    setProblem(null);
  };

  const handleExecute = async (): Promise<void> => {
    if (!parsedCandidate.ok || isSelectedStageUnhydrated) {
      return;
    }
    setProblem(null);
    const res = await mutation.mutateAsync({
      traceId: trace.traceId,
      stage: selectedStage,
      modifiedPayload: parsedCandidate.value,
      targetRecordId: selectedStage === ReplayStage.RETRY_STITCH ? targetRecordId : undefined,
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
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side="right"
        className="flex w-full flex-col gap-4 overflow-y-auto sm:max-w-3xl"
      >
        <SheetHeader>
          <SheetTitle>Modify &amp; Replay Payload Studio</SheetTitle>
          <SheetDescription>
            Edit the stage payload JSON and dispatch an auditable child replay trace for{' '}
            <span className="font-mono text-foreground">{trace.traceId}</span>.
          </SheetDescription>
        </SheetHeader>

        <ApiProblemBanner problem={problem ?? hydrationProblem} />

        <div className="space-y-1.5">
          <Label htmlFor="modify-replay-stage">Target Replay Stage</Label>
          <Select value={selectedStage} onValueChange={handleStageChange}>
            <SelectTrigger id="modify-replay-stage" aria-label="Target replay stage">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {stageOptions.map((opt) => (
                <SelectItem key={opt.value} value={opt.value}>
                  {opt.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <div className="min-h-0 flex-1 space-y-2">
          {isSelectedStageUnhydrated ? (
            <div
              role="alert"
              className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-status-warning-border bg-status-warning-bg px-3 py-2.5 text-xs text-status-warning-fg"
            >
              <div className="flex items-start gap-2">
                <AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
                <span>
                  Inbound payload is offloaded to S3 and not yet hydrated. Load the S3 payload
                  before editing or executing a modified ingest replay.
                </span>
              </div>
              {onHydrateS3 ? (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  className="h-7 gap-1.5 text-xs"
                  disabled={isHydratingS3}
                  onClick={onHydrateS3}
                >
                  {isHydratingS3 ? (
                    <Loader2 aria-hidden="true" className="h-3.5 w-3.5 animate-spin" />
                  ) : null}
                  <span>{isHydratingS3 ? 'Loading S3 Payload...' : 'Load S3 Payload'}</span>
                </Button>
              ) : null}
            </div>
          ) : (
            <>
              <MonacoJsonDiffViewer
                height={420}
                originalValue={seedJson}
                modifiedValue={modifiedText}
                onModifiedChange={setModifiedText}
              />
              {!parsedCandidate.ok ? (
                <div className="rounded-lg border border-status-critical-border bg-status-critical-bg px-3 py-2 font-mono text-xs text-status-critical-fg">
                  JSON Error: {parsedCandidate.reason}
                </div>
              ) : null}
            </>
          )}
        </div>

        <SheetFooter className="border-t border-border pt-4">
          <Button
            type="button"
            variant="outline"
            onClick={() => onOpenChange(false)}
            disabled={mutation.isPending}
          >
            Cancel
          </Button>
          <Button
            type="button"
            disabled={!parsedCandidate.ok || isSelectedStageUnhydrated || mutation.isPending}
            onClick={() => void handleExecute()}
            className="gap-1.5"
          >
            {mutation.isPending ? (
              <Loader2 aria-hidden="true" className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <RotateCcw aria-hidden="true" className="h-3.5 w-3.5" />
            )}
            <span>{mutation.isPending ? 'Dispatching Replay...' : 'Execute Modified Replay'}</span>
          </Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}
