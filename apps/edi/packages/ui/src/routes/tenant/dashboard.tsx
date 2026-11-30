import { createRoute } from '@tanstack/react-router';
import { EdiDashboardPage } from '../../features/dashboard/components/EdiDashboardPage';
import { Route as appRoute } from '../tenant';

export const Route = createRoute({
  getParentRoute: () => appRoute,
  path: '/dashboard',
  component: EdiDashboardPage,
});

export { EdiDashboardPage as Dashboard };
