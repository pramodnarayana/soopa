import { createRoute } from '@tanstack/react-router';
import { useState } from 'react';
import { CreateLocalProfilePage } from '../../features/local_as2_profiles/components/CreateLocalProfilePage';
import { MyAs2ProfilePage } from '../../features/local_as2_profiles/components/MyAs2ProfilePage';
import { RotateLocalCertPage } from '../../features/local_as2_profiles/components/RotateLocalCertPage';
import type { PartnerEnvironment } from '../../features/local_as2_profiles/types';
import { Route as appRoute } from '../tenant';

type As2ProfileView =
  | { readonly kind: 'overview'; readonly station?: string }
  | { readonly kind: 'create'; readonly defaultEnv: PartnerEnvironment }
  | { readonly kind: 'rotate'; readonly profileId: string; readonly stationKey?: string };

function StandaloneAs2ProfileRoute() {
  const [view, setView] = useState<As2ProfileView>({ kind: 'overview' });

  if (view.kind === 'create') {
    return (
      <CreateLocalProfilePage
        defaultEnvironment={view.defaultEnv}
        onBack={() => setView({ kind: 'overview' })}
        onCreated={(profileId) => setView({ kind: 'overview', station: profileId })}
      />
    );
  }

  if (view.kind === 'rotate') {
    return (
      <RotateLocalCertPage
        profileId={view.profileId}
        onBack={() => setView({ kind: 'overview', station: view.stationKey })}
      />
    );
  }

  return (
    <MyAs2ProfilePage
      key={view.station ?? 'default'}
      initialStation={view.station}
      onAddCustomStation={(defaultEnv) => setView({ kind: 'create', defaultEnv })}
      onNewCertificate={(profileId, stationKey) =>
        setView({ kind: 'rotate', profileId, stationKey })
      }
    />
  );
}

export const Route = createRoute({
  getParentRoute: () => appRoute,
  path: '/as2_profile',
  component: StandaloneAs2ProfileRoute,
});

export { MyAs2ProfilePage };
