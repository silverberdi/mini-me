export interface HumanGateDisplayOption {
  label: string;
  original: string;
  description: string;
  value: string;
  source?: string;
}

export interface HumanGateDisplayItem {
  id: string;
  text: string;
  source?: string;
  diagnostic?: string;
}

export interface HumanGatePresentation {
  summary: string;
  pendingItems: HumanGateDisplayItem[];
  options: HumanGateDisplayOption[];
}

function cleanItems(value: unknown): HumanGateDisplayItem[] {
  const values = typeof value === 'string' ? value.split(';').map(item => item.trim()).filter(Boolean) : Array.isArray(value) ? value : [];
  return values.flatMap((item, index) => {
    if (typeof item === 'string') return [{ id: `elemento-${index + 1}`, text: item }];
    if (!item || typeof item !== 'object') return [];
    const record = item as Record<string, unknown>;
    const text = [record['text'], record['description'], record['reason'], record['title']].find(value => typeof value === 'string' && value.trim()) as string | undefined;
    if (!text) return [];
    return [{
      id: String(record['id'] || record['task_id'] || record['scenario_id'] || `elemento-${index + 1}`),
      text: text.trim(),
      source: typeof record['source'] === 'string' ? record['source'] : undefined,
      diagnostic: typeof record['diagnostic_es'] === 'string' ? record['diagnostic_es'] : undefined,
    }];
  });
}

export function normalizeHumanGatePayload(payload: any): HumanGatePresentation {
  const source = payload && typeof payload === 'object' ? payload : {};
  const pendingItems = cleanItems(source['pending_items_detail'] || source['pending_items']).length
    ? cleanItems(source['pending_items_detail'] || source['pending_items'])
    : cleanItems(source['blockers'] || source['pending_tasks'] || source['description']);
  const rawOptions = Array.isArray(source['options']) ? source['options'] : [];
  const translated = Array.isArray(source['options_es']) ? source['options_es'] : [];
  const explanations = Array.isArray(source['option_explanations']) ? source['option_explanations'] : [];
  const options = rawOptions.map((option: any, index: number) => {
    const original = typeof option === 'string'
      ? option
      : String(option?.label || option?.id || option?.response_text || '');
    const explanation = explanations[index];
    return {
      label: String(translated[index] || option?.label_es || original || `Opción ${index + 1}`).trim(),
      original,
      description: typeof explanation === 'string'
        ? explanation
        : String(explanation?.consequence || option?.description || 'La consecuencia de esta opción no está disponible; el Run permanece detenido hasta la validación del workflow.').trim(),
      value: typeof option === 'object' ? String(option?.response_text || option?.label || option?.id || '') : original,
      source: typeof option === 'object' ? option?.source : undefined,
    };
  });
  return {
    summary: String(source['summary_es'] || source['explanation_es'] || source['description'] || 'El workflow está detenido y necesita una decisión humana; falta contexto funcional para explicar el motivo completo.').trim(),
    pendingItems: pendingItems.length ? pendingItems : [{ id: 'contexto-del-gate', text: 'No hay elementos pendientes descritos en el payload; el Run permanece detenido y no se infiere una transición.' }],
    options,
  };
}
