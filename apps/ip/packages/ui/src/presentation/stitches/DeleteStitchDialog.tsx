import { type ApiProblem, ConfirmActionDialog } from '@soopa/ui';
import React, { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { useDeleteStitchMutation } from '../../application/use-stitch-queries';
import type { Stitch } from '../../domain/stitch';

export interface DeleteStitchDialogProps {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  readonly stitch: Stitch | null;
}

export function DeleteStitchDialog({
  open,
  onOpenChange,
  stitch,
}: DeleteStitchDialogProps): React.JSX.Element | null {
  const [problem, setProblem] = useState<ApiProblem | null>(null);
  const deleteMutation = useDeleteStitchMutation();

  useEffect(() => {
    if (open) {
      setProblem(null);
    }
  }, [open]);

  if (!stitch) {
    return null;
  }

  const handleDelete = async (): Promise<void> => {
    setProblem(null);
    const res = await deleteMutation.mutateAsync(stitch.id);
    if (!res.ok) {
      setProblem(res.error);
      return;
    }
    toast.success(`Deleted Stitch pipeline '${stitch.name || stitch.id}'.`);
    onOpenChange(false);
  };

  return (
    <ConfirmActionDialog
      open={open}
      onOpenChange={onOpenChange}
      title="Delete Stitch Pipeline"
      description={
        <span className="block space-y-2">
          <span>
            Permanently remove{' '}
            <strong className="text-foreground">{stitch.name || stitch.workflowId}</strong> from the
            Control Plane? Running instances will complete, but future{' '}
            <code className="font-mono bg-muted px-1 py-0.5 rounded">
              {stitch.canonicalEventType}
            </code>{' '}
            events will no longer trigger this pipeline.
          </span>
        </span>
      }
      confirmLabel="Delete Pipeline"
      pendingLabel="Deleting..."
      isPending={deleteMutation.isPending}
      errorMessage={problem?.message ?? null}
      onConfirm={() => void handleDelete()}
    />
  );
}
