import { Button } from '@soopa/ui/components/ui/button';
import { ConfirmActionDialog } from '@soopa/ui/components/ui/confirm-action-dialog';
import { Plus } from 'lucide-react';
import { useMemo, useState } from 'react';
import { As2CertificatesTable } from '../../../components/ui/as2-certificates-table';
import { useToast } from '../../../hooks/use-toast';
import { useClearLocalAs2RolloverCertMutation } from '../api/localAs2ProfileHooks';
import { buildStationCertificateRows } from '../localAs2ProfileHelpers';
import type { LocalAs2Profile } from '../types';

export interface StationCertificatesPanelProps {
  readonly profile: LocalAs2Profile;
  readonly onNewCertificate?: (profile: LocalAs2Profile) => void;
  readonly onCopied: (announcement: string) => void;
}

export function StationCertificatesPanel({
  profile,
  onNewCertificate,
  onCopied,
}: StationCertificatesPanelProps) {
  const { toast } = useToast();
  const clearRolloverMutation = useClearLocalAs2RolloverCertMutation();
  const [confirmClearRolloverOpen, setConfirmClearRolloverOpen] = useState(false);

  const rows = useMemo(() => buildStationCertificateRows(profile), [profile]);

  const handleClearRollover = async () => {
    try {
      await clearRolloverMutation.mutateAsync(profile.id);
      setConfirmClearRolloverOpen(false);
      toast({ title: 'Rollover certificate retired', variant: 'success' });
    } catch (err) {
      toast({
        title: 'Failed to retire rollover certificate',
        description: err instanceof Error ? err.message : String(err),
        variant: 'destructive',
      });
    }
  };

  return (
    <div className="space-y-4">
      <As2CertificatesTable
        title="X.509 Certificates"
        rows={rows}
        headerAction={
          onNewCertificate ? (
            <Button type="button" size="sm" onClick={() => onNewCertificate(profile)}>
              <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
              New Certificate
            </Button>
          ) : null
        }
        emptyTitle="No certificates configured"
        retirePending={clearRolloverMutation.isPending}
        onRetireRollover={() => setConfirmClearRolloverOpen(true)}
        onCopied={onCopied}
      />

      <ConfirmActionDialog
        open={confirmClearRolloverOpen}
        onOpenChange={setConfirmClearRolloverOpen}
        title="Retire Rollover Certificate?"
        description="Permanently deletes your previous private key. Messages encrypted with the previous certificate will be rejected."
        confirmLabel="Retire Certificate"
        isPending={clearRolloverMutation.isPending}
        onConfirm={() => void handleClearRollover()}
      />
    </div>
  );
}
