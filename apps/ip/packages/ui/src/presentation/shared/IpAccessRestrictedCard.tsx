import { Button, Card, CardContent } from '@soopa/ui';
import { ArrowLeft, ShieldAlert } from 'lucide-react';
import type React from 'react';
import type { IpCapabilityValue } from '../../domain/capabilities';

export interface IpAccessRestrictedCardProps {
  readonly title: string;
  readonly description: string;
  readonly requiredCapability: IpCapabilityValue | string;
  readonly backLabel?: string;
  readonly onBack?: () => void;
}

export function IpAccessRestrictedCard({
  title,
  description,
  requiredCapability,
  backLabel,
  onBack,
}: IpAccessRestrictedCardProps): React.JSX.Element {
  return (
    <Card className="border-status-warning-border bg-status-warning-bg">
      <CardContent className="flex flex-col items-start gap-4 p-6 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-start gap-3">
          <ShieldAlert
            aria-hidden="true"
            className="mt-0.5 h-5 w-5 shrink-0 text-status-warning-fg"
          />
          <div className="space-y-1">
            <h2 className="text-sm font-semibold text-foreground">{title}</h2>
            <p className="text-xs text-muted-foreground">{description}</p>
            <p className="font-mono text-[11px] text-muted-foreground">
              Required capability: <span className="text-foreground">{requiredCapability}</span>
            </p>
          </div>
        </div>
        {onBack ? (
          <Button type="button" variant="outline" size="sm" onClick={onBack}>
            <ArrowLeft aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            {backLabel ?? 'Back'}
          </Button>
        ) : null}
      </CardContent>
    </Card>
  );
}
