import { Button } from '@soopa/ui/components/ui/button';
import { CopyableCodeCell } from '@soopa/ui/components/ui/copyable-code-cell';
import { PageHeader } from '@soopa/ui/components/ui/page-header';
import { Shield, UserPlus } from 'lucide-react';
import { useState } from 'react';
import { HasCapability } from '@/components/auth/HasCapability';
import {
  PLATFORM_REALM_NAME,
  PLATFORM_TENANT_ID,
  USERS_WRITE_CAPABILITY,
} from '@/domains/platform/utils/platformFormatters';
import { TenantUsersPanel } from '@/domains/users/components/TenantUsersPanel';
import { useAuthUser } from '@/hooks/useAuthUser';

export function PlatformUsersPage() {
  const [createDialogOpen, setCreateDialogOpen] = useState(false);
  const { data: authUser } = useAuthUser();
  const platformRealm = authUser?.idpRealm || PLATFORM_REALM_NAME;

  return (
    <div className="flex flex-col gap-5 pb-10">
      <PageHeader
        title="Platform Users"
        description="Manage global platform administrators and operators scoped to the control plane realm."
        actions={
          <HasCapability capability={USERS_WRITE_CAPABILITY}>
            <Button
              type="button"
              size="sm"
              className="h-8 gap-1.5 text-xs"
              onClick={() => setCreateDialogOpen(true)}
            >
              <UserPlus aria-hidden="true" className="h-3.5 w-3.5" />
              Create Operator
            </Button>
          </HasCapability>
        }
      />

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-card px-4 py-3 text-xs">
        <div className="flex items-center gap-2 text-muted-foreground">
          <Shield aria-hidden="true" className="h-4 w-4 shrink-0 text-foreground" />
          <span>
            Operators authenticate against the global control plane identity realm and hold
            cross-tenant administrative roles.
          </span>
        </div>
        <CopyableCodeCell value={platformRealm} label="Platform identity realm" />
      </div>

      <TenantUsersPanel
        tenantId={PLATFORM_TENANT_ID}
        realmName={platformRealm}
        subjectLabel="operator"
        showSectionHeader={false}
        createDialogOpen={createDialogOpen}
        onCreateDialogOpenChange={setCreateDialogOpen}
      />
    </div>
  );
}
