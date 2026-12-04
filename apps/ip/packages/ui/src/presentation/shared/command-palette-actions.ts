import type { IpNavigationPort } from '../../provider/IpRepositoriesContext';

export const CommandPaletteInstantActionKind = {
  SEARCH_CORRELATION: 'SEARCH_CORRELATION',
  OPEN_TRACE_DETAIL: 'OPEN_TRACE_DETAIL',
  OPEN_STITCH_RUN: 'OPEN_STITCH_RUN',
} as const;

export type CommandPaletteInstantActionKindValue =
  (typeof CommandPaletteInstantActionKind)[keyof typeof CommandPaletteInstantActionKind];

export interface CommandPaletteInstantCommand {
  readonly kind: CommandPaletteInstantActionKindValue;
  readonly value: string;
  readonly targetId: string;
  readonly execute: () => void;
}

export interface CommandPaletteShortcutLike {
  readonly metaKey: boolean;
  readonly ctrlKey: boolean;
  readonly key: string;
}

export function isCommandPaletteShortcutEvent(event: CommandPaletteShortcutLike): boolean {
  return (event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k';
}

export interface CommandPaletteFilterOptions {
  readonly canReadTraces?: boolean;
  readonly canReadCanonical?: boolean;
  readonly canReadFlows?: boolean;
  readonly canWriteFlows?: boolean;
}

export function buildCommandPaletteInstantCommands(
  rawQuery: string,
  navigation: IpNavigationPort,
  options: CommandPaletteFilterOptions = {},
): readonly CommandPaletteInstantCommand[] {
  const canReadTraces = options.canReadTraces ?? true;
  const trimmed = rawQuery.trim();
  if (!trimmed) {
    return [];
  }

  const commands: CommandPaletteInstantCommand[] = [];

  if (canReadTraces) {
    commands.push({
      kind: CommandPaletteInstantActionKind.SEARCH_CORRELATION,
      value: `search-correlation-${trimmed}`,
      targetId: trimmed,
      execute: () => navigation.toTraces(trimmed),
    });

    if (trimmed.startsWith('ip_trc_') || trimmed.startsWith('trc_')) {
      commands.push({
        kind: CommandPaletteInstantActionKind.OPEN_TRACE_DETAIL,
        value: `open-trace-${trimmed}`,
        targetId: trimmed,
        execute: () => navigation.toTraceDetail(trimmed),
      });
    }
  }

  if (trimmed.startsWith('wfr_') || trimmed.startsWith('run_')) {
    commands.push({
      kind: CommandPaletteInstantActionKind.OPEN_STITCH_RUN,
      value: `open-stitch-run-${trimmed}`,
      targetId: trimmed,
      execute: () => navigation.toStitchRun(trimmed),
    });
  }

  return commands;
}

export const CommandPaletteWorkspaceId = {
  OVERVIEW: 'OVERVIEW',
  CONNECTIONS: 'CONNECTIONS',
  STITCHES: 'STITCHES',
  STITCH_MAPPER: 'STITCH_MAPPER',
  DATA_EXPLORER: 'DATA_EXPLORER',
  GEM_CROSSWALK: 'GEM_CROSSWALK',
} as const;

export type CommandPaletteWorkspaceIdValue =
  (typeof CommandPaletteWorkspaceId)[keyof typeof CommandPaletteWorkspaceId];

export interface CommandPaletteWorkspaceCommand {
  readonly id: CommandPaletteWorkspaceIdValue;
  readonly value: string;
  readonly label: string;
  readonly execute: () => void;
}

export function buildCommandPaletteWorkspaceItems(
  navigation: IpNavigationPort,
  options: CommandPaletteFilterOptions = {},
): readonly CommandPaletteWorkspaceCommand[] {
  const canReadCanonical = options.canReadCanonical ?? true;
  const canReadFlows = options.canReadFlows ?? true;
  const canWriteFlows = options.canWriteFlows ?? true;

  const items: CommandPaletteWorkspaceCommand[] = [
    {
      id: CommandPaletteWorkspaceId.OVERVIEW,
      value: 'workspace ip overview dashboard',
      label: 'IP Overview',
      execute: () => navigation.toOverview(),
    },
  ];

  if (canReadFlows) {
    items.push(
      {
        id: CommandPaletteWorkspaceId.CONNECTIONS,
        value: 'workspace connections catalog pull sync entities',
        label: 'Connections',
        execute: () => navigation.toConnections(),
      },
      {
        id: CommandPaletteWorkspaceId.STITCHES,
        value: 'workspace stitches handlers routing dag runs',
        label: 'Stitches',
        execute: () => navigation.toStitches(),
      },
    );
  }

  if (navigation.toDataExplorer && canReadCanonical) {
    const openDataExplorer = navigation.toDataExplorer;
    items.push({
      id: CommandPaletteWorkspaceId.DATA_EXPLORER,
      value: 'workspace data explorer normalized canonical records interval streams traces',
      label: 'Data Explorer',
      execute: () => openDataExplorer(),
    });
    items.push({
      id: CommandPaletteWorkspaceId.GEM_CROSSWALK,
      value: 'workspace gem identity crosswalk entity map reconcile confirm',
      label: 'Identity Crosswalk (GEM)',
      execute: () => openDataExplorer({ tab: 'gem' }),
    });
  }

  if (navigation.toStitchMapper && canWriteFlows) {
    const openStitchMapper = navigation.toStitchMapper;
    items.push({
      id: CommandPaletteWorkspaceId.STITCH_MAPPER,
      value: 'workspace stitch field mapper wire contract diff preview',
      label: 'Stitch & Field Mapper',
      execute: () => openStitchMapper(),
    });
  }

  return items;
}
