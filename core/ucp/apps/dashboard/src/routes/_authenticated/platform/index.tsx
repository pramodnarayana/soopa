import { createFileRoute } from '@tanstack/react-router';
import { PlatformOverviewPage } from '@/domains/platform/components/PlatformOverviewPage';

export const Route = createFileRoute('/_authenticated/platform/')({
  component: PlatformOverviewPage,
});
