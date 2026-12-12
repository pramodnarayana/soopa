import { type ApiProblem, ConfirmActionDialog } from '@soopa/ui';
import React, { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { useDeleteStitchMutation } from '../../application/use-stitch-queries';
import type { Stitch } from '../../domain/stitch';

export interface DeleteStitchDialogProps {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  readonly stitch: Stitch | null;
  readonly blueprintName?: string;
  readonly onDeleted?: () => void;
}

export function DeleteStitchDialog({
  open,
  onOpenChange,
  stitch,
  blueprintName,
  onDeleted,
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

  const label = stitch.name.trim() || blueprintName || stitch.id;

  const handleDelete = async (): Promise<void> => {
    setProblem(null);
    const res = await deleteMutation.mutateAsync(stitch.id);
    if (!res.ok) {
      setProblem(res.error);
      return;
    }
    toast.success(`Deleted Stitch '${label}'.`);
    onOpenChange(false);
    onDeleted?.();
  };

  return (
    <ConfirmActionDialog
      open={open}
      onOpenChange={onOpenChange}
      title="Delete Stitch"
      description={
        <span className="block space-y-2">
          <span>
            Permanently remove <strong className="text-foreground">{label}</strong>? Running
            executions will finish, and no future events will trigger this Stitch.
          </span>
        </span>
      }
      confirmLabel="Delete Stitch"
      pendingLabel="Deleting..."
      isPending={deleteMutation.isPending}
      errorMessage={problem?.message ?? null}
      onConfirm={() => void handleDelete()}
    />
  );
}
