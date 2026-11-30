import { useQuery } from '@tanstack/react-query';
import { z } from 'zod';
import { useEdiNetwork } from '../../../contexts/EdiNetworkContext';
import { useTenantId } from '../../../contexts/TenantContext';
import { useUcpNetwork } from '../../../contexts/UcpNetworkContext';
import type { TradingPartner } from '../../trading_partners/types';
import { DestinationType, Direction } from '../types';

const InboundWebhookSummaryArraySchema = z.array(
  z.object({
    id: z.string(),
    name: z.string(),
    url: z.string().optional(),
  }),
);

export interface RouteDestinationOption {
  readonly id: string;
  readonly name: string;
  readonly subtitle?: string;
  readonly type: DestinationType;
  readonly trading_partner_id?: string;
}

export function useTenantDestinations(direction: Direction) {
  const tenantId = useTenantId();
  const ediApi = useEdiNetwork();
  const ucpApi = useUcpNetwork();

  return useQuery({
    queryKey: ['destinations', direction, tenantId],
    queryFn: async (): Promise<RouteDestinationOption[]> => {
      const partnersRes = await ediApi.get<TradingPartner[]>('/trading-partners');
      const partners = Array.isArray(partnersRes.data) ? partnersRes.data : [];

      const connectionOptions: RouteDestinationOption[] = partners.flatMap((partner) => [
        ...partner.as2_connections.map((conn) => ({
          id: conn.id,
          name: `${partner.name} · ${conn.name} (${conn.environment})`,
          subtitle: conn.remote_as2_id,
          type: DestinationType.AS2,
          trading_partner_id: partner.id,
        })),
        ...partner.sftp_connections.map((conn) => ({
          id: conn.id,
          name: `${partner.name} · ${conn.name} (${conn.environment})`,
          subtitle: conn.host,
          type: DestinationType.SFTP,
          trading_partner_id: partner.id,
        })),
      ]);

      if (direction === Direction.INBOUND) {
        const webhooksRes = await ucpApi.get(`/tenants/${tenantId}/webhooks`);
        const webhooks = InboundWebhookSummaryArraySchema.parse(webhooksRes.data);
        return [
          ...webhooks.map((wh) => ({
            id: wh.id,
            name: wh.name,
            subtitle: wh.url,
            type: DestinationType.WEBHOOK,
          })),
          ...connectionOptions,
        ];
      }

      return connectionOptions;
    },
    enabled: Boolean(tenantId),
  });
}
