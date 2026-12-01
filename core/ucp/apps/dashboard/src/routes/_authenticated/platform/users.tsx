import { createFileRoute } from '@tanstack/react-router';
import { PlatformUsersPage } from '@/domains/platform/components/PlatformUsersPage';

export const Route = createFileRoute('/_authenticated/platform/users')({
  component: PlatformUsersPage,
});
