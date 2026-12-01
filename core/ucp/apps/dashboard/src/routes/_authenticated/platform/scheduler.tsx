import { createFileRoute } from '@tanstack/react-router';
import { PlatformSchedulerPage } from '@/domains/platform/components/PlatformSchedulerPage';

export const Route = createFileRoute('/_authenticated/platform/scheduler')({
  component: PlatformSchedulerPage,
});
