import { useClipboardCopy } from '@soopa/ui';
import { Button } from '@soopa/ui/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@soopa/ui/components/ui/dialog';
import { Check, Copy, Download, Loader2, RefreshCw, ShieldCheck } from 'lucide-react';
import { useToast } from '../../../hooks/use-toast';
import { useExportLocalAs2ProfileQuery } from '../api/localAs2ProfileHooks';
import { downloadPemCertificate, formatAs2ExchangeSheet } from '../types';

function CopyActionButton({
  label,
  value,
  ariaLabel,
  buttonText = 'Copy',
  variant = 'outline',
}: {
  readonly label: string;
  readonly value: string;
  readonly ariaLabel?: string;
  readonly buttonText?: string;
  readonly variant?: 'outline' | 'default';
}) {
  const { toast } = useToast();
  const { copied, copyText } = useClipboardCopy(2_000);

  const handleCopy = async () => {
    const ok = await copyText(value);
    if (ok) {
      toast({ title: `${label} copied`, variant: 'success' });
    } else {
      toast({ title: 'Failed to copy to clipboard', variant: 'destructive' });
    }
  };

  return (
    <Button
      type="button"
      variant={variant}
      size="sm"
      aria-label={ariaLabel}
      onClick={() => void handleCopy()}
    >
      {copied ? (
        <Check
          aria-hidden="true"
          className={`mr-1.5 h-3.5 w-3.5 ${variant === 'outline' ? 'text-[var(--status-healthy-fg)]' : ''}`}
        />
      ) : (
        <Copy aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
      )}
      {buttonText}
    </Button>
  );
}

export interface ExportAs2ConfigDialogProps {
  readonly profileId: string | null;
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
}

export function ExportAs2ConfigDialog({
  profileId,
  open,
  onOpenChange,
}: ExportAs2ConfigDialogProps) {
  const { data: sheet, isLoading, error, refetch } = useExportLocalAs2ProfileQuery(profileId, open);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <ShieldCheck aria-hidden="true" className="h-5 w-5 text-[var(--status-healthy-fg)]" />
            {sheet
              ? `Export & Share ${sheet.environment === 'TEST' ? 'Test' : 'Production'} AS2 Configuration`
              : 'Export & Share AS2 Configuration'}
          </DialogTitle>
          <DialogDescription>
            Send these public station parameters and X.509 certificate to your trading partner.
            Private keys never leave the server.
          </DialogDescription>
        </DialogHeader>

        {isLoading ? (
          <div className="flex items-center justify-center py-12">
            <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
          </div>
        ) : error ? (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive"
          >
            <span>Failed to load AS2 exchange sheet: {error.message}</span>
            <Button type="button" variant="outline" size="sm" onClick={() => void refetch()}>
              <RefreshCw aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
              Retry
            </Button>
          </div>
        ) : sheet ? (
          <div className="space-y-5">
            <div className="grid grid-cols-1 gap-3 rounded-lg border border-border bg-muted/30 p-4">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
                    AS2 Station ID
                  </p>
                  <p className="mt-0.5 font-mono text-sm font-semibold text-foreground">
                    {sheet.as2_id}
                  </p>
                </div>
                <CopyActionButton
                  label="AS2 ID"
                  value={sheet.as2_id}
                  ariaLabel="Copy AS2 Station ID"
                />
              </div>

              <div className="flex items-center justify-between gap-2 border-t border-border/60 pt-3">
                <div className="min-w-0">
                  <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
                    AS2 URL (HTTPS)
                  </p>
                  <p className="mt-0.5 truncate font-mono text-sm text-foreground">
                    {sheet.as2_url}
                  </p>
                </div>
                <CopyActionButton
                  label="HTTPS URL"
                  value={sheet.as2_url}
                  ariaLabel="Copy HTTPS AS2 URL"
                />
              </div>

              <div className="flex items-center justify-between gap-2 border-t border-border/60 pt-3">
                <div className="min-w-0">
                  <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
                    AS2 URL (HTTP)
                  </p>
                  <p className="mt-0.5 truncate font-mono text-sm text-foreground">
                    {sheet.as2_http_url}
                  </p>
                </div>
                <CopyActionButton
                  label="HTTP URL"
                  value={sheet.as2_http_url}
                  ariaLabel="Copy HTTP AS2 URL"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-3">
              <div className="rounded-lg border border-border p-3">
                <p className="font-medium text-muted-foreground">Encryption</p>
                <p className="mt-1 font-mono font-semibold text-foreground">
                  {sheet.capabilities.encryption_algorithms.find((a) => a.recommended)?.label ??
                    sheet.capabilities.encryption_algorithms[0]?.label ??
                    '—'}
                </p>
                <p className="mt-0.5 text-muted-foreground">
                  All: {sheet.capabilities.encryption_algorithms.map((a) => a.code).join(', ')}
                </p>
              </div>
              <div className="rounded-lg border border-border p-3">
                <p className="font-medium text-muted-foreground">Signature</p>
                <p className="mt-1 font-mono font-semibold text-foreground">
                  {sheet.capabilities.signature_algorithms.find((a) => a.recommended)?.label ??
                    sheet.capabilities.signature_algorithms[0]?.label ??
                    '—'}
                </p>
                <p className="mt-0.5 text-muted-foreground">
                  All: {sheet.capabilities.signature_algorithms.map((a) => a.code).join(', ')}
                </p>
              </div>
              <div className="rounded-lg border border-border p-3">
                <p className="font-medium text-muted-foreground">MDN Receipt</p>
                <p className="mt-1 font-mono font-semibold text-foreground">
                  {sheet.capabilities.mdn_modes.find((m) => m.recommended)?.label ??
                    sheet.capabilities.mdn_modes[0]?.label ??
                    '—'}
                </p>
                <p className="mt-0.5 text-muted-foreground">
                  Modes: {sheet.capabilities.mdn_modes.map((m) => m.code).join(', ')}
                </p>
              </div>
            </div>

            <div className="space-y-2 rounded-lg border border-border p-4">
              <div className="flex items-center justify-between gap-2">
                <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                  Public X.509 Certificate ({sheet.certificate.filename})
                </p>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() =>
                    downloadPemCertificate(sheet.certificate.pem, sheet.certificate.filename)
                  }
                >
                  <Download aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
                  Download .cer
                </Button>
              </div>
              {sheet.certificate.sha256_fingerprint ? (
                <p className="break-all font-mono text-[11px] text-muted-foreground">
                  SHA-256: {sheet.certificate.sha256_fingerprint}
                </p>
              ) : null}
              <pre className="max-h-40 overflow-y-auto overscroll-contain rounded-lg border border-border bg-muted/40 p-3 font-mono text-[11px] text-foreground [scrollbar-gutter:stable]">
                {sheet.certificate.pem.trim()}
              </pre>
            </div>
          </div>
        ) : null}

        <DialogFooter className="gap-2 sm:gap-2">
          {sheet ? (
            <>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() =>
                  downloadPemCertificate(sheet.certificate.pem, sheet.certificate.filename)
                }
              >
                <Download aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
                Download Certificate (.cer)
              </Button>
              <CopyActionButton
                label="Exchange Sheet"
                value={formatAs2ExchangeSheet(sheet)}
                buttonText="Copy Full Exchange Sheet"
                variant="default"
              />
            </>
          ) : null}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
