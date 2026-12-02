import { Input } from '@soopa/ui/components/ui/input';
import { Label } from '@soopa/ui/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@soopa/ui/components/ui/select';
import { Switch } from '@soopa/ui/components/ui/switch';
import type React from 'react';
import { type ContentMatchRulePayload, SEGMENT_RULE_PRESETS } from '../types';

export const JSONPATH_PRESET_ID = '__JSONPATH__';

export interface ContentRuleFormState {
  readonly enabled: boolean;
  readonly presetId: string;
  readonly segment: string;
  readonly qualifierElement: string;
  readonly qualifierValue: string;
  readonly valueElement: string;
  readonly jsonPath: string;
  readonly equalsValue: string;
}

export function resolveInitialRuleState(
  rule: ContentMatchRulePayload | null | undefined,
): ContentRuleFormState {
  const firstPreset = SEGMENT_RULE_PRESETS[0];
  if (!rule) {
    return {
      enabled: false,
      presetId: firstPreset.id,
      segment: firstPreset.segment,
      qualifierElement: firstPreset.qualifierElement,
      qualifierValue: firstPreset.defaultQualifierValue,
      valueElement: firstPreset.valueElement,
      jsonPath: '',
      equalsValue: '',
    };
  }
  if (rule.rule_type === 'JSONPATH') {
    return {
      enabled: true,
      presetId: JSONPATH_PRESET_ID,
      segment: firstPreset.segment,
      qualifierElement: firstPreset.qualifierElement,
      qualifierValue: firstPreset.defaultQualifierValue,
      valueElement: firstPreset.valueElement,
      jsonPath: rule.path,
      equalsValue: rule.equals,
    };
  }
  const matchedPreset = SEGMENT_RULE_PRESETS.find(
    (p) =>
      p.segment === rule.segment.toUpperCase() &&
      p.valueElement === rule.value_element.toUpperCase(),
  );
  return {
    enabled: true,
    presetId: matchedPreset?.id ?? firstPreset.id,
    segment: rule.segment,
    qualifierElement: rule.qualifier_element ?? '',
    qualifierValue: rule.qualifier_value ?? '',
    valueElement: rule.value_element,
    jsonPath: '',
    equalsValue: rule.equals,
  };
}

export type ContentRuleBuildResult =
  | { readonly ok: true; readonly payload: ContentMatchRulePayload | null }
  | { readonly ok: false; readonly error: string };

export function buildContentRulePayload(
  ruleForm: ContentRuleFormState,
  effectiveDocType: string,
): ContentRuleBuildResult {
  if (!ruleForm.enabled) {
    return { ok: true, payload: null };
  }
  const trimmedEquals = ruleForm.equalsValue.trim();
  if (!trimmedEquals) {
    return { ok: false, error: 'Enter the expected match value for the content rule.' };
  }
  if (ruleForm.presetId === JSONPATH_PRESET_ID) {
    const trimmedPath = ruleForm.jsonPath.trim();
    if (!trimmedPath.startsWith('$')) {
      return { ok: false, error: 'JSONPath expression must start with "$".' };
    }
    return {
      ok: true,
      payload: {
        rule_type: 'JSONPATH',
        transaction_type: effectiveDocType,
        path: trimmedPath,
        equals: trimmedEquals,
      },
    };
  }
  const trimmedSeg = ruleForm.segment.trim().toUpperCase();
  const trimmedValEl = ruleForm.valueElement.trim().toUpperCase();
  const trimmedQualEl = ruleForm.qualifierElement.trim().toUpperCase();
  const trimmedQualVal = ruleForm.qualifierValue.trim();
  if (!trimmedSeg || !trimmedValEl) {
    return { ok: false, error: 'Segment tag and value element are required.' };
  }
  if (Boolean(trimmedQualEl) !== Boolean(trimmedQualVal)) {
    return {
      ok: false,
      error: 'Provide both Qualifier Element and Qualifier Value, or leave both empty.',
    };
  }
  return {
    ok: true,
    payload: {
      rule_type: 'SEGMENT_QUALIFIER',
      transaction_type: effectiveDocType,
      segment: trimmedSeg,
      qualifier_element: trimmedQualEl || null,
      qualifier_value: trimmedQualVal || null,
      value_element: trimmedValEl,
      equals: trimmedEquals,
    },
  };
}

export interface ContentMatchRuleFieldsProps {
  readonly ruleForm: ContentRuleFormState;
  readonly setRuleForm: React.Dispatch<React.SetStateAction<ContentRuleFormState>>;
  readonly disabled: boolean;
}

export function ContentMatchRuleFields({
  ruleForm,
  setRuleForm,
  disabled,
}: ContentMatchRuleFieldsProps) {
  const handleSelectRulePreset = (presetId: string) => {
    if (presetId === JSONPATH_PRESET_ID) {
      setRuleForm((prev) => ({ ...prev, presetId }));
      return;
    }
    const preset = SEGMENT_RULE_PRESETS.find((p) => p.id === presetId);
    if (!preset) return;
    setRuleForm((prev) => ({
      ...prev,
      presetId: preset.id,
      segment: preset.segment,
      qualifierElement: preset.qualifierElement,
      qualifierValue: preset.defaultQualifierValue,
      valueElement: preset.valueElement,
    }));
  };

  return (
    <div className="space-y-3 border-t border-border pt-4">
      <div className="flex items-center justify-between gap-4">
        <Label htmlFor="inb_content_rule_toggle" className="cursor-pointer text-xs font-medium">
          Content Match Rule
        </Label>
        <Switch
          id="inb_content_rule_toggle"
          checked={ruleForm.enabled}
          onCheckedChange={(checked) => setRuleForm((prev) => ({ ...prev, enabled: checked }))}
          disabled={disabled}
        />
      </div>

      {ruleForm.enabled ? (
        <div className="space-y-3.5 rounded-md border border-input bg-card p-3.5">
          <div className="space-y-1.5">
            <Label htmlFor="inb_rule_preset">Segment Rule Preset</Label>
            <Select
              value={ruleForm.presetId}
              onValueChange={handleSelectRulePreset}
              disabled={disabled}
            >
              <SelectTrigger id="inb_rule_preset">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {SEGMENT_RULE_PRESETS.map((preset) => (
                  <SelectItem key={preset.id} value={preset.id}>
                    {preset.label}
                  </SelectItem>
                ))}
                <SelectItem value={JSONPATH_PRESET_ID}>
                  Advanced: Custom JSONPath Expression
                </SelectItem>
              </SelectContent>
            </Select>
          </div>

          {ruleForm.presetId === JSONPATH_PRESET_ID ? (
            <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="inb_rule_jsonpath">JSONPath Expression *</Label>
                <Input
                  id="inb_rule_jsonpath"
                  value={ruleForm.jsonPath}
                  onChange={(e) => setRuleForm((prev) => ({ ...prev, jsonPath: e.target.value }))}
                  placeholder="$..N1[?(@.N101=='BT')].N104"
                  className="font-mono text-xs"
                  disabled={disabled}
                  required
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="inb_rule_jp_equals">Expected Value *</Label>
                <Input
                  id="inb_rule_jp_equals"
                  value={ruleForm.equalsValue}
                  onChange={(e) =>
                    setRuleForm((prev) => ({ ...prev, equalsValue: e.target.value }))
                  }
                  placeholder="e.g. BLUEBUFFALO"
                  className="font-mono text-xs uppercase"
                  disabled={disabled}
                  required
                />
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
              <div className="space-y-1.5">
                <Label htmlFor="inb_rule_seg">Segment *</Label>
                <Input
                  id="inb_rule_seg"
                  value={ruleForm.segment}
                  onChange={(e) => setRuleForm((prev) => ({ ...prev, segment: e.target.value }))}
                  placeholder="L11"
                  className="font-mono text-xs uppercase"
                  disabled={disabled}
                  required
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="inb_rule_qual_el">Qual. Element</Label>
                <Input
                  id="inb_rule_qual_el"
                  value={ruleForm.qualifierElement}
                  onChange={(e) =>
                    setRuleForm((prev) => ({
                      ...prev,
                      qualifierElement: e.target.value,
                    }))
                  }
                  placeholder="L1102"
                  className="font-mono text-xs uppercase"
                  disabled={disabled}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="inb_rule_qual_val">Qual. Value</Label>
                <Input
                  id="inb_rule_qual_val"
                  value={ruleForm.qualifierValue}
                  onChange={(e) =>
                    setRuleForm((prev) => ({ ...prev, qualifierValue: e.target.value }))
                  }
                  placeholder="CR"
                  className="font-mono text-xs uppercase"
                  disabled={disabled}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="inb_rule_val_el">Value Element *</Label>
                <Input
                  id="inb_rule_val_el"
                  value={ruleForm.valueElement}
                  onChange={(e) =>
                    setRuleForm((prev) => ({ ...prev, valueElement: e.target.value }))
                  }
                  placeholder="L1101"
                  className="font-mono text-xs uppercase"
                  disabled={disabled}
                  required
                />
              </div>
              <div className="col-span-2 space-y-1.5 sm:col-span-1">
                <Label htmlFor="inb_rule_equals">Equals *</Label>
                <Input
                  id="inb_rule_equals"
                  value={ruleForm.equalsValue}
                  onChange={(e) =>
                    setRuleForm((prev) => ({ ...prev, equalsValue: e.target.value }))
                  }
                  placeholder="BLUEBUFFALO"
                  className="font-mono text-xs uppercase"
                  disabled={disabled}
                  required
                />
              </div>
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}
