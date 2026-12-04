import { Button, cn, MonacoCodeEditor, MonacoFileToolbarVisibility } from '@soopa/ui';
import { Code2, RotateCcw } from 'lucide-react';
import React, { useState } from 'react';
import { toast } from 'sonner';
import { inferSchemaFromSampleJson, type TargetSchemaField } from '../../domain/field-mapping';

export interface DestinationSchemaMonacoEditorProps {
  readonly value: string;
  readonly onChange: (val: string) => void;
  readonly onApply?: (fields: readonly TargetSchemaField[]) => void;
  readonly onClear?: () => void;
  readonly height?: number | string;
  readonly className?: string;
  readonly cornerPlaceholder?: string;
}

/**
 * Reusable Monaco Editor for Destination Schema / Wire Contract backed by
 * `@soopa/ui`'s standardized `MonacoCodeEditor` file upload & drag-and-drop workflow.
 */
export function DestinationSchemaMonacoEditor({
  value,
  onChange,
  onApply,
  onClear,
  height = 320,
  className = '',
  cornerPlaceholder = 'Paste or Drag & Drop Destination JSON Contract / Sample Payload...',
}: DestinationSchemaMonacoEditorProps) {
  const [uploadedFileName, setUploadedFileName] = useState<string | null>(null);

  const handleFormatJson = () => {
    if (!value || !value.trim()) {
      return;
    }
    try {
      const parsed = JSON.parse(value);
      onChange(JSON.stringify(parsed, null, 2));
      toast.success('JSON formatted.');
    } catch {
      toast.error('Cannot format invalid JSON syntax.');
    }
  };

  const handleClear = () => {
    setUploadedFileName(null);
    onChange('');
    onClear?.();
    toast.info('Cleared editor.');
  };

  const hasContent = Boolean(value && value.trim());

  return (
    <div
      className={cn(
        'flex flex-col overflow-hidden rounded-xl border border-border bg-card',
        className,
      )}
    >
      <MonacoCodeEditor
        value={value}
        onChange={onChange}
        language="json"
        height={height}
        fontSize={13}
        cornerPlaceholder={hasContent ? undefined : cornerPlaceholder}
        className="rounded-none border-0"
        fileUpload={{
          accept: '.json,.schema.json,application/json',
          maxBytes: 1_048_576,
          buttonLabel: uploadedFileName ? 'Replace .json' : 'Upload .json',
          statusText: uploadedFileName,
          toolbarVisibility: MonacoFileToolbarVisibility.ALWAYS,
          transformLoadedFile: (rawText, file) => {
            const res = inferSchemaFromSampleJson(rawText);
            if (res.error) {
              toast.error(`Loaded ${file.name}, but JSON syntax is invalid.`);
              return { ok: true, content: rawText };
            }
            toast.success(`Loaded ${file.name} (${res.fields.length} wire fields inferred).`);
            onApply?.(res.fields);
            return { ok: true, content: rawText };
          },
          onFileAccepted: (file) => {
            setUploadedFileName(file.name);
          },
          extraActions: (
            <div className="flex items-center gap-1">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={handleClear}
                className="h-7 gap-1 px-2 text-xs text-muted-foreground hover:text-foreground"
              >
                <RotateCcw aria-hidden="true" className="h-3 w-3" />
                <span>Clear</span>
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={handleFormatJson}
                className="h-7 gap-1 px-2 text-xs text-muted-foreground hover:text-foreground"
              >
                <Code2 aria-hidden="true" className="h-3 w-3" />
                <span>Format</span>
              </Button>
            </div>
          ),
        }}
      />
    </div>
  );
}
