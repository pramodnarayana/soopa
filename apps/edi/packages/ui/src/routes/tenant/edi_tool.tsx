import { ApiErrorCode, ApiProblemError } from '@soopa/ui';
import { Badge } from '@soopa/ui/components/ui/badge';
import {
  SegmentedControl,
  type SegmentedControlOption,
} from '@soopa/ui/components/ui/segmented-control';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@soopa/ui/components/ui/select';
import { useMutation } from '@tanstack/react-query';
import { createRoute } from '@tanstack/react-router';
import { AlertTriangle, CheckCircle, Copy, FileCode, Trash2 } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { CodeViewer } from '../../components/ui/code-viewer';
import { EdiEditorPane } from '../../components/ui/edi-editor-pane';
import { useUcpNetwork } from '../../contexts/UcpNetworkContext';
import { EdiDocumentViewer } from '../../features/edi_document/EdiDocumentViewer';
import type { EdiDocumentMetadataHint } from '../../features/edi_document/types';
import { useToast } from '../../hooks/use-toast';
import { Route as appRoute } from '../tenant';
import {
  type EdiToolApiPayloadFormat,
  type EdiToolInputFormat,
  type EdiToolOutputFormat,
  type EdiToolTransformResponse,
  type EdiToolTransformVariables,
  formatDetectedSpecBadge,
  getAvailableVersionsForStandard,
  inferJsonInputStandard,
  inferJsonInputVersion,
  parseTransformSuccessResult,
  resolveCopyableOutput,
} from './-components/ediToolHelpers';

function useDebounce<T>(value: T, delay: number): T {
  const [debouncedValue, setDebouncedValue] = useState<T>(value);
  useEffect(() => {
    const handler = setTimeout(() => {
      setDebouncedValue(value);
    }, delay);
    return () => {
      clearTimeout(handler);
    };
  }, [value, delay]);
  return debouncedValue;
}

export const Route = createRoute({
  getParentRoute: () => appRoute,
  path: '/edi_tool',
  component: EdiToolPage,
});

const INPUT_FORMAT_OPTIONS: readonly SegmentedControlOption<EdiToolInputFormat>[] = [
  { value: 'EDI', label: 'EDI Input' },
  { value: 'JSON', label: 'JSON Input' },
];

const EDI_OUTPUT_FORMAT_OPTIONS: readonly SegmentedControlOption<EdiToolOutputFormat>[] = [
  { value: 'Document', label: 'Document' },
  { value: 'Business JSON', label: 'Business JSON' },
  { value: 'JSON', label: 'EDI JSON' },
  { value: 'API Payload', label: 'API Payload' },
];

const JSON_OUTPUT_FORMAT_OPTIONS: readonly SegmentedControlOption<EdiToolOutputFormat>[] = [
  { value: 'Document', label: 'Document' },
  { value: 'EDI', label: 'EDI Output' },
];

const API_PAYLOAD_FORMAT_OPTIONS: readonly SegmentedControlOption<EdiToolApiPayloadFormat>[] = [
  { value: 'EDI_JSON', label: 'EDI JSON' },
  { value: 'BUSINESS_JSON', label: 'Business JSON' },
];

type DocumentAst = Record<string, unknown> | unknown[];

function isDocumentAst(value: unknown): value is DocumentAst {
  return typeof value === 'object' && value !== null;
}

function extractMetaValidationErrors(metaField: unknown, fallback: string[]): string[] {
  if (!isDocumentAst(metaField) || Array.isArray(metaField)) {
    return fallback;
  }
  const raw = metaField.validation_errors;
  return Array.isArray(raw) ? raw.map(String) : fallback;
}

function parseDocumentAst(
  inputFormat: EdiToolInputFormat,
  sourceData: string,
  validationErrors: string[],
):
  | { readonly kind: 'empty' }
  | { readonly kind: 'error' }
  | {
      readonly kind: 'ready';
      readonly ast: DocumentAst;
      readonly errors: string[];
    } {
  if (!sourceData.trim()) {
    return { kind: 'empty' };
  }

  try {
    const parsedData = JSON.parse(sourceData) as unknown;
    if (!isDocumentAst(parsedData)) {
      return { kind: 'error' };
    }
    if (
      inputFormat === 'EDI' &&
      !Array.isArray(parsedData) &&
      typeof parsedData.status === 'string' &&
      parsedData.data === undefined &&
      parsedData.payload === undefined
    ) {
      return { kind: 'error' };
    }

    if (!Array.isArray(parsedData)) {
      const dataField = parsedData.data;
      const payloadField = parsedData.payload;
      const metaErrors = extractMetaValidationErrors(parsedData.meta, validationErrors);

      if (inputFormat === 'JSON' && isDocumentAst(dataField)) {
        return {
          kind: 'ready',
          ast: dataField,
          errors: metaErrors,
        };
      }

      if (inputFormat === 'JSON' && isDocumentAst(payloadField)) {
        return {
          kind: 'ready',
          ast: payloadField,
          errors: validationErrors,
        };
      }
    }

    return { kind: 'ready', ast: parsedData, errors: validationErrors };
  } catch {
    return { kind: 'error' };
  }
}

function EdiDocumentContainer({
  inputFormat,
  inputPayload,
  outputResult,
  normalizedEdiJson,
  validationErrors,
  isTransformPending,
  metadata,
}: {
  readonly inputFormat: EdiToolInputFormat;
  readonly inputPayload: string;
  readonly outputResult: string;
  readonly normalizedEdiJson: string;
  readonly validationErrors: string[];
  readonly isTransformPending?: boolean;
  readonly metadata?: EdiDocumentMetadataHint;
}) {
  const activeJsonSource =
    inputFormat === 'JSON' ? normalizedEdiJson || inputPayload : outputResult;
  const resolved = useMemo(
    () => parseDocumentAst(inputFormat, activeJsonSource, validationErrors),
    [inputFormat, activeJsonSource, validationErrors],
  );

  if (
    resolved.kind === 'empty' ||
    (inputFormat === 'JSON' && isTransformPending && resolved.kind === 'error')
  ) {
    if (inputFormat === 'JSON' && inputPayload.trim() && isTransformPending) {
      return <div className="p-4 text-sm text-muted-foreground">Preparing EDI document…</div>;
    }
    if (inputFormat === 'JSON' && validationErrors.length > 0) {
      return (
        <div className="p-4 text-sm font-medium text-[var(--status-critical-fg)]">
          Resolve JSON validation errors to view the EDI document.
        </div>
      );
    }
    return <div className="p-4 text-sm text-muted-foreground">No data to display.</div>;
  }

  if (resolved.kind === 'error') {
    return (
      <div className="p-4 text-sm font-medium text-[var(--status-critical-fg)]">
        Could not parse JSON for document viewing.
      </div>
    );
  }

  return (
    <div className="min-h-0 flex-1 overflow-y-auto p-4">
      <EdiDocumentViewer
        data={resolved.ast}
        validationErrors={resolved.errors}
        metadata={metadata}
      />
    </div>
  );
}

function EdiCodeViewer({
  language,
  value,
  validationErrors,
}: {
  readonly language: 'edi' | 'json';
  readonly value: string;
  readonly validationErrors: string[];
}) {
  return (
    <div className="relative flex h-full w-full flex-col">
      {validationErrors.length > 0 ? (
        <div
          role="alert"
          className="shrink-0 border-b border-[var(--status-critical-border)] bg-[var(--status-critical-bg)] p-3 text-[var(--status-critical-fg)]"
        >
          <div className="mb-1.5 flex items-center gap-2 text-xs font-semibold">
            <AlertTriangle aria-hidden="true" className="h-4 w-4 shrink-0" />
            <span>Validation Errors</span>
          </div>
          <ul className="max-h-32 list-inside list-disc space-y-1 overflow-y-auto text-xs font-medium">
            {validationErrors.map((err, i) => (
              <li key={i}>{err}</li>
            ))}
          </ul>
        </div>
      ) : null}
      <div className="min-h-0 flex-1">
        <CodeViewer
          height="100%"
          language={language}
          value={value}
          className="rounded-none border-0"
        />
      </div>
    </div>
  );
}

function EdiOutputViewer({
  outputFormat,
  inputFormat,
  inputPayload,
  outputResult,
  apiPayload,
  businessJson,
  businessApiPayload,
  normalizedEdiJson,
  apiPayloadFormat,
  onApiPayloadFormatChange,
  validationErrors,
  isTransformPending,
  metadata,
}: {
  readonly outputFormat: EdiToolOutputFormat;
  readonly inputFormat: EdiToolInputFormat;
  readonly inputPayload: string;
  readonly outputResult: string;
  readonly apiPayload: string;
  readonly businessJson: string;
  readonly businessApiPayload: string;
  readonly normalizedEdiJson: string;
  readonly apiPayloadFormat: EdiToolApiPayloadFormat;
  readonly onApiPayloadFormatChange: (format: EdiToolApiPayloadFormat) => void;
  readonly validationErrors: string[];
  readonly isTransformPending?: boolean;
  readonly metadata?: EdiDocumentMetadataHint;
}) {
  if (outputFormat === 'Document') {
    return (
      <EdiDocumentContainer
        inputFormat={inputFormat}
        inputPayload={inputPayload}
        outputResult={outputResult}
        normalizedEdiJson={normalizedEdiJson}
        validationErrors={validationErrors}
        isTransformPending={isTransformPending}
        metadata={metadata}
      />
    );
  }

  if (outputFormat === 'Business JSON') {
    if (!businessJson && validationErrors.length === 0) {
      return (
        <div className="flex h-full items-center justify-center p-6 text-center text-sm text-muted-foreground">
          {outputResult
            ? 'Canonical Business JSON is not yet supported for this transaction type.'
            : 'Paste an EDI payload to generate Canonical Business JSON.'}
        </div>
      );
    }
    return (
      <EdiCodeViewer language="json" value={businessJson} validationErrors={validationErrors} />
    );
  }

  if (outputFormat === 'API Payload') {
    const activeApiPayload = apiPayloadFormat === 'BUSINESS_JSON' ? businessApiPayload : apiPayload;
    return (
      <div className="flex h-full w-full flex-col">
        <div className="flex shrink-0 items-center justify-between border-b border-border bg-muted/30 px-4 py-1.5">
          <span className="text-xs font-medium text-muted-foreground">Payload Format</span>
          <SegmentedControl
            value={apiPayloadFormat}
            onChange={onApiPayloadFormatChange}
            ariaLabel="API payload format"
            options={API_PAYLOAD_FORMAT_OPTIONS}
          />
        </div>
        <div className="min-h-0 flex-1">
          {!activeApiPayload && validationErrors.length === 0 ? (
            <div className="flex h-full items-center justify-center p-6 text-center text-sm text-muted-foreground">
              {apiPayloadFormat === 'BUSINESS_JSON'
                ? outputResult
                  ? 'Business JSON API Payload is only generated for supported homogeneous single-type interchanges.'
                  : 'Paste an EDI payload to generate a Business JSON outbound API payload.'
                : outputResult
                  ? 'API Payload is only generated for homogeneous single-type interchanges.'
                  : 'Paste an EDI payload to generate an outbound API payload.'}
            </div>
          ) : (
            <EdiCodeViewer
              language="json"
              value={activeApiPayload}
              validationErrors={validationErrors}
            />
          )}
        </div>
      </div>
    );
  }

  return (
    <EdiCodeViewer
      language={outputFormat === 'EDI' ? 'edi' : 'json'}
      value={outputResult}
      validationErrors={validationErrors}
    />
  );
}

export function EdiToolPage() {
  const [inputFormat, setInputFormat] = useState<EdiToolInputFormat>('EDI');
  const [outputFormat, setOutputFormat] = useState<EdiToolOutputFormat>('JSON');
  const [targetVersion, setTargetVersion] = useState<string>('005010');

  const [inputPayload, setInputPayload] = useState('');
  const debouncedPayload = useDebounce(inputPayload, 500);

  const [outputResult, setOutputResult] = useState('');
  const [apiPayload, setApiPayload] = useState('');
  const [businessJson, setBusinessJson] = useState('');
  const [businessApiPayload, setBusinessApiPayload] = useState('');
  const [normalizedEdiJson, setNormalizedEdiJson] = useState('');
  const [apiPayloadFormat, setApiPayloadFormat] = useState<EdiToolApiPayloadFormat>('EDI_JSON');
  const [validationErrors, setValidationErrors] = useState<string[]>([]);
  const [isValid, setIsValid] = useState<boolean | null>(null);
  const [detectedStandard, setDetectedStandard] = useState<string | null>(null);
  const [detectedVersion, setDetectedVersion] = useState<string | null>(null);
  const [detectedTransactionType, setDetectedTransactionType] = useState<string | null>(null);

  const { toast } = useToast();
  const api = useUcpNetwork();

  const jsonStandard = inferJsonInputStandard(inputPayload);
  const requestStandard: 'x12' | 'edifact' = jsonStandard === 'EDIFACT' ? 'edifact' : 'x12';
  const versionOptions = getAvailableVersionsForStandard(jsonStandard);
  const resolvedTargetVersion = versionOptions.includes(targetVersion)
    ? targetVersion
    : (versionOptions[0] ?? '005010');
  const isDebouncePending = inputPayload.trim().length > 0 && inputPayload !== debouncedPayload;

  const resetOutputState = () => {
    setOutputResult('');
    setApiPayload('');
    setBusinessJson('');
    setBusinessApiPayload('');
    setNormalizedEdiJson('');
    setValidationErrors([]);
    setIsValid(null);
    setDetectedStandard(null);
    setDetectedVersion(null);
    setDetectedTransactionType(null);
  };

  const transformMutation = useMutation({
    mutationFn: async (variables: EdiToolTransformVariables) => {
      const response = await api.post<EdiToolTransformResponse>('/edi-tools/transform', {
        action: variables.action,
        payload: variables.payload,
        ...(variables.standard ? { standard: variables.standard } : {}),
        ...(variables.version ? { version: variables.version } : {}),
      });
      return { data: response.data, variables };
    },
    onSuccess: ({ data, variables }) => {
      const currentAction = inputFormat === 'EDI' ? 'EDI_TO_JSON' : 'JSON_TO_EDI';
      if (
        variables.payload !== debouncedPayload ||
        variables.action !== currentAction ||
        (currentAction === 'JSON_TO_EDI' &&
          (variables.version !== resolvedTargetVersion || variables.standard !== requestStandard))
      ) {
        return;
      }

      const parsed = parseTransformSuccessResult(data);
      setIsValid(data.valid);
      setValidationErrors(parsed.validationErrors);
      setOutputResult(parsed.outputResult);
      setApiPayload(parsed.apiPayload);
      setBusinessJson(parsed.businessJson);
      setBusinessApiPayload(parsed.businessApiPayload);
      setNormalizedEdiJson(parsed.normalizedEdiJson);
      setDetectedStandard(parsed.detectedStandard);
      setDetectedVersion(parsed.detectedVersion);
      setDetectedTransactionType(parsed.detectedTransactionType);
    },
    onError: (error: Error, variables: EdiToolTransformVariables) => {
      const currentAction = inputFormat === 'EDI' ? 'EDI_TO_JSON' : 'JSON_TO_EDI';
      if (
        variables.payload !== debouncedPayload ||
        variables.action !== currentAction ||
        (currentAction === 'JSON_TO_EDI' &&
          (variables.version !== resolvedTargetVersion || variables.standard !== requestStandard))
      ) {
        return;
      }

      const isClientValidationError =
        error instanceof ApiProblemError &&
        (error.problem.code === ApiErrorCode.BAD_REQUEST ||
          error.problem.code === ApiErrorCode.VALIDATION_ERROR);
      const errorDetail = error instanceof ApiProblemError ? error.problem.message : error.message;

      setValidationErrors(isClientValidationError ? [errorDetail] : []);
      setIsValid(false);
      setApiPayload('');
      setBusinessJson('');
      setBusinessApiPayload('');
      setNormalizedEdiJson('');
      setDetectedStandard(null);
      setDetectedVersion(null);
      setDetectedTransactionType(null);
      setOutputResult(errorDetail);

      if (!isClientValidationError) {
        toast({
          title: 'API Error',
          description: errorDetail || 'Failed to communicate with the EDI tool endpoint.',
          variant: 'destructive',
        });
      }
    },
  });

  const { mutate: runTransform } = transformMutation;

  useEffect(() => {
    if (!debouncedPayload.trim() || inputPayload !== debouncedPayload) {
      return;
    }
    runTransform({
      action: inputFormat === 'EDI' ? 'EDI_TO_JSON' : 'JSON_TO_EDI',
      payload: debouncedPayload,
      standard: inputFormat === 'JSON' ? requestStandard : undefined,
      version: inputFormat === 'JSON' ? resolvedTargetVersion : undefined,
    });
  }, [
    debouncedPayload,
    inputFormat,
    inputPayload,
    requestStandard,
    resolvedTargetVersion,
    runTransform,
  ]);

  const handleCopy = async (text: string, paneName: string) => {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      toast({
        title: `${paneName} copied`,
        variant: 'success',
      });
    } catch {
      toast({
        title: 'Error',
        description: 'Failed to copy to clipboard.',
        variant: 'destructive',
      });
    }
  };

  const detectedSpecLabel = formatDetectedSpecBadge(
    detectedStandard,
    detectedVersion,
    detectedTransactionType,
  );
  const viewerMetadata = useMemo<EdiDocumentMetadataHint>(
    () => ({
      standard: detectedStandard,
      version: detectedVersion,
      transactionType: detectedTransactionType,
    }),
    [detectedStandard, detectedVersion, detectedTransactionType],
  );
  const copyTarget = resolveCopyableOutput(
    outputFormat,
    outputResult,
    apiPayload,
    businessJson,
    businessApiPayload,
    apiPayloadFormat,
  );

  return (
    <div className="flex flex-col space-y-4 lg:h-[calc(100vh-8rem)]">
      <div className="flex flex-col justify-between gap-4 border-b border-border pb-4 sm:flex-row sm:items-center">
        <h2 className="flex items-center gap-3 text-3xl font-extrabold tracking-tight text-foreground">
          <FileCode aria-hidden="true" className="h-7 w-7 text-primary" />
          EDI Tool
        </h2>
      </div>

      <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Left Pane (Input) */}
        <div className="flex flex-col overflow-hidden rounded-xl border border-border bg-card shadow-sm">
          <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border bg-muted/50 px-4 py-2.5">
            <div className="flex items-center gap-2">
              <SegmentedControl
                value={inputFormat}
                ariaLabel="EDI tool input format"
                options={INPUT_FORMAT_OPTIONS}
                onChange={(nextFormat) => {
                  if (nextFormat === inputFormat) return;
                  resetOutputState();
                  setInputFormat(nextFormat);
                  if (nextFormat === 'EDI') {
                    setOutputFormat((prev) =>
                      prev === 'Document' || prev === 'Business JSON' ? prev : 'JSON',
                    );
                  } else {
                    const inferredVer = inferJsonInputVersion(inputPayload);
                    if (inferredVer) {
                      setTargetVersion(inferredVer);
                    }
                    setOutputFormat((prev) => (prev === 'Document' ? 'Document' : 'EDI'));
                  }
                }}
              />

              {inputFormat === 'JSON' ? (
                <Select value={resolvedTargetVersion} onValueChange={setTargetVersion}>
                  <SelectTrigger
                    aria-label="Target EDI Version"
                    className="h-8 w-auto min-w-[148px] bg-background font-mono text-xs"
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {versionOptions.map((ver) => (
                      <SelectItem key={ver} value={ver} className="font-mono text-xs">
                        {jsonStandard} · {ver}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              ) : null}
            </div>

            <div className="flex items-center gap-1">
              {transformMutation.isPending ? (
                <span className="mr-2 animate-pulse text-xs font-medium text-muted-foreground">
                  Processing...
                </span>
              ) : null}
              <button
                type="button"
                aria-label="Clear Input"
                disabled={!inputPayload}
                onClick={() => {
                  setInputPayload('');
                  resetOutputState();
                }}
                className="flex items-center justify-center rounded-md p-1.5 text-muted-foreground transition-colors hover:bg-muted hover:text-destructive disabled:pointer-events-none disabled:opacity-40"
                title="Clear Input"
              >
                <Trash2 aria-hidden="true" className="h-4 w-4" />
              </button>
              <button
                type="button"
                aria-label="Copy Input"
                disabled={!inputPayload}
                onClick={() => void handleCopy(inputPayload, 'Input')}
                className="flex items-center justify-center rounded-md p-1.5 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:pointer-events-none disabled:opacity-40"
                title="Copy Input"
              >
                <Copy aria-hidden="true" className="h-4 w-4" />
              </button>
            </div>
          </div>
          <EdiEditorPane
            value={inputPayload}
            onChange={(value: string) => {
              const trimmed = value.trim();
              if (!trimmed) {
                resetOutputState();
              } else if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
                try {
                  JSON.parse(value);
                  if (inputFormat === 'EDI') {
                    resetOutputState();
                    setInputFormat('JSON');
                    setOutputFormat((prev) => (prev === 'Document' ? 'Document' : 'EDI'));
                  }
                  const inferredVer = inferJsonInputVersion(value);
                  if (inferredVer) {
                    setTargetVersion(inferredVer);
                  }
                } catch {
                  // Partial JSON while typing.
                }
              }
              setInputPayload(value);
            }}
            language={inputFormat === 'EDI' ? 'edi' : 'json'}
          />
        </div>

        {/* Right Pane (Output) */}
        <div className="flex flex-col overflow-hidden rounded-xl border border-border bg-card shadow-sm">
          <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border bg-muted/50 px-4 py-2.5">
            <SegmentedControl
              value={outputFormat}
              onChange={setOutputFormat}
              ariaLabel="EDI tool output format"
              options={
                inputFormat === 'EDI' ? EDI_OUTPUT_FORMAT_OPTIONS : JSON_OUTPUT_FORMAT_OPTIONS
              }
            />

            <div className="flex items-center gap-2">
              {detectedSpecLabel ? (
                <Badge variant="outline" className="font-mono text-[11px]">
                  {detectedSpecLabel}
                </Badge>
              ) : null}

              {isValid === true ? (
                <div className="flex items-center gap-1.5 rounded-full border border-[var(--status-healthy-border)] bg-[var(--status-healthy-bg)] px-2.5 py-1 text-[var(--status-healthy-fg)]">
                  <CheckCircle className="h-3.5 w-3.5" />
                  <span className="text-xs font-bold tracking-wider uppercase">Valid</span>
                </div>
              ) : null}
              {isValid === false ? (
                <div className="flex items-center gap-1.5 rounded-full border border-[var(--status-critical-border)] bg-[var(--status-critical-bg)] px-2.5 py-1 text-[var(--status-critical-fg)]">
                  <AlertTriangle className="h-3.5 w-3.5" />
                  <span className="text-xs font-bold tracking-wider uppercase">Error</span>
                </div>
              ) : null}

              <div className="flex items-center gap-1 border-l border-border pl-2">
                <button
                  type="button"
                  aria-label="Clear All"
                  disabled={
                    !inputPayload &&
                    !outputResult &&
                    !apiPayload &&
                    !businessJson &&
                    !businessApiPayload &&
                    !normalizedEdiJson &&
                    validationErrors.length === 0
                  }
                  onClick={() => {
                    setInputPayload('');
                    resetOutputState();
                  }}
                  className="flex items-center justify-center rounded-md p-1.5 text-muted-foreground transition-colors hover:bg-muted hover:text-destructive disabled:pointer-events-none disabled:opacity-40"
                  title="Clear All"
                >
                  <Trash2 aria-hidden="true" className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  aria-label={`Copy ${copyTarget.label}`}
                  disabled={!copyTarget.content}
                  onClick={() => void handleCopy(copyTarget.content, copyTarget.label)}
                  className="flex items-center justify-center rounded-md p-1.5 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:pointer-events-none disabled:opacity-40"
                  title={`Copy ${copyTarget.label}`}
                >
                  <Copy aria-hidden="true" className="h-4 w-4" />
                </button>
              </div>
            </div>
          </div>
          <div className="flex min-h-0 flex-1 flex-col bg-card p-0">
            <EdiOutputViewer
              outputFormat={outputFormat}
              inputFormat={inputFormat}
              inputPayload={inputPayload}
              outputResult={outputResult}
              apiPayload={apiPayload}
              businessJson={businessJson}
              businessApiPayload={businessApiPayload}
              normalizedEdiJson={normalizedEdiJson}
              apiPayloadFormat={apiPayloadFormat}
              onApiPayloadFormatChange={setApiPayloadFormat}
              validationErrors={validationErrors}
              isTransformPending={
                inputFormat === 'JSON' && (isDebouncePending || transformMutation.isPending)
              }
              metadata={viewerMetadata}
            />
          </div>
        </div>
      </div>
    </div>
  );
}
