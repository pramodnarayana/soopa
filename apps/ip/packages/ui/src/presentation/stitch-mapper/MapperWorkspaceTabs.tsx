import {
  Badge,
  Card,
  CardContent,
  CardHeader,
  DataTable,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  StatusBadge,
  StatusTone,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from '@soopa/ui';
import type { ColumnDef } from '@tanstack/react-table';
import React, { createContext, useContext } from 'react';
import {
  type CanonicalFieldDef,
  type CanonicalModelDef,
  type FieldMappingRule,
  MappingRuleType,
  type TargetSchemaField,
} from '../../domain/field-mapping';
import { isMappingRuleTypeValue } from '../../domain/type-guards';
import { DestinationSchemaMonacoEditor } from './DestinationSchemaMonacoEditor';
import { isRuleEffectivelyMapped, UNMAPPED_FIELD_SENTINEL } from './mapper-constants';

export interface MapperWorkspaceTabsProps {
  readonly activeCanonicalModel: CanonicalModelDef;
  readonly targetTopic: string;
  readonly targetFields: readonly TargetSchemaField[];
  readonly mappingRules: readonly FieldMappingRule[];
  readonly mappedCount: number;
  readonly requiredUnmappedCount: number;
  readonly customContractJson: string;
  readonly onCustomContractJsonChange: (val: string) => void;
  readonly onApplyTargetFields: (fields: readonly TargetSchemaField[]) => void;
  readonly onClearCustomContract: () => void;
  readonly onUpdateMappingRule: (targetField: string, patch: Partial<FieldMappingRule>) => void;
}

interface MapperTableContextValue {
  readonly sourceFields: readonly CanonicalFieldDef[];
  readonly mappingRules: readonly FieldMappingRule[];
  readonly onUpdateMappingRule: (targetField: string, patch: Partial<FieldMappingRule>) => void;
}

const MapperTableContext = createContext<MapperTableContextValue | null>(null);

function MappingSourceCell({
  target,
}: {
  readonly target: TargetSchemaField;
}): React.JSX.Element | null {
  const ctx = useContext(MapperTableContext);
  if (!ctx) return null;
  const rule = ctx.mappingRules.find((r) => r.targetField === target.name) ?? {
    targetField: target.name,
    ruleType: MappingRuleType.IGNORE,
  };

  if (rule.ruleType === MappingRuleType.GEM_LOOKUP) {
    return (
      <div className="grid grid-cols-2 gap-1.5">
        <Select
          value={rule.sourceField ?? UNMAPPED_FIELD_SENTINEL}
          onValueChange={(val) =>
            ctx.onUpdateMappingRule(target.name, {
              ruleType: MappingRuleType.GEM_LOOKUP,
              sourceField: val === UNMAPPED_FIELD_SENTINEL ? undefined : val,
            })
          }
        >
          <SelectTrigger
            aria-label={`GEM source field for ${target.name}`}
            className="h-7 text-xs font-mono"
          >
            <SelectValue placeholder="Source key field">
              {rule.sourceField || (
                <span className="text-muted-foreground font-sans italic">Source key</span>
              )}
            </SelectValue>
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={UNMAPPED_FIELD_SENTINEL}>
              <span className="text-muted-foreground font-sans italic">-- Select key --</span>
            </SelectItem>
            {ctx.sourceFields.map((f) => (
              <SelectItem key={f.name} value={f.name}>
                {f.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Input
          aria-label={`GEM entity domain for ${target.name}`}
          value={rule.gemEntityDomain ?? ''}
          onChange={(e) =>
            ctx.onUpdateMappingRule(target.name, {
              ruleType: MappingRuleType.GEM_LOOKUP,
              gemEntityDomain: e.target.value,
            })
          }
          placeholder="e.g. canonical.account"
          className="h-7 text-xs font-mono"
        />
      </div>
    );
  }

  if (rule.ruleType === MappingRuleType.CONSTANT) {
    return (
      <Input
        aria-label={`Constant value for ${target.name}`}
        value={String(rule.constantValue ?? '')}
        onChange={(e) =>
          ctx.onUpdateMappingRule(target.name, {
            ruleType: MappingRuleType.CONSTANT,
            constantValue: e.target.value,
          })
        }
        placeholder="Static constant value"
        className="h-7 text-xs font-mono"
      />
    );
  }

  return (
    <Select
      value={rule.sourceField ?? UNMAPPED_FIELD_SENTINEL}
      onValueChange={(val) => {
        if (val === UNMAPPED_FIELD_SENTINEL) {
          ctx.onUpdateMappingRule(target.name, {
            ruleType: MappingRuleType.IGNORE,
            sourceField: undefined,
          });
        } else {
          ctx.onUpdateMappingRule(target.name, {
            ruleType: MappingRuleType.DIRECT,
            sourceField: val,
          });
        }
      }}
    >
      <SelectTrigger
        aria-label={`Source field for ${target.name}`}
        className="h-7 text-xs font-mono"
      >
        <SelectValue placeholder="Select source canonical field">
          {rule.sourceField ? (
            rule.sourceField
          ) : (
            <span className="text-muted-foreground font-sans italic">-- Unmapped --</span>
          )}
        </SelectValue>
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={UNMAPPED_FIELD_SENTINEL}>
          <span className="text-muted-foreground font-sans italic">-- Unmapped --</span>
        </SelectItem>
        {ctx.sourceFields.map((f) => (
          <SelectItem key={f.name} value={f.name}>
            {f.name} ({f.type})
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

function MappingRuleTypeCell({
  target,
}: {
  readonly target: TargetSchemaField;
}): React.JSX.Element | null {
  const ctx = useContext(MapperTableContext);
  if (!ctx) return null;
  const rule = ctx.mappingRules.find((r) => r.targetField === target.name) ?? {
    targetField: target.name,
    ruleType: MappingRuleType.IGNORE,
  };
  return (
    <Select
      value={rule.ruleType}
      onValueChange={(val) => {
        if (!isMappingRuleTypeValue(val)) return;
        const newType = val;
        if (newType === MappingRuleType.IGNORE) {
          ctx.onUpdateMappingRule(target.name, {
            ruleType: newType,
            sourceField: undefined,
            constantValue: undefined,
            gemEntityDomain: undefined,
          });
        } else if (newType === MappingRuleType.CONSTANT) {
          ctx.onUpdateMappingRule(target.name, {
            ruleType: newType,
            sourceField: undefined,
            gemEntityDomain: undefined,
          });
        } else if (newType === MappingRuleType.DIRECT) {
          ctx.onUpdateMappingRule(target.name, {
            ruleType: newType,
            constantValue: undefined,
            gemEntityDomain: undefined,
          });
        } else {
          ctx.onUpdateMappingRule(target.name, {
            ruleType: newType,
            constantValue: undefined,
          });
        }
      }}
    >
      <SelectTrigger aria-label={`Mapping rule type for ${target.name}`} className="h-7 text-xs">
        <SelectValue>
          {rule.ruleType === MappingRuleType.DIRECT
            ? 'Direct Map'
            : rule.ruleType === MappingRuleType.GEM_LOOKUP
              ? 'GEM Crosswalk Lookup'
              : rule.ruleType === MappingRuleType.CONSTANT
                ? 'Constant'
                : 'Ignore / Exclude'}
        </SelectValue>
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={MappingRuleType.DIRECT}>Direct Map</SelectItem>
        <SelectItem value={MappingRuleType.GEM_LOOKUP}>GEM Crosswalk Lookup</SelectItem>
        <SelectItem value={MappingRuleType.CONSTANT}>Constant</SelectItem>
        <SelectItem value={MappingRuleType.IGNORE}>Ignore / Exclude</SelectItem>
      </SelectContent>
    </Select>
  );
}

function MappingStatusCell({
  target,
}: {
  readonly target: TargetSchemaField;
}): React.JSX.Element | null {
  const ctx = useContext(MapperTableContext);
  if (!ctx) return null;
  const rule = ctx.mappingRules.find((r) => r.targetField === target.name) ?? {
    targetField: target.name,
    ruleType: MappingRuleType.IGNORE,
  };
  const isMapped = isRuleEffectivelyMapped(rule);
  if (isMapped) {
    return <StatusBadge label="MAPPED" tone={StatusTone.HEALTHY} />;
  }
  if (target.required) {
    return (
      <Badge variant="outline" className="text-[10px] font-medium h-5 px-1.5 text-muted-foreground">
        Unmapped
      </Badge>
    );
  }
  return <span className="text-xs text-muted-foreground font-mono">—</span>;
}

const SOURCE_COLUMNS: readonly ColumnDef<CanonicalFieldDef, unknown>[] = [
  {
    accessorKey: 'name',
    header: 'Field Name',
    cell: ({ row }) => <span className="font-mono text-xs font-medium">{row.original.name}</span>,
  },
  {
    accessorKey: 'type',
    header: 'Data Type',
    cell: ({ row }) => (
      <span className="font-mono text-xs text-muted-foreground">{row.original.type}</span>
    ),
  },
  {
    accessorKey: 'required',
    header: 'Requirement',
    cell: ({ row }) =>
      row.original.required ? (
        <Badge variant="secondary" className="text-[10px] font-medium h-5 px-1.5">
          Required
        </Badge>
      ) : (
        <span className="text-muted-foreground text-xs">Optional</span>
      ),
  },
  {
    accessorKey: 'sampleValue',
    header: 'Sample Value',
    cell: ({ row }) => (
      <span className="font-mono text-xs text-muted-foreground">
        {String(row.original.sampleValue)}
      </span>
    ),
  },
];

const MAPPING_COLUMNS: readonly ColumnDef<TargetSchemaField, unknown>[] = [
  {
    id: 'source',
    header: 'Source (Field / GEM Crosswalk / Value)',
    meta: { headerClassName: 'w-2/5', cellClassName: 'w-2/5' },
    cell: ({ row }) => <MappingSourceCell target={row.original} />,
  },
  {
    id: 'ruleType',
    header: 'Mapping Rule',
    meta: { headerClassName: 'w-1/5', cellClassName: 'w-1/5' },
    cell: ({ row }) => <MappingRuleTypeCell target={row.original} />,
  },
  {
    id: 'targetField',
    header: 'Target Wire Field',
    meta: { headerClassName: 'w-1/4', cellClassName: 'w-1/4' },
    cell: ({ row }) => {
      const target = row.original;
      return (
        <div className="flex items-center gap-1.5 text-xs">
          <span className="font-mono font-semibold">{target.name}</span>
          <span className="text-[10px] font-mono text-muted-foreground uppercase">
            ({target.type})
          </span>
          {target.required ? (
            <Badge variant="secondary" className="text-[9px] font-medium h-4 px-1">
              Required
            </Badge>
          ) : null}
        </div>
      );
    },
  },
  {
    id: 'status',
    header: 'Status',
    meta: { headerClassName: 'text-right', cellClassName: 'text-right' },
    cell: ({ row }) => <MappingStatusCell target={row.original} />,
  },
];

const DESTINATION_COLUMNS: readonly ColumnDef<TargetSchemaField, unknown>[] = [
  {
    accessorKey: 'name',
    header: 'Wire Field',
    cell: ({ row }) => <span className="font-mono text-xs font-medium">{row.original.name}</span>,
  },
  {
    accessorKey: 'type',
    header: 'Data Type',
    cell: ({ row }) => (
      <span className="font-mono text-xs text-muted-foreground">{row.original.type}</span>
    ),
  },
  {
    accessorKey: 'required',
    header: 'Requirement',
    cell: ({ row }) =>
      row.original.required ? (
        <Badge variant="secondary" className="text-[10px] font-medium h-5 px-1.5">
          Required
        </Badge>
      ) : (
        <span className="text-muted-foreground text-xs">Optional</span>
      ),
  },
  {
    accessorKey: 'description',
    header: 'Description',
    cell: ({ row }) => (
      <span className="text-xs text-muted-foreground">{row.original.description ?? '—'}</span>
    ),
  },
];

export function MapperWorkspaceTabs({
  activeCanonicalModel,
  targetTopic,
  targetFields,
  mappingRules,
  mappedCount,
  requiredUnmappedCount,
  customContractJson,
  onCustomContractJsonChange,
  onApplyTargetFields,
  onClearCustomContract,
  onUpdateMappingRule,
}: MapperWorkspaceTabsProps): React.JSX.Element {
  return (
    <Tabs defaultValue="mapping" className="space-y-3">
      <div className="flex items-center justify-center">
        <TabsList className="grid w-full max-w-md grid-cols-3">
          <TabsTrigger value="source">Source</TabsTrigger>
          <TabsTrigger value="mapping">Mapping</TabsTrigger>
          <TabsTrigger value="destination">Destination</TabsTrigger>
        </TabsList>
      </div>

      <TabsContent value="source" className="space-y-3 pt-1">
        <Card className="border-border">
          <CardHeader className="py-3 px-4 flex flex-row items-center justify-between">
            <div className="flex items-center gap-2">
              <StatusBadge label={activeCanonicalModel.standard} tone={StatusTone.HEALTHY} />
              <span className="text-sm font-semibold">{activeCanonicalModel.displayName}</span>
            </div>
            <span className="font-mono text-xs text-muted-foreground">
              {activeCanonicalModel.canonicalEventType}
            </span>
          </CardHeader>
          <CardContent className="px-4 pb-4">
            <DataTable
              variant="grid"
              maxHeight="none"
              data={activeCanonicalModel.fields}
              columns={SOURCE_COLUMNS}
              getRowId={(field) => field.name}
              ariaLabel="Source canonical fields"
              emptyTitle="No source fields defined."
              pageSize={100}
            />
          </CardContent>
        </Card>
      </TabsContent>

      <TabsContent value="mapping" className="space-y-3 pt-1">
        <Card className="border-border">
          <CardHeader className="py-3 px-4 flex flex-row items-center justify-between">
            <div className="flex items-center gap-2">
              <StatusBadge
                label={`${mappedCount} / ${targetFields.length} Mapped`}
                tone={requiredUnmappedCount === 0 ? StatusTone.HEALTHY : StatusTone.WARNING}
              />
            </div>
          </CardHeader>
          <CardContent className="px-4 pb-4">
            <MapperTableContext.Provider
              value={{
                sourceFields: activeCanonicalModel.fields,
                mappingRules,
                onUpdateMappingRule,
              }}
            >
              <DataTable
                variant="grid"
                maxHeight="none"
                data={targetFields}
                columns={MAPPING_COLUMNS}
                getRowId={(target) => target.name}
                ariaLabel="Field mapping rules"
                emptyTitle="No target wire fields configured."
                pageSize={100}
              />
            </MapperTableContext.Provider>
          </CardContent>
        </Card>
      </TabsContent>

      <TabsContent value="destination" className="space-y-3 pt-1">
        <Card className="border-border">
          <CardHeader className="py-3 px-4 flex flex-row items-center justify-between">
            <div className="flex items-center gap-2">
              <StatusBadge label={targetTopic || 'Wire Contract'} tone={StatusTone.NEUTRAL} />
              <span className="text-sm font-semibold">{targetFields.length} Wire Fields</span>
            </div>
          </CardHeader>
          <CardContent className="px-4 pb-4">
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <DestinationSchemaMonacoEditor
                value={customContractJson}
                onChange={onCustomContractJsonChange}
                onApply={onApplyTargetFields}
                onClear={onClearCustomContract}
                height={340}
              />

              <div className="space-y-2">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold text-foreground">Active Wire Fields</span>
                  <span className="text-[11px] text-muted-foreground font-mono">
                    {targetFields.length} field(s)
                  </span>
                </div>
                <DataTable
                  variant="grid"
                  maxHeight="380px"
                  data={targetFields}
                  columns={DESTINATION_COLUMNS}
                  getRowId={(field) => field.name}
                  ariaLabel="Active destination wire fields"
                  emptyTitle="No destination wire fields defined."
                  pageSize={100}
                />
              </div>
            </div>
          </CardContent>
        </Card>
      </TabsContent>
    </Tabs>
  );
}
