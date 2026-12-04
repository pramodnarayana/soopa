import {
  type ApiProblem,
  Button,
  Input,
  Label,
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from '@soopa/ui';
import { Code2, Sparkles } from 'lucide-react';
import React from 'react';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { DestinationSchemaMonacoEditor } from './DestinationSchemaMonacoEditor';

export interface DestinationSchemaSheetProps {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  readonly pendingCustomTopic: string;
  readonly onPendingCustomTopicChange: (topic: string) => void;
  readonly customContractJson: string;
  readonly onCustomContractJsonChange: (json: string) => void;
  readonly onClearCustomContract: () => void;
  readonly isSaving: boolean;
  readonly problem?: ApiProblem | null;
  readonly onApplyAndSelect: () => Promise<void>;
}

export function DestinationSchemaSheet({
  open,
  onOpenChange,
  pendingCustomTopic,
  onPendingCustomTopicChange,
  customContractJson,
  onCustomContractJsonChange,
  onClearCustomContract,
  isSaving,
  problem = null,
  onApplyAndSelect,
}: DestinationSchemaSheetProps): React.JSX.Element {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-2xl">
        <SheetHeader className="border-b border-border px-6 py-4 pr-12 text-left">
          <SheetTitle className="flex items-center gap-2 text-base">
            <Code2 className="h-4 w-4 text-brand-ink" />
            <span>Custom Destination Schema</span>
          </SheetTitle>
          <SheetDescription>
            Paste or upload a sample destination JSON payload to infer wire contract fields and
            register the destination entity.
          </SheetDescription>
        </SheetHeader>

        <div className="flex-1 space-y-4 overflow-y-auto px-6 py-5">
          <ApiProblemBanner problem={problem} />

          <div className="space-y-1.5">
            <Label htmlFor="custom-dest-topic" className="text-xs font-semibold">
              Destination Entity / Topic / Directory
            </Label>
            <Input
              id="custom-dest-topic"
              value={pendingCustomTopic}
              onChange={(e) => onPendingCustomTopicChange(e.target.value)}
              placeholder="Enter topic, entity, or directory name..."
              className="h-9 text-xs font-mono"
            />
          </div>

          <DestinationSchemaMonacoEditor
            value={customContractJson}
            onChange={onCustomContractJsonChange}
            onClear={onClearCustomContract}
            height={360}
          />
        </div>

        <SheetFooter className="border-t border-border bg-muted/20 px-6 py-4">
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={isSaving}
            onClick={() => onOpenChange(false)}
          >
            Cancel
          </Button>
          <Button
            type="button"
            size="sm"
            disabled={isSaving}
            onClick={() => void onApplyAndSelect()}
            className="gap-1.5"
          >
            <Sparkles className="h-3.5 w-3.5" />
            <span>Apply &amp; Select</span>
          </Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}
