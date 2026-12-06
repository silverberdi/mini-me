export interface HumanGateDisplayOption {
  label: string;
  original: string;
  description: string;
  value: string;
  source: 'native' | 'system_generated';
}

export interface HumanGateDisplayItem {
  id: string;
  text: string;
  source?: string;
  diagnostic?: string;
}

export interface HumanGatePresentation {
  summary: string;
  question: string;
  recommendation: string;
  stageContext: string;
  candidateContext: string;
  pendingItems: HumanGateDisplayItem[];
  options: HumanGateDisplayOption[];
}

type RecordValue = Record<string, unknown>;

function record(value: unknown): RecordValue {
  return value && typeof value === 'object' ? value as RecordValue : {};
}

function text(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

function items(value: unknown): HumanGateDisplayItem[] {
  const values = typeof value === 'string'
    ? value.split(';').map(item => item.trim()).filter(Boolean)
    : Array.isArray(value) ? value : [];
  return values.flatMap((item, index) => {
    if (typeof item === 'string') return [{ id: `elemento-${index + 1}`, text: item }];
    if (!item || typeof item !== 'object') return [];
    const entry = item as RecordValue;
    const itemText = text(entry['text'] || entry['description'] || entry['reason'] || entry['title']);
    if (!itemText) return [];
    return [{
      id: text(entry['id'] || entry['task_id'] || entry['scenario_id']) || `elemento-${index + 1}`,
      text: itemText,
      source: text(entry['source']) || undefined,
      diagnostic: text(entry['diagnostic_es']) || undefined,
    }];
  });
}

/** Adapt the canonical API projection to the component's display types. */
export function normalizeHumanGatePayload(payload: unknown): HumanGatePresentation {
  const source = record(payload);
  const rawOptions = Array.isArray(source['options']) ? source['options'] : [];
  const labels = Array.isArray(source['options_es']) ? source['options_es'] : [];
  const origins = Array.isArray(source['option_sources']) ? source['option_sources'] : [];
  const explanations = Array.isArray(source['option_explanations']) ? source['option_explanations'] : [];
  const pendingItems = items(source['affected_items_detail']).length
    ? items(source['affected_items_detail'])
    : items(source['pending_items_detail']).length
      ? items(source['pending_items_detail'])
      : items(source['pending_items']);

  return {
    summary: text(source['summary_es']),
    question: text(source['question_es'] || source['question'] || source['prompt']),
    recommendation: text(source['recommended_answer_es'] || source['recommended_answer']),
    stageContext: text(source['stage_context_es']),
    candidateContext: text(source['candidate_context_es']),
    pendingItems,
    options: rawOptions.map((option: unknown, index: number) => {
      const entry = record(option);
      const original = typeof option === 'string'
        ? option
        : text(entry['response_text'] || entry['label'] || entry['id']);
      const explanation = record(explanations[index]);
      return {
        label: text(labels[index] || entry['label_es']) || `Opción ${index + 1}`,
        original,
        description: text(explanation['consequence']),
        value: typeof option === 'string'
          ? option
          : text(entry['response_text'] || entry['label'] || entry['id']),
        source: text(entry['source'] || origins[index]) === 'system_generated' ? 'system_generated' : 'native',
      };
    }),
  };
}

function append(lines: string[], label: string, value: unknown): void {
  const content = text(value);
  if (content) lines.push(`${label}: ${content}`);
}

/** Build a plain-text snapshot from the current Run and its canonical gate projection. */
export function formatHumanGateForClipboard(runValue: unknown, payloadValue: unknown): string {
  const run = record(runValue);
  const payload = record(payloadValue);
  const presentation = normalizeHumanGatePayload(payload);
  const lines: string[] = ['Atención humana requerida'];

  append(lines, 'Proyecto', run['project_id'] || payload['project_id']);
  append(lines, 'Run', run['run_id'] || payload['run_id']);
  append(lines, 'Request', run['request_id'] || payload['request_id']);
  append(lines, 'Issue', payload['issue_number'] || payload['github_issue_number'] || run['issue_number']);
  append(lines, 'Change', run['change_name'] || payload['change_name']);
  append(lines, 'Etapa', run['stage'] || payload['stage']);
  append(lines, 'Pregunta vigente', payload['question_es'] || payload['question'] || payload['prompt']);
  append(lines, 'Resumen', payload['summary_es']);
  append(lines, 'Contexto de etapa', presentation.stageContext);
  append(lines, 'Contexto del candidato', presentation.candidateContext);

  const affected = items(payload['affected_items_detail']).length
    ? items(payload['affected_items_detail'])
    : items(payload['affected_items']).length
      ? items(payload['affected_items'])
      : [];
  if (affected.length) {
    lines.push('', 'Elementos afectados:');
    for (const item of affected) lines.push(`- ${item.id ? `${item.id}: ` : ''}${item.text}${item.source ? ` (Fuente: ${item.source})` : ''}`);
  }
  const pending = items(payload['pending_items_detail']).length
    ? items(payload['pending_items_detail'])
    : items(payload['pending_items']).length
      ? items(payload['pending_items'])
      : presentation.pendingItems;
  const additionalPending = pending.filter(item => !affected.some(
    affectedItem => affectedItem.id === item.id && affectedItem.text === item.text,
  ));
  if (additionalPending.length) {
    lines.push('', 'Pendientes:');
    for (const item of additionalPending) lines.push(`- ${item.id ? `${item.id}: ` : ''}${item.text}${item.source ? ` (Fuente: ${item.source})` : ''}`);
  }

  const findings = Array.isArray(payload['review_findings']) ? payload['review_findings'] : [];
  if (findings.length) {
    lines.push('', 'Hallazgos:');
    for (const rawFinding of findings) {
      const finding = record(rawFinding);
      const location = text(finding['location']);
      const summary = text(finding['violated_requirement'] || finding['expected_correction'] || finding['description']);
      const detail = [location, summary].filter(Boolean).join(': ');
      if (detail) lines.push(`- ${detail}`);
    }
  }

  if (presentation.options.length) {
    lines.push('', 'Opciones:');
    for (const option of presentation.options) {
      const origin = option.source === 'system_generated' ? 'Sugerencia del sistema' : 'Opción nativa';
      lines.push(`- ${option.label} [${origin}]`);
      append(lines, '  Valor original', option.original);
      append(lines, '  Consecuencia', option.description);
    }
  }

  append(lines, 'Recomendación informativa', presentation.recommendation);
  return lines.join('\n');
}
