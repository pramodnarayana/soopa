import {
  Badge,
  Card,
  CardContent,
  CardHeader,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  StatusBadge,
  StatusTone,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from '@soopa/ui';
import React from 'react';
import {
  type CanonicalModelDef,
  type FieldMappingRule,
  MappingRuleType,
  type MappingRuleTypeValue,
  type TargetSchemaField,
} from '../../domain/field-mapping';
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
            <div className="rounded-lg border border-border bg-card overflow-hidden">
              <Table className="text-xs">
                <TableHeader className="bg-muted/50">
                  <TableRow>
                    <TableHead className="py-2 px-3 font-semibold">Field Name</TableHead>
                    <TableHead className="py-2 px-3 font-semibold">Data Type</TableHead>
                    <TableHead className="py-2 px-3 font-semibold">Requirement</TableHead>
                    <TableHead className="py-2 px-3 font-semibold">Sample Value</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {activeCanonicalModel.fields.map((f) => (
                    <TableRow key={f.name}>
                      <TableCell className="font-mono font-medium py-2 px-3">{f.name}</TableCell>
                      <TableCell className="font-mono text-muted-foreground py-2 px-3">
                        {f.type}
                      </TableCell>
                      <TableCell className="py-2 px-3">
                        {f.required ? (
                          <Badge variant="secondary" className="text-[10px] font-medium h-5 px-1.5">
                            Required
                          </Badge>
                        ) : (
                          <span className="text-muted-foreground text-xs">Optional</span>
                        )}
                      </TableCell>
                      <TableCell className="font-mono text-muted-foreground py-2 px-3">
                        {String(f.sampleValue)}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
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
            <div className="rounded-lg border border-border bg-card overflow-hidden">
              <Table className="text-xs">
                <TableHeader className="bg-muted/50">
                  <TableRow>
                    <TableHead className="py-2.5 px-3 font-semibold w-2/5">
                      Source (Field / GEM Crosswalk / Value)
                    </TableHead>
                    <TableHead className="py-2.5 px-3 font-semibold w-1/5">Mapping Rule</TableHead>
                    <TableHead className="py-2.5 px-3 font-semibold w-1/4">
                      Target Wire Field
                    </TableHead>
                    <TableHead className="py-2.5 px-3 font-semibold text-right">Status</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {targetFields.map((target) => {
                    const rule = mappingRules.find((r) => r.targetField === target.name) ?? {
                      targetField: target.name,
                      ruleType: MappingRuleType.IGNORE,
                    };
                    const isMapped = isRuleEffectivelyMapped(rule);

                    return (
                      <TableRow key={target.name} className="hover:bg-muted/30">
                        <TableCell className="py-2 px-3 align-middle">
                          {rule.ruleType === MappingRuleType.GEM_LOOKUP ? (
                            <div className="grid grid-cols-2 gap-1.5">
                              <Select
                                value={rule.sourceField ?? UNMAPPED_FIELD_SENTINEL}
                                onValueChange={(val) =>
                                  onUpdateMappingRule(target.name, {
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
                                      <span className="text-muted-foreground font-sans italic">
                                        Source key
                                      </span>
                                    )}
                                  </SelectValue>
                                </SelectTrigger>
                                <SelectContent>
                                  <SelectItem value={UNMAPPED_FIELD_SENTINEL}>
                                    <span className="text-muted-foreground font-sans italic">
                                      -- Select key --
                                    </span>
                                  </SelectItem>
                                  {activeCanonicalModel.fields.map((f) => (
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
                                  onUpdateMappingRule(target.name, {
                                    ruleType: MappingRuleType.GEM_LOOKUP,
                                    gemEntityDomain: e.target.value,
                                  })
                                }
                                placeholder="e.g. canonical.account"
                                className="h-7 text-xs font-mono"
                              />
                            </div>
                          ) : rule.ruleType === MappingRuleType.CONSTANT ? (
                            <Input
                              aria-label={`Constant value for ${target.name}`}
                              value={String(rule.constantValue ?? '')}
                              onChange={(e) =>
                                onUpdateMappingRule(target.name, {
                                  ruleType: MappingRuleType.CONSTANT,
                                  constantValue: e.target.value,
                                })
                              }
                              placeholder="Static constant value"
                              className="h-7 text-xs font-mono"
                            />
                          ) : (
                            <Select
                              value={rule.sourceField ?? UNMAPPED_FIELD_SENTINEL}
                              onValueChange={(val) => {
                                if (val === UNMAPPED_FIELD_SENTINEL) {
                                  onUpdateMappingRule(target.name, {
                                    ruleType: MappingRuleType.IGNORE,
                                    sourceField: undefined,
                                  });
                                } else {
                                  onUpdateMappingRule(target.name, {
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
                                    <span className="text-muted-foreground font-sans italic">
                                      -- Unmapped --
                                    </span>
                                  )}
                                </SelectValue>
                              </SelectTrigger>
                              <SelectContent>
                                <SelectItem value={UNMAPPED_FIELD_SENTINEL}>
                                  <span className="text-muted-foreground font-sans italic">
                                    -- Unmapped --
                                  </span>
                                </SelectItem>
                                {activeCanonicalModel.fields.map((f) => (
                                  <SelectItem key={f.name} value={f.name}>
                                    {f.name} ({f.type})
                                  </SelectItem>
                                ))}
                              </SelectContent>
                            </Select>
                          )}
                        </TableCell>

                        <TableCell className="py-2 px-3 align-middle">
                          <Select
                            value={rule.ruleType}
                            onValueChange={(val) => {
                              const newType = val as MappingRuleTypeValue;
                              if (newType === MappingRuleType.IGNORE) {
                                onUpdateMappingRule(target.name, {
                                  ruleType: newType,
                                  sourceField: undefined,
                                  constantValue: undefined,
                                  gemEntityDomain: undefined,
                                });
                              } else if (newType === MappingRuleType.CONSTANT) {
                                onUpdateMappingRule(target.name, {
                                  ruleType: newType,
                                  sourceField: undefined,
                                  gemEntityDomain: undefined,
                                });
                              } else if (newType === MappingRuleType.DIRECT) {
                                onUpdateMappingRule(target.name, {
                                  ruleType: newType,
                                  constantValue: undefined,
                                  gemEntityDomain: undefined,
                                });
                              } else {
                                onUpdateMappingRule(target.name, {
                                  ruleType: newType,
                                  constantValue: undefined,
                                });
                              }
                            }}
                          >
                            <SelectTrigger
                              aria-label={`Mapping rule type for ${target.name}`}
                              className="h-7 text-xs"
                            >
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
                              <SelectItem value={MappingRuleType.GEM_LOOKUP}>
                                GEM Crosswalk Lookup
                              </SelectItem>
                              <SelectItem value={MappingRuleType.CONSTANT}>Constant</SelectItem>
                              <SelectItem value={MappingRuleType.IGNORE}>
                                Ignore / Exclude
                              </SelectItem>
                            </SelectContent>
                          </Select>
                        </TableCell>

                        <TableCell className="py-2 px-3 align-middle">
                          <div className="flex items-center gap-1.5">
                            <span className="font-mono font-semibold">{target.name}</span>
                            <span className="text-[10px] font-mono text-muted-foreground uppercase">
                              ({target.type})
                            </span>
                            {target.required ? (
                              <Badge
                                variant="secondary"
                                className="text-[9px] font-medium h-4 px-1"
                              >
                                Required
                              </Badge>
                            ) : null}
                          </div>
                        </TableCell>

                        <TableCell className="py-2 px-3 align-middle text-right">
                          {isMapped ? (
                            <StatusBadge label="MAPPED" tone={StatusTone.HEALTHY} />
                          ) : target.required ? (
                            <Badge
                              variant="outline"
                              className="text-[10px] font-medium h-5 px-1.5 text-muted-foreground"
                            >
                              Unmapped
                            </Badge>
                          ) : (
                            <span className="text-xs text-muted-foreground font-mono">—</span>
                          )}
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            </div>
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
                <div className="rounded-lg border border-border bg-card overflow-hidden max-h-[380px] overflow-y-auto">
                  <Table className="text-xs">
                    <TableHeader className="bg-muted/50 sticky top-0 z-10">
                      <TableRow>
                        <TableHead className="py-2 px-3 font-semibold">Wire Field</TableHead>
                        <TableHead className="py-2 px-3 font-semibold">Data Type</TableHead>
                        <TableHead className="py-2 px-3 font-semibold">Requirement</TableHead>
                        <TableHead className="py-2 px-3 font-semibold">Description</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {targetFields.map((t) => (
                        <TableRow key={t.name}>
                          <TableCell className="font-mono font-medium py-2 px-3">
                            {t.name}
                          </TableCell>
                          <TableCell className="font-mono text-muted-foreground py-2 px-3">
                            {t.type}
                          </TableCell>
                          <TableCell className="py-2 px-3">
                            {t.required ? (
                              <Badge
                                variant="secondary"
                                className="text-[10px] font-medium h-5 px-1.5"
                              >
                                Required
                              </Badge>
                            ) : (
                              <span className="text-muted-foreground text-xs">Optional</span>
                            )}
                          </TableCell>
                          <TableCell className="text-muted-foreground py-2 px-3">
                            {t.description ?? '—'}
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </div>
              </div>
            </div>
          </CardContent>
        </Card>
      </TabsContent>
    </Tabs>
  );
}
