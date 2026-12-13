export interface PipelineStage {
  readonly key: string;
  readonly label: string;
}

export const PIPELINE_STAGES: readonly PipelineStage[] = Object.freeze([
  { key: 'ADMITTED', label: 'Admisión' },
  { key: 'EXPLORING', label: 'Exploración' },
  { key: 'PROPOSING', label: 'Propuesta' },
  { key: 'PROPOSAL_REVIEW', label: 'Review Propuesta' },
  { key: 'IMPLEMENTING', label: 'Implementación' },
  { key: 'RUNNING_TESTS', label: 'Tests' },
  { key: 'VERIFYING', label: 'Verificación' },
  { key: 'CODE_REVIEW', label: 'Review Código' },
  { key: 'PREPARING_PR', label: 'Preparar PR' },
  { key: 'COMPLETED', label: 'Cierre' },
]);

export const STAGE_ILLUSTRATION_PATHS: Readonly<Record<string, string>> = Object.freeze({
  ADMITTED: '/illustrations/admitted.png',
  PREPARING_EXECUTION: '/illustrations/admitted.png',
  EXPLORING: '/illustrations/exploring.png',
  PROPOSING: '/illustrations/proposing.png',
  VALIDATING: '/illustrations/proposing.png',
  PROPOSAL_REVIEW: '/illustrations/proposal-review.png',
  READY_TO_APPLY: '/illustrations/implementing.png',
  IMPLEMENTING: '/illustrations/implementing.png',
  RUNNING_TESTS: '/illustrations/running-tests.png',
  RUNNING_CHECKS: '/illustrations/running-tests.png',
  VERIFYING: '/illustrations/verifying.png',
  CODE_REVIEW: '/illustrations/code-review.png',
  PREPARING_PR: '/illustrations/preparing-pr.png',
  READY_FOR_PR: '/illustrations/preparing-pr.png',
  PR1_PENDING: '/illustrations/preparing-pr.png',
  PR1_MERGED: '/illustrations/preparing-pr.png',
  POST_PR1_E2E_PENDING: '/illustrations/running-tests.png',
  DOC_CLOSING: '/illustrations/verifying.png',
  PR2_PENDING: '/illustrations/preparing-pr.png',
  PR2_MERGED: '/illustrations/completed.png',
  COMPLETED: '/illustrations/completed.png',
});

export interface GlobalPipelineProgress {
  readonly step: number;
  readonly total: number;
  readonly percent: number;
  readonly label: string;
  readonly stageKey: string;
}

export interface NonOpenSpecStageProgress {
  readonly title: string;
  readonly detail: string;
  readonly percent: number | null;
  readonly indeterminate: boolean;
  readonly tone: 'sky' | 'emerald' | 'rose' | 'amber';
  readonly url: string | null;
}

const ORDERED_GLOBAL_STAGES: readonly PipelineStage[] = Object.freeze([
  { key: 'ADMITTED', label: 'Admisión' },
  { key: 'EXPLORING', label: 'Exploración' },
  { key: 'PROPOSING', label: 'Propuesta' },
  { key: 'PROPOSAL_REVIEW', label: 'Review Propuesta' },
  { key: 'IMPLEMENTING', label: 'Implementación' },
  { key: 'RUNNING_TESTS', label: 'Tests' },
  { key: 'VERIFYING', label: 'Verificación' },
  { key: 'CODE_REVIEW', label: 'Review Código' },
  { key: 'PR1_PENDING', label: 'PR1 Implementación' },
  { key: 'POST_PR1_E2E_PENDING', label: 'E2E Staging' },
  { key: 'DOC_CLOSING', label: 'Sync / Archive' },
  { key: 'PR2_PENDING', label: 'PR2 Documental' },
  { key: 'COMPLETED', label: 'Cierre' },
]);

const GLOBAL_STAGE_ALIAS: Readonly<Record<string, string>> = Object.freeze({
  PREPARING_EXECUTION: 'ADMITTED',
  VALIDATING: 'PROPOSING',
  READY_TO_APPLY: 'IMPLEMENTING',
  RUNNING_CHECKS: 'RUNNING_TESTS',
  PREPARING_PR: 'PR1_PENDING',
  READY_FOR_PR: 'PR1_PENDING',
  PR1_MERGED: 'POST_PR1_E2E_PENDING',
  PR2_MERGED: 'COMPLETED',
});

const NATIVE_OPENSPEC_STAGES = new Set<string>([
  'ADMITTED',
  'PREPARING_EXECUTION',
  'EXPLORING',
  'PROPOSING',
  'VALIDATING',
  'PROPOSAL_REVIEW',
  'READY_TO_APPLY',
  'IMPLEMENTING',
  'VERIFYING',
  'CODE_REVIEW',
  'DOC_CLOSING',
  'COMPLETED',
]);

export function getGlobalPipelineProgress(stage: string | null | undefined): GlobalPipelineProgress {
  const total = ORDERED_GLOBAL_STAGES.length;
  if (!stage) {
    return { step: 0, total, percent: 0, label: 'Sin etapa', stageKey: '' };
  }
  const normalized = GLOBAL_STAGE_ALIAS[stage] ?? stage;
  const idx = ORDERED_GLOBAL_STAGES.findIndex(item => item.key === normalized);
  if (idx === -1) {
    return { step: 0, total, percent: 0, label: stage, stageKey: stage };
  }
  const step = idx + 1;
  const percent = Math.round((step / total) * 100);
  return {
    step,
    total,
    percent,
    label: ORDERED_GLOBAL_STAGES[idx].label,
    stageKey: stage,
  };
}

export function getNonOpenSpecStageProgress(
  run: { stage?: string | null; stop_details?: Record<string, any> | null } | null | undefined
): NonOpenSpecStageProgress | null {
  const stage = run?.stage;
  if (!stage || NATIVE_OPENSPEC_STAGES.has(stage)) {
    return null;
  }
  const details = run?.stop_details ?? {};

  if (stage === 'POST_PR1_E2E_PENDING') {
    const ev = details['post_pr1_e2e_evidence'];
    if (!ev || typeof ev !== 'object') {
      return null;
    }
    const checkName = String(ev['check_name'] || 'e2e-staging');
    const envName = String(ev['environment'] || 'staging');
    const status = String(ev['status'] || 'missing').toLowerCase();
    const conclusion = ev['conclusion'] ? String(ev['conclusion']).toLowerCase() : null;
    const url = typeof ev['url'] === 'string' && ev['url'] ? ev['url'] : null;
    if (status === 'completed' && conclusion === 'success') {
      return {
        title: `E2E ${envName} (${checkName})`,
        detail: 'PASS',
        percent: 100,
        indeterminate: false,
        tone: 'emerald',
        url,
      };
    }
    if (
      status === 'completed' ||
      status === 'sha_mismatch' ||
      status === 'lookup_error' ||
      status === 'invalid_sha' ||
      status === 'unobservable'
    ) {
      return {
        title: `E2E ${envName} (${checkName})`,
        detail: conclusion ? `FALLO (${conclusion})` : status,
        percent: 100,
        indeterminate: false,
        tone: 'rose',
        url,
      };
    }
    return {
      title: `E2E ${envName} (${checkName})`,
      detail: status === 'missing' ? 'Esperando despacho en GitHub' : `En curso (${status})`,
      percent: null,
      indeterminate: true,
      tone: 'sky',
      url,
    };
  }

  if (stage === 'PR1_PENDING' || stage === 'RUNNING_TESTS' || stage === 'RUNNING_CHECKS') {
    const rawChecks = Array.isArray(details['required_project_ci_checks'])
      ? details['required_project_ci_checks']
      : Array.isArray(details['checks'])
        ? details['checks']
        : null;
    if (!rawChecks || rawChecks.length === 0) {
      return null;
    }
    const total = rawChecks.length;
    const completed = rawChecks.filter(
      (c: any) => String(c?.status || '').toLowerCase() === 'completed'
    ).length;
    const hasFailure = rawChecks.some((c: any) => {
      const st = String(c?.status || '').toLowerCase();
      const concl = String(c?.conclusion || '').toLowerCase();
      return (st === 'completed' && concl !== 'success') || st === 'identity_mismatch';
    });
    const firstUrl =
      rawChecks.find((c: any) => typeof c?.html_url === 'string' && c.html_url)?.html_url ?? null;
    const percent = Math.round((completed / total) * 100);
    return {
      title: stage === 'PR1_PENDING' ? 'Checks requeridos de PR1' : 'Ejecución de checks / tests',
      detail: `${completed}/${total} completados`,
      percent: completed === 0 && !hasFailure ? null : percent,
      indeterminate: completed < total && !hasFailure,
      tone: hasFailure ? 'rose' : completed === total ? 'emerald' : 'sky',
      url: firstUrl,
    };
  }

  return null;
}

export function getStageIllustrationPath(stage: string | null | undefined): string | null {
  return stage ? STAGE_ILLUSTRATION_PATHS[stage] ?? null : null;
}

export function getStagePanelClass(stageKey: string, currentStage: string | null | undefined): string {
  const currentIndex = PIPELINE_STAGES.findIndex(stage => stage.key === currentStage);
  const stageIndex = PIPELINE_STAGES.findIndex(stage => stage.key === stageKey);

  if (stageKey === currentStage) {
    return 'border-sky-500 bg-sky-500/10 text-sky-300 shadow-md shadow-sky-500/10';
  }
  if (currentIndex !== -1 && stageIndex !== -1 && stageIndex < currentIndex) {
    return 'border-emerald-500/30 bg-emerald-500/5 text-emerald-400';
  }
  return 'border-slate-800 bg-slate-900/40 text-slate-500';
}

export function getStageBadgeClass(stageKey: string, currentStage: string | null | undefined): string {
  const currentIndex = PIPELINE_STAGES.findIndex(stage => stage.key === currentStage);
  const stageIndex = PIPELINE_STAGES.findIndex(stage => stage.key === stageKey);

  if (stageKey === currentStage) {
    return 'bg-sky-500 text-white animate-pulse';
  }
  if (currentIndex !== -1 && stageIndex !== -1 && stageIndex < currentIndex) {
    return 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/40';
  }
  return 'bg-slate-800 text-slate-500';
}
