import { StatusSwitchCell } from '@soopa/ui/components/ui/status-switch-cell';
import { useToast } from '../../../hooks/use-toast';
import { useUpdateTradingPartnerMutation } from '../api/tradingPartnerHooks';
import type { TradingPartner, TradingPartnerStatus } from '../types';

export interface PartnerActiveSwitchProps {
  readonly partner: TradingPartner;
}

export function PartnerActiveSwitch({ partner }: PartnerActiveSwitchProps) {
  const { toast } = useToast();
  const updatePartner = useUpdateTradingPartnerMutation();
  const isActive = partner.status === 'ACTIVE';

  const handleToggle = (nextActive: boolean) => {
    const nextStatus: TradingPartnerStatus = nextActive ? 'ACTIVE' : 'INACTIVE';
    updatePartner.mutate(
      { partnerId: partner.id, payload: { status: nextStatus } },
      {
        onSuccess: () => {
          toast({
            title: nextActive ? `${partner.name} activated` : `${partner.name} deactivated`,
            variant: 'success',
          });
        },
        onError: (err) => {
          toast({
            title: 'Status update failed',
            description: err instanceof Error ? err.message : String(err),
            variant: 'destructive',
          });
        },
      },
    );
  };

  return (
    <StatusSwitchCell
      checked={isActive}
      disabled={updatePartner.isPending}
      label={`Toggle status for ${partner.name}`}
      onToggle={handleToggle}
    />
  );
}
