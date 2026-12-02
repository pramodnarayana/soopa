import { FormSection } from '@soopa/ui/components/ui/form-section';
import { Label } from '@soopa/ui/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@soopa/ui/components/ui/select';
import {
  FUNCTIONAL_ACK_MODE_OPTIONS,
  FunctionalAckMode,
  formatFunctionalAckShortLabel,
} from '../types';

export const INHERIT_ACK_MODE_VALUE = '__INHERIT__';

export interface FunctionalAckOverrideSectionProps {
  readonly partnerName: string;
  readonly partnerDefaultAckMode: FunctionalAckMode;
  readonly value: string;
  readonly onChange: (next: string) => void;
  readonly disabled: boolean;
}

export function FunctionalAckOverrideSection({
  partnerName,
  partnerDefaultAckMode,
  value,
  onChange,
  disabled,
}: FunctionalAckOverrideSectionProps) {
  const effectiveAckMode: FunctionalAckMode =
    value === INHERIT_ACK_MODE_VALUE ? partnerDefaultAckMode : (value as FunctionalAckMode);

  return (
    <FormSection
      title="Functional Acknowledgment (X12 997)"
      description="By default this route inherits the trading partner's X12 997 policy. Override below only for route-specific exceptions (such as disabling 997s on 214 status updates or Passthrough routes)."
    >
      <div className="space-y-4">
        <div className="space-y-1.5 sm:max-w-md">
          <Label htmlFor="inb_ack_mode">Acknowledgment Policy</Label>
          <Select value={value} onValueChange={onChange} disabled={disabled}>
            <SelectTrigger id="inb_ack_mode">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={INHERIT_ACK_MODE_VALUE}>
                Inherit from {partnerName} ({formatFunctionalAckShortLabel(partnerDefaultAckMode)})
              </SelectItem>
              {FUNCTIONAL_ACK_MODE_OPTIONS.map((opt) => (
                <SelectItem key={opt.value} value={opt.value}>
                  Override: {opt.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        {effectiveAckMode !== FunctionalAckMode.NONE ? (
          <div className="rounded-md border border-border bg-muted/15 px-4 py-3">
            <p className="text-xs text-muted-foreground">
              Effective policy:{' '}
              <span className="font-medium text-foreground">
                {formatFunctionalAckShortLabel(effectiveAckMode)}
              </span>
              . Return delivery is resolved automatically via this partner&apos;s Outbound{' '}
              <span className="font-mono text-foreground">997</span> /{' '}
              <span className="font-mono text-foreground">*</span> Route (AS2 or SFTP) and its X12
              envelope, or falls back to the inbound AS2 connection with swapped ISA/GS headers and
              matching segment terminators.
            </p>
          </div>
        ) : null}
      </div>
    </FormSection>
  );
}
