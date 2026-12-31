import { Component, ElementRef, ViewChild, computed, effect, signal, inject, OnDestroy } from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterModule, ActivatedRoute } from '@angular/router';
import { FormsModule } from '@angular/forms';
import { RefreshService } from '../../core/refresh.service';
import { ApiService } from '../../core/api.service';
import {
  getGlobalPipelineProgress,
  getNonOpenSpecStageProgress,
  getStageBadgeClass,
  getStageIllustrationPath,
  getStagePanelClass,
  PIPELINE_STAGES,
} from '../../shared/pipeline-stage-presentation';
import { formatHumanGateForClipboard, normalizeHumanGatePayload, HumanGateDisplayOption, HumanGateDisplayItem } from './human-gate-presentation';

interface RunWatchdogData {
  run_id: string;
  project_id: string;
  stage: string;
  stage_started_at: string | null;
  last_activity_at: string | null;
  elapsed_stage_seconds: number | null;
  elapsed_activity_seconds: number | null;
  activity_state: 'recent' | 'stalled' | 'unknown';
  active_invocation: {
    attempt_id: string;
    stage: string;
    execution_role: string | null;
    provider_id: string | null;
    model_id: string | null;
    started_at: string;
  } | null;
  latest_worktree_recovery: {
    event_type: string;
    observed_at: string;
    evidence: Record<string, unknown>;
  } | null;
  inactive_threshold_minutes: number;
  items: Array<{ id: string; status: string; root_cause: string; summary: string; action: string | null; action_result: Record<string, unknown>; created_at: string }>;
}

@Component({
  selector: 'app-trabajo-actual',
  standalone: true,
  imports: [CommonModule, RouterModule, FormsModule],
  template: `
    <div class="space-y-6">
      <!-- Header (compact, without outer card or explanatory subtitle) -->
      <div class="grid gap-2 md:grid-cols-[minmax(0,1fr)_minmax(8rem,10rem)] md:items-center" data-testid="trabajo-actual-header">
        <div class="min-w-0">
          <h1 class="text-xl font-bold tracking-tight text-white flex items-center gap-3">
            <span>Trabajo Actual</span>
          </h1>
          <a routerLink="/trabajo" data-testid="back-to-work" class="mt-1.5 inline-flex max-w-full shrink-0 items-center gap-1.5 whitespace-nowrap px-3.5 py-1 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-semibold text-slate-300 transition-colors">
            <span>&larr;</span>
            <span>Volver a Trabajo</span>
          </a>
        </div>
        <div *ngIf="stageIllustrationPath() as illustrationPath" class="flex h-16 min-w-0 items-center justify-center md:h-20" data-testid="stage-illustration-slot">
          <img [src]="illustrationPath" alt="" data-testid="stage-illustration" class="h-full w-full object-contain object-center" />
        </div>
      </div>

      <div *ngIf="cancellationMessage()" class="p-4 rounded-xl text-sm"
           [ngClass]="cancellationSuccess() ? 'bg-emerald-500/10 border border-emerald-500/30 text-emerald-200' : 'bg-rose-500/10 border border-rose-500/30 text-rose-200'"
           role="status" aria-live="polite" data-testid="run-cancellation-result">
        {{ cancellationMessage() }}
      </div>

      <!-- No Run Available State -->
      <div *ngIf="!targetRun()" class="bg-slate-800/30 rounded-2xl border border-slate-700/40 p-12 text-center">
        <div class="w-12 h-12 rounded-full bg-slate-800 flex items-center justify-center mx-auto mb-4 text-slate-500 text-xl">
          ⚙️
        </div>
        <h3 class="text-base font-semibold text-slate-300">No hay un Run disponible para supervisión</h3>
        <p class="text-sm text-slate-500 mt-1 max-w-sm mx-auto">
          El Run solicitado no fue expuesto o no existe una ejecución activa en el proyecto seleccionado.
        </p>
      </div>

      <!-- Run Content -->
      <div *ngIf="targetRun()" class="space-y-6">
        <section *ngIf="runReservations().length" aria-label="Reservas de presupuesto del Run"
                 class="rounded-xl border border-slate-700 bg-slate-800/40 p-4" data-testid="run-budget-reservations">
          <h2 class="font-semibold text-white">Presupuesto registrado</h2>
          <div class="mt-3 grid gap-3 sm:grid-cols-2">
            <article *ngFor="let reservation of runReservations()" class="rounded-lg bg-slate-900/70 p-3 text-sm">
              <div class="flex justify-between gap-3"><span class="text-slate-400">{{ reservation['role'] || reservation['stage'] || 'Reserva' }}</span><strong>{{ reservation['status'] }}</strong></div>
              <div class="mt-2 text-xs text-slate-300">Autorizado: {{ reservation['reserved_amount_usd'] ?? '—' }} USD</div>
              <div class="text-xs text-slate-300">Registrado: {{ reservation['consumed_amount_usd'] ?? '—' }} USD</div>
              <div class="text-xs text-slate-400">Tokens registrados: {{ reservation['consumed_input_tokens'] ?? 0 }} entrada · {{ reservation['consumed_output_tokens'] ?? 0 }} salida</div>
            </article>
          </div>
        </section>
        <!-- Consolidated Run Summary and Pipeline -->
        <section class="bg-slate-800/40 rounded-2xl border border-slate-700/50 p-5 backdrop-blur-sm space-y-4"
                 aria-label="Resumen y pipeline del Run" data-testid="run-summary-pipeline">
          <div class="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(12rem,15rem)] lg:items-start">
            <div class="min-w-0">
              <div class="flex items-center gap-3 flex-wrap">
                <span class="font-mono text-sm font-bold text-white" data-testid="selected-run-id">{{ targetRun()?.run_id }}</span>
                <span class="px-2.5 py-1 text-xs font-semibold rounded-lg"
                      [ngClass]="{
                        'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20': targetRun()?.status === 'SUCCEEDED' || targetRun()?.status === 'COMPLETED',
                        'bg-sky-500/10 text-sky-400 border border-sky-500/20': targetRun()?.status === 'RUNNING' || targetRun()?.status === 'IN_PROGRESS',
                        'bg-rose-500/10 text-rose-400 border border-rose-500/20': targetRun()?.status === 'FAILED' || targetRun()?.status === 'ERRORED',
                        'bg-amber-500/10 text-amber-400 border border-amber-500/20': targetRun()?.status === 'PAUSED' || targetRun()?.status === 'WAITING' || isHumanRequired()
                      }">
                  {{ targetRun()?.status }}
                </span>
                <span *ngIf="targetRun()?.is_active" class="px-2 py-0.5 text-[11px] font-semibold rounded-full bg-sky-500/20 text-sky-300 border border-sky-500/30">
                  Activo
                </span>
              </div>
              <h2 class="text-lg font-bold text-white mt-2">{{ targetRun()?.change_name || 'Sin cambio OpenSpec asignado' }}</h2>
              <div class="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-400 font-mono mt-1">
                <span>Proyecto: <strong class="text-slate-300">{{ targetRun()?.project_id }}</strong></span>
                <span>Request: <strong class="text-slate-300">{{ targetRun()?.request_id || 'N/A' }}</strong></span>
                <span>Inicio: <strong class="text-slate-300">{{ targetRun()?.created_at || 'N/A' }}</strong></span>
              </div>
              <div *ngIf="targetRun()?.dispatch as dispatch" class="mt-3 rounded-lg border border-slate-700 bg-slate-900/70 p-3 text-xs" data-testid="durable-dispatch-projection">
                <span class="font-semibold text-sky-300">Despacho durable: {{ dispatch.status }}</span>
                <span *ngIf="dispatch.reason" class="ml-2 text-slate-400">{{ dispatch.reason }}</span>
                <span *ngIf="dispatch.attempt_id" class="ml-2 text-slate-500 font-mono">Intento {{ dispatch.attempt_number || '—' }} · {{ dispatch.attempt_id }}</span>
                <span *ngIf="dispatch.remote_identifier" class="ml-2 text-slate-400">Referencia remota: {{ dispatch.remote_identifier }}</span>
              </div>
            </div>
            <div>
              <div class="rounded-xl border border-slate-700/70 bg-slate-900/60 px-3 py-2">
                <span class="block text-[10px] uppercase tracking-wide text-slate-400 font-mono">Etapa actual</span>
                <span class="mt-1 block text-sm font-bold text-sky-400 font-mono" data-testid="current-run-stage">
                {{ targetRun()?.stage }}
                </span>
              </div>
            </div>
          </div>

          <div class="flex flex-wrap items-center justify-between gap-2 border-t border-slate-700/60 pt-3">
            <h2 class="text-sm font-bold text-white uppercase tracking-wider font-mono">Progreso del Pipeline de Orquestación</h2>
            <span class="text-xs text-slate-400 font-mono" *ngIf="globalProgress() as gp">
              Etapa {{ gp.step }}/{{ gp.total }} · {{ gp.label }} ({{ gp.percent }}%)
            </span>
          </div>

          <div *ngIf="globalProgress() as gp" class="space-y-2" data-testid="global-pipeline-progress">
            <div class="w-full h-3 rounded-full bg-slate-800/90 border border-slate-700/70 overflow-hidden"
                 role="progressbar"
                 [attr.aria-valuenow]="gp.percent"
                 aria-valuemin="0"
                 aria-valuemax="100">
              <div class="h-full rounded-full transition-all duration-500"
                   [ngClass]="gp.percent === 100 ? 'bg-emerald-500' : 'bg-sky-500'"
                   [style.width.%]="gp.percent"></div>
            </div>
          </div>

          <div *ngIf="nonOpenSpecProgress() as sub" class="p-3 rounded-xl bg-slate-900/70 border border-slate-700/70 space-y-2" data-testid="non-openspec-stage-progress">
            <div class="flex flex-wrap items-center justify-between gap-2 text-xs font-mono">
              <span class="text-slate-200 font-semibold">{{ sub.title }}</span>
              <span class="flex items-center gap-2">
                <span [ngClass]="{
                  'text-emerald-300': sub.tone === 'emerald',
                  'text-rose-300': sub.tone === 'rose',
                  'text-amber-300': sub.tone === 'amber',
                  'text-sky-300': sub.tone === 'sky'
                }">{{ sub.detail }}</span>
                <a *ngIf="sub.url" [href]="sub.url" target="_blank" rel="noopener noreferrer"
                   class="text-sky-400 underline hover:text-sky-300">Ver check</a>
              </span>
            </div>
            <div class="w-full h-2 rounded-full bg-slate-800 overflow-hidden"
                 role="progressbar"
                 [attr.aria-valuenow]="sub.indeterminate ? null : sub.percent"
                 aria-valuemin="0"
                 aria-valuemax="100">
              <div class="h-full rounded-full transition-all duration-500"
                   [ngClass]="{
                     'bg-emerald-500': sub.tone === 'emerald',
                     'bg-rose-500': sub.tone === 'rose',
                     'bg-amber-500': sub.tone === 'amber',
                     'bg-sky-500': sub.tone === 'sky',
                     'animate-pulse w-2/3': sub.indeterminate && sub.percent === null
                   }"
                   [style.width.%]="sub.percent !== null ? sub.percent : null"></div>
            </div>
          </div>

          <div class="text-xs text-slate-500 font-mono pt-2 border-t border-slate-800">
            Salidas y evidencias vinculadas a SHA duradero
          </div>

          <div *ngIf="activeApplyCycle() as cycle" class="p-3 rounded-xl bg-slate-900/70 border border-sky-500/20 text-xs font-mono text-slate-300" role="status" aria-label="Ciclo activo de Apply">
            Ciclo de Apply: <strong class="text-white">{{ cycle.attempts }}/{{ cycle.hard_limit }}</strong>
            <span class="text-slate-500"> · Sin progreso: {{ cycle.no_progress }}/{{ cycle.no_progress_limit }}</span>
          </div>

          <div class="rounded-xl border border-slate-700/70 bg-slate-900/60 px-3 py-2.5" aria-label="Complejidad asignada" data-testid="assigned-complexity-summary">
            <div class="flex items-center justify-between gap-2">
              <span class="text-[10px] uppercase tracking-wide text-slate-400 font-mono">Complejidad</span>
              <strong class="text-xs font-bold text-sky-300 font-mono">{{ assignedComplexity() }}</strong>
            </div>
            <p *ngIf="complexityEvidence()" class="mt-1 text-[11px] text-slate-300 whitespace-pre-wrap">
              <strong class="text-slate-400">Evidencia:</strong> {{ complexityEvidence() }}
            </p>
            <p *ngIf="isHighComplexity()" class="mt-1 text-[11px] text-amber-200" role="status">
              La complejidad alta requiere revisión de propuesta y revisión de código; esta indicación no confirma que esas revisiones ya hayan ocurrido.
            </p>
          </div>

          <div *ngIf="targetRun()?.stop_details?.['apply_gate_update'] as update" class="p-3 rounded-xl bg-slate-900/70 border border-amber-500/20 text-xs text-slate-300 space-y-1" role="status" aria-label="Resultado de actualización OpenSpec del gate Apply">
            <div>Decisión del gate → OpenSpec Update: <strong class="text-white">{{ update.status }}</strong>
              <span *ngIf="update.validation?.status"> · Validación estricta: {{ update.validation.status }}</span>
            </div>
            <div *ngIf="update.error || update.question" class="text-amber-200 whitespace-pre-wrap">{{ update.error || update.question }}</div>
            <div *ngIf="update.deferred_tasks?.length" class="text-slate-400">
              Diferidas y aún pendientes: {{ update.deferred_task_details?.join(' · ') || update.deferred_tasks.join(', ') }}
            </div>
            <div *ngIf="update.before?.candidate_sha || update.after?.candidate_sha" class="font-mono text-slate-500">
              Candidato antes: {{ update.before?.candidate_sha || 'desconocido' }} · después: {{ update.after?.candidate_sha || 'sin cambio registrado' }}
            </div>
          </div>

        </section>

        <div *ngIf="isGateResponsePending()" class="p-4 rounded-xl bg-sky-500/10 border border-sky-500/30 text-sm text-sky-200" role="status" aria-live="polite">
          {{ submissionMessage() || 'Respuesta enviada, procesando…' }}
        </div>

        <!-- HUMAN_REQUIRED Interactive Attention Gate -->
        <div *ngIf="isHumanRequired()" class="p-6 rounded-2xl bg-amber-500/10 border-2 border-amber-500/40 space-y-4 shadow-xl">
          <div class="flex items-start gap-3">
            <div class="w-10 h-10 rounded-xl bg-amber-500/20 text-amber-300 flex items-center justify-center text-2xl shrink-0">
              ⚠️
            </div>
            <div>
              <div class="flex items-start justify-between gap-3 w-full">
                <h3 class="text-base font-bold text-white">Atención Humana Requerida (HUMAN_REQUIRED)</h3>
                <button type="button" data-testid="copy-human-gate" (click)="copyHumanGate()"
                        class="shrink-0 rounded-lg border border-slate-600 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-800">
                  Copiar gate
                </button>
              </div>
              <p class="text-xs text-slate-300 mt-1">
                El workflow se encuentra detenido a la espera de una aclaración o decisión explícita del operador para continuar.
              </p>
            </div>
          </div>

          <div class="p-4 rounded-xl bg-slate-900/90 border border-amber-500/30 space-y-2" data-testid="human-gate-summary">
            <span class="text-xs font-semibold uppercase tracking-wider text-amber-400 font-mono">Resumen para decidir:</span>
            <p class="text-sm text-slate-100 font-medium whitespace-pre-wrap">{{ humanGatePresentation().summary }}</p>
            <p class="text-xs text-slate-300 whitespace-pre-wrap"><strong>Contexto:</strong> {{ humanGateStageContext() }} {{ humanGateCandidateContext() }}</p>
            <p *ngIf="humanGateOriginalQuestion()" class="text-xs text-slate-400 whitespace-pre-wrap">
              <strong>Pregunta original del workflow:</strong> {{ humanGateOriginalQuestion() }}
            </p>
          </div>

          <div *ngIf="humanGatePresentation().recommendation" class="p-4 rounded-xl bg-sky-500/10 border border-sky-500/30 space-y-1" data-testid="human-gate-recommendation">
            <span class="text-xs font-semibold uppercase tracking-wider text-sky-300">Recomendación informativa</span>
            <p class="text-sm text-slate-100 whitespace-pre-wrap">{{ humanGatePresentation().recommendation }}</p>
            <p class="text-xs text-slate-400">No responde el gate ni autoriza una acción; envía tu respuesta explícita para continuar.</p>
          </div>

          <div *ngIf="clipboardMessage()" role="status" aria-live="polite" data-testid="human-gate-clipboard-feedback"
               class="rounded-lg border p-3 text-sm"
               [ngClass]="clipboardSuccess() ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-200' : 'border-rose-500/30 bg-rose-500/10 text-rose-200'">
            {{ clipboardMessage() }}
          </div>

          <section *ngIf="humanGatePendingItems().length" class="space-y-2" aria-label="Pendientes del gate">
            <h4 class="text-xs font-semibold uppercase tracking-wider text-amber-300">Pendientes y advertencias</h4>
            <ul class="space-y-2">
              <li *ngFor="let item of humanGatePendingItems()" class="p-3 rounded-xl bg-amber-500/10 border border-amber-500/20 text-sm text-amber-100 flex gap-2">
                <span aria-hidden="true">⚠️</span><span><strong *ngIf="item.id">{{ item.id }}: </strong>{{ item.text }}<small *ngIf="item.source" class="block text-slate-400 mt-1">Fuente: {{ item.source }}</small><small *ngIf="item.diagnostic" class="block text-amber-200 mt-1">{{ item.diagnostic }}</small></span>
              </li>
            </ul>
          </section>

          <!-- Apply Diagnostic Context (if available) -->
          <div *ngIf="humanGateAttempts() !== null" class="p-4 rounded-xl bg-slate-900/80 border border-slate-700/60 space-y-2 text-xs font-mono">
            <span class="text-xs font-semibold uppercase tracking-wider text-slate-300">Diagnóstico de Implementación (Apply):</span>
            <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-1 text-slate-300">
              <div>Intentos: <strong class="text-white">{{ humanGateAttempts() }}/{{ humanGateHardLimit() || 3 }}</strong></div>
              <div>Sin progreso: <strong class="text-white">{{ humanGateNoProgress() || 0 }}</strong></div>
              <div>Pruebas: <strong [ngClass]="humanGateTestsPassed() ? 'text-emerald-400' : humanGateTestsPassed() === false ? 'text-rose-400' : 'text-slate-400'">{{ humanGateTestsPassed() ? 'Aprobadas' : humanGateTestsPassed() === false ? 'Fallidas' : 'Sin ejecutar' }}</strong></div>
              <div>Candidate: <strong class="text-slate-200 truncate max-w-[120px]">{{ humanGateCandidateSha() || 'N/A' }}</strong></div>
            </div>
            <div *ngIf="humanGatePendingTasks().length > 0" class="pt-2 text-slate-400">
              <span>Tareas pendientes: </span>
              <span class="text-amber-300 font-semibold">{{ humanGatePendingTasks().join(', ') }}</span>
            </div>
            <div *ngIf="!humanGateLogsAvailable()" class="text-slate-500 italic pt-1">
              * Los registros detallados de ejecución no están disponibles en el resumen durable.
            </div>
          </div>

          <section *ngIf="humanGateFindings().length > 0" class="space-y-3" aria-label="Hallazgos de la revisión independiente">
            <section *ngFor="let finding of humanGateFindings(); let i = index" class="p-4 rounded-xl bg-slate-900/70 border border-amber-500/20 space-y-2">
              <h4 class="text-xs font-bold uppercase tracking-wider text-amber-300">Hallazgo {{ i + 1 }}</h4>
              <p class="text-sm text-slate-200">La revisión marcó un hallazgo {{ humanGateSeverityLabel(finding.severity) }} en {{ finding.location || 'una ubicación no indicada' }}.</p>
              <p *ngIf="finding.violated_requirement" class="text-sm text-slate-200"><strong>Requisito en riesgo:</strong> {{ finding.violated_requirement }}. Si no se corrige, la propuesta seguirá sin cumplirlo.</p>
              <p *ngIf="finding.expected_correction" class="text-sm text-slate-200"><strong>Corrección que pide el reviewer:</strong> {{ finding.expected_correction }}</p>
            </section>
            <div *ngIf="humanGateReviewerSummary()" class="text-xs text-slate-400 whitespace-pre-wrap">
              <strong>Resumen original del reviewer:</strong> {{ humanGateReviewerSummary() }}
            </div>
          </section>

          <section *ngIf="humanGateDisplayOptions().length > 0" class="space-y-2" aria-label="Opciones para decidir">
            <span class="text-xs font-semibold text-slate-300 font-mono">Opciones para responder a este gate: elige una acción; el efecto se valida en el workflow:</span>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <button *ngFor="let opt of humanGateDisplayOptions()"
                      type="button"
                      (click)="selectHumanGateOption(opt)"
                      class="p-3 text-left rounded-xl bg-slate-900/60 hover:bg-slate-800 border border-slate-700 hover:border-sky-500 transition-colors cursor-pointer group">
                <div class="text-xs font-bold text-white group-hover:text-sky-300">{{ opt.label }}</div>
                <div *ngIf="opt.description" class="text-[11px] text-slate-400 mt-1">{{ opt.description }}</div>
                <div *ngIf="opt.original && opt.original !== opt.label" class="text-[11px] text-slate-500 mt-1 whitespace-pre-wrap">
                  <strong>Valor original:</strong> {{ opt.original }}
                </div>
                <div *ngIf="opt.source === 'system_generated'" class="text-[10px] uppercase tracking-wide text-sky-300 mt-1">Sugerencia del sistema</div>
                <div *ngIf="opt.source === 'native'" class="text-[10px] uppercase tracking-wide text-slate-500 mt-1">Opción nativa del workflow</div>
              </button>
            </div>
          </section>

          <details class="rounded-xl border border-slate-700/70 bg-slate-950/50" data-testid="human-gate-audit">
            <summary class="cursor-pointer px-4 py-3 text-xs font-semibold text-slate-300">Detalles técnicos y auditoría</summary>
            <div class="p-4 space-y-3 text-xs text-slate-400">
              <p><strong>Gate:</strong> {{ targetRun()?.stop_details?.['human_payload']?.gate || targetRun()?.human_gate }}</p>
              <p><strong>Etapa:</strong> {{ targetRun()?.stage }}</p>
              <p *ngIf="humanGateDescription()"><strong>Descripción técnica:</strong> {{ humanGateDescription() }}</p>
              <pre *ngIf="humanGateDiff()" class="p-3 rounded-xl bg-slate-900/80 border border-slate-700 whitespace-pre-wrap overflow-x-auto">{{ humanGateDiff() }}</pre>
              <div *ngIf="humanGateAffectedItems().length" class="space-y-1">
                <strong>Elementos afectados:</strong>
                <div *ngFor="let item of humanGateAffectedItems()">{{ humanGateAffectedItemLabel(item) }}</div>
              </div>
            </div>
          </details>

          <!-- Response Form -->
          <form (submit)="submitHumanResponse($event)" class="space-y-3 pt-2">
            <div>
              <label for="clarificationInput" class="block text-xs font-medium text-slate-300 mb-1">
                Respuesta explícita del operador:
              </label>
              <textarea
                id="clarificationInput"
                rows="4"
                [ngModel]="operatorResponse()"
                (ngModelChange)="operatorResponse.set($event)"
                name="operatorResponse"
                placeholder="Escribe la respuesta, aclaración u opción seleccionada para continuar la ejecución..."
                required
                class="w-full bg-slate-950 border border-slate-700 rounded-xl p-3 text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:border-sky-500 focus:ring-1 focus:ring-sky-500">
              </textarea>
            </div>

            <div class="flex items-center justify-between">
              <span class="text-xs text-slate-400 font-mono">La respuesta se envía a la autoridad duradera del backend.</span>
              <button
                type="submit"
                [disabled]="isSubmitting() || !operatorResponse().trim()"
                class="px-5 py-2.5 rounded-xl bg-sky-600 hover:bg-sky-500 disabled:opacity-50 text-white font-semibold text-xs tracking-wide shadow-lg transition-all flex items-center gap-2 cursor-pointer">
                <span *ngIf="isSubmitting()" class="w-3.5 h-3.5 border-2 border-white/30 border-t-white rounded-full animate-spin"></span>
                <span>{{ isSubmitting() ? 'Enviando…' : 'Enviar respuesta y continuar' }}</span>
              </button>
            </div>

            <div *ngIf="submissionMessage()"
                 class="p-3 rounded-xl text-xs font-mono"
                 [ngClass]="submissionSuccess() ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20' : 'bg-rose-500/10 text-rose-400 border border-rose-500/20'">
              {{ submissionMessage() }}
            </div>
          </form>

          <section *ngIf="canCancelHumanRun()" class="pt-3 border-t border-amber-500/20 space-y-3" aria-label="Cancelar Run">
            <p class="text-xs text-slate-300">Cancelar termina este Run y libera el espacio del proyecto. No reanuda Apply ni marca el Issue como completado.</p>
            <label for="runCancellationReason" class="block text-xs font-medium text-slate-300">Motivo de cancelación:</label>
            <input id="runCancellationReason" type="text" maxlength="500"
                   [ngModel]="cancellationReason()" (ngModelChange)="cancellationReason.set($event)"
                   name="cancellationReason" class="w-full bg-slate-950 border border-slate-700 rounded-xl p-3 text-sm text-slate-100"
                   placeholder="Explica por qué se detiene este Run" />
            <button type="button" data-testid="cancel-run"
                    (click)="cancelHumanRun()"
                    [disabled]="isCancelling() || !cancellationReason().trim()"
                    class="px-4 py-2 rounded-xl border border-rose-500/40 text-rose-200 hover:bg-rose-500/10 disabled:opacity-50 text-xs font-semibold">
              {{ isCancelling() ? 'Cancelando…' : 'Cancelar Run' }}
            </button>
          </section>

          <dialog #cancelConfirmDialog
                  aria-labelledby="cancel-run-dialog-title"
                  (close)="onCancelDialogClose()"
                  class="m-auto w-[calc(100%-2rem)] max-w-md rounded-2xl border border-slate-700/80 bg-slate-900 p-6 text-slate-100 shadow-2xl">
            <h1 id="cancel-run-dialog-title" class="text-base font-bold text-slate-100">¿Cancelar este Run?</h1>
            <p class="mt-2 text-xs leading-relaxed text-slate-300">
              Se detendrá el Run <span *ngIf="cancelDialogRunId() as dialogRunId" class="font-mono text-sky-300">{{ dialogRunId }}</span> y se liberará el proyecto. El Issue no se marcará como completado.
            </p>
            <form method="dialog" class="mt-5 flex items-center justify-end gap-2">
              <button type="submit" value="cancel" autofocus
                      class="px-4 py-2 rounded-xl border border-slate-700 text-slate-200 hover:bg-slate-800 text-xs font-semibold">
                Mantener Run
              </button>
              <button type="submit" value="confirm" data-testid="confirm-cancel-run"
                      class="px-4 py-2 rounded-xl border border-rose-500/50 bg-rose-500/20 text-rose-100 hover:bg-rose-500/30 text-xs font-semibold">
                Confirmar cancelación
              </button>
            </form>
          </dialog>
        </div>

        <!-- Normal State Gate Banner (when not human required) -->
        <div *ngIf="!isHumanRequired() && !isGateResponsePending()" class="p-4 rounded-xl bg-slate-800/40 border border-slate-700/50 flex items-center justify-between text-xs text-slate-400">
          <span class="flex items-center gap-2">
            <span class="w-2 h-2 rounded-full bg-emerald-400"></span>
            <span>No existe bloqueo de atención humana activo. El workflow avanza de forma autónoma.</span>
          </span>
          <span class="font-mono text-slate-500">WAITING_CAPACITY / UNKNOWN no generan preguntas.</span>
        </div>

        <!-- Independent code review recovery -->
        <div *ngIf="canRecoverCodeReview()" class="p-6 rounded-2xl bg-violet-500/10 border-2 border-violet-500/30 space-y-4 shadow-xl">
          <div class="flex items-start gap-3">
            <div class="w-10 h-10 rounded-xl bg-violet-500/20 text-violet-300 flex items-center justify-center text-2xl shrink-0">🔍</div>
            <div>
              <h3 class="text-base font-bold text-white">Revisión independiente pendiente</h3>
              <p class="text-xs text-slate-300 mt-1">
                {{ codeReviewFailureMessage() }} Puedes autorizar una repetición sobre el mismo Run y candidato.
              </p>
            </div>
          </div>
          <div class="grid grid-cols-1 md:grid-cols-2 gap-2 text-xs font-mono text-slate-400">
            <span>Intento: <strong class="text-slate-200">{{ codeReviewAttemptId() }}</strong></span>
            <span>Candidate SHA: <strong class="text-slate-200">{{ codeReviewCandidateSha() }}</strong></span>
          </div>
          <div class="flex items-center justify-between gap-3">
            <span class="text-xs text-slate-400">El backend rechazará autorizaciones obsoletas o repetidas.</span>
            <button type="button" (click)="recoverCodeReview()" [disabled]="isRecoveringCodeReview()"
                    class="px-5 py-2.5 rounded-xl bg-violet-600 hover:bg-violet-500 disabled:opacity-50 text-white font-semibold text-xs tracking-wide shadow-lg transition-all flex items-center gap-2 cursor-pointer">
              <span *ngIf="isRecoveringCodeReview()" class="w-3.5 h-3.5 border-2 border-white/30 border-t-white rounded-full animate-spin"></span>
              <span>{{ isRecoveringCodeReview() ? 'Reanudando…' : 'Repetir revisión independiente' }}</span>
            </button>
          </div>
          <div *ngIf="codeReviewRecoveryMessage()" class="p-3 rounded-xl text-xs font-mono"
               [ngClass]="codeReviewRecoverySuccess() ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20' : 'bg-rose-500/10 text-rose-400 border border-rose-500/20'">
            {{ codeReviewRecoveryMessage() }}
          </div>
        </div>

        <!-- Independent proposal review recovery -->
        <div *ngIf="canRecoverProposalReview()" class="p-6 rounded-2xl bg-amber-500/10 border-2 border-amber-500/30 space-y-4 shadow-xl">
          <div class="flex items-start gap-3">
            <div class="w-10 h-10 rounded-xl bg-amber-500/20 text-amber-300 flex items-center justify-center text-2xl shrink-0">📋</div>
            <div>
              <h3 class="text-base font-bold text-white">Revisión de propuesta pendiente</h3>
              <p class="text-xs text-slate-300 mt-1">
                El intento anterior de revisión de propuesta no produjo un veredicto estructurado. Puedes autorizar una repetición sobre el mismo Run y candidato.
              </p>
            </div>
          </div>
          <div class="grid grid-cols-1 md:grid-cols-2 gap-2 text-xs font-mono text-slate-400">
            <span>Intento: <strong class="text-slate-200">{{ proposalReviewAttemptId() }}</strong></span>
          </div>
          <div class="flex items-center justify-between gap-3">
            <span class="text-xs text-slate-400">El backend rechazará autorizaciones obsoletas o repetidas.</span>
            <button type="button" (click)="recoverProposalReview()" [disabled]="isRecoveringProposalReview()"
                    class="px-5 py-2.5 rounded-xl bg-amber-600 hover:bg-amber-500 disabled:opacity-50 text-white font-semibold text-xs tracking-wide shadow-lg transition-all flex items-center gap-2 cursor-pointer">
              <span *ngIf="isRecoveringProposalReview()" class="w-3.5 h-3.5 border-2 border-white/30 border-t-white rounded-full animate-spin"></span>
              <span>{{ isRecoveringProposalReview() ? 'Reanudando…' : 'Repetir revisión de propuesta' }}</span>
            </button>
          </div>
          <div *ngIf="proposalReviewRecoveryMessage()" class="p-3 rounded-xl text-xs font-mono"
               [ngClass]="proposalReviewRecoverySuccess() ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20' : 'bg-rose-500/10 text-rose-400 border border-rose-500/20'">
            {{ proposalReviewRecoveryMessage() }}
          </div>
        </div>

        <section *ngIf="canRecoverNativeStage()" class="p-5 rounded-2xl bg-amber-500/10 border border-amber-500/30 space-y-3" role="status" data-testid="native-stage-recovery">
          <h3 class="text-sm font-bold text-white">Recuperación de {{ nativeRecoveryStageLabel() }}</h3>
          <p class="text-sm text-slate-200">{{ nativeRecoveryHold()?.['reason'] }}</p>
          <p class="text-xs text-slate-400">{{ nativeRecoveryHold()?.['action'] }}</p>
          <button type="button" (click)="recoverNativeStage()" [disabled]="isRecoveringNativeStage()"
                  class="px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-500 disabled:opacity-50 text-white text-xs font-semibold">
            {{ isRecoveringNativeStage() ? 'Autorizando…' : 'Autorizar y reanudar este Run' }}
          </button>
          <p *ngIf="nativeRecoveryMessage() && !nativeRecoverySuccess()"
             class="text-xs text-rose-300" aria-live="polite">{{ nativeRecoveryMessage() }}</p>
        </section>

        <div *ngIf="isNativeRecoveryPending()" class="p-4 rounded-2xl bg-emerald-500/10 border border-emerald-500/30 text-xs text-emerald-300" role="status" data-testid="native-stage-recovery-pending" aria-live="polite">
          Autorización de {{ nativeRecoveryStageLabel() }} registrada; el agente está reanudando este Run en segundo plano.
        </div>

        <!-- Diagnosis and supervision remain available after retiring the redundant identity card. -->
        <div class="bg-slate-800/40 rounded-2xl border border-slate-700/50 p-6 backdrop-blur-sm space-y-4">
            <h3 class="text-base font-semibold text-white">Diagnóstico & Supervisión</h3>
            <div class="flex flex-wrap items-center justify-between gap-3 text-xs text-slate-300">
              <div *ngIf="watchdogData() as supervision" class="space-y-1">
                <section *ngIf="supervision.active_invocation as invocation" data-testid="active-invocation-progress" class="rounded-lg border border-sky-500/30 bg-slate-900/70 p-3 space-y-1">
                  <strong class="text-sky-200">Invocación activa · {{ invocation.stage }}</strong>
                  <div>Agente: <span data-testid="invocation-role">{{ invocation.execution_role || 'No disponible' }}</span></div>
                  <div>Proveedor: <span data-testid="invocation-provider">{{ invocation.provider_id || 'No disponible' }}</span> · Modelo: <span data-testid="invocation-model">{{ invocation.model_id || 'No disponible' }}</span></div>
                  <div>Inicio real: <time [attr.datetime]="invocation.started_at">{{ invocation.started_at | date:'medium' }}</time></div>
                  <div>Tiempo transcurrido: <span data-testid="invocation-elapsed">{{ elapsedInvocationSeconds() }} s</span></div>
                </section>
                <section *ngIf="supervision.latest_worktree_recovery as recovery" data-testid="worktree-recovery-history" class="text-amber-200">
                  Última recuperación/remediación: {{ recovery.event_type }} · {{ recovery.observed_at | date:'medium' }}
                  <span *ngIf="recovery.evidence['remediated'] !== undefined"> · Remediado: {{ recovery.evidence['remediated'] ? 'Sí' : 'No' }}</span>
                </section>
                <div>Etapa: <span class="font-mono">{{ supervision.stage_started_at ? (supervision.elapsed_stage_seconds || 0) + ' s' : 'Sin evidencia' }}</span></div>
                <div class="flex items-center gap-2">Pulso de actividad:
                  <span class="h-2 w-2 rounded-full" [ngClass]="supervision.activity_state === 'recent' ? 'bg-emerald-400 animate-pulse' : supervision.activity_state === 'stalled' ? 'bg-amber-400' : 'bg-slate-500'"></span>
                  <span>{{ supervision.activity_state === 'recent' ? 'Reciente' : supervision.activity_state === 'stalled' ? 'Sin actividad durante ' + (supervision.elapsed_activity_seconds || 0) + ' s' : 'Sin evidencia' }}</span>
                </div>
                <div>Última actividad: <span class="font-mono">{{ supervision.last_activity_at ? (supervision.last_activity_at | date:'medium') : 'Sin evidencia' }}</span></div>
              </div>
              <div class="flex gap-3">
                <a routerLink="/mejora-continua" class="text-sky-300 underline">Mejora Continua</a>
                <button type="button" (click)="requestWatchdogDiagnosis()" [disabled]="watchdogRequestState() === 'running'"
                        data-testid="watchdog-diagnose"
                        class="rounded border border-slate-600 px-3 py-1.5 disabled:opacity-50">{{ watchdogRequestState() === 'running' ? 'Diagnosticando…' : 'Diagnosticar y destrabar ahora' }}</button>
              </div>
            </div>
            <p *ngIf="watchdogRequestMessage()" role="status" aria-live="polite" data-testid="watchdog-diagnosis-result"
               [ngClass]="watchdogRequestState() === 'error' ? 'text-rose-200' : watchdogRequestState() === 'completed' && watchdogRequestMessage()?.includes('Intervención humana') ? 'text-amber-200' : 'text-sky-200'"
               class="text-xs">{{ watchdogRequestMessage() }}</p>
            <div *ngIf="watchdogData()?.items?.length" class="space-y-2" data-testid="watchdog-timeline">
              <h4 class="text-xs font-semibold uppercase tracking-wide text-slate-400">Intervenciones Watchdog de este Run</h4>
              <article *ngFor="let item of watchdogData()?.items" class="rounded-lg border border-slate-700 bg-slate-900/60 p-3 text-xs">
                <div class="flex justify-between gap-2"><strong>{{ item.root_cause }}</strong><span>{{ item.created_at | date:'short' }}</span></div>
                <p class="mt-1 text-slate-300">{{ item.summary }}</p>
                <p class="mt-1 text-slate-500">{{ item.action || 'Solo diagnóstico' }} · {{ item.status }}</p>
              </article>
            </div>
            <div *ngIf="targetRun()?.error_detail" class="p-4 rounded-xl bg-rose-500/10 border border-rose-500/20 text-rose-300 text-xs font-mono whitespace-pre-wrap">
              {{ targetRun()?.error_detail }}
            </div>
            <div *ngIf="isHumanRequired()" class="p-4 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-300 text-xs space-y-1.5">
              <div class="text-amber-400 font-semibold">⚠️ Intervención humana requerida</div>
              <p>El orquestador está en espera de la respuesta del operador para continuar la ejecución.</p>
            </div>
            <div *ngIf="!targetRun()?.error_detail && !isHumanRequired()" class="p-4 rounded-xl bg-slate-900/60 border border-slate-700/40 text-slate-400 text-xs space-y-1.5">
              <div class="text-emerald-400 font-semibold">✓ Sin anomalías reportadas</div>
              <p>El orquestador no ha emitido errores fatales de ejecución para este run.</p>
            </div>
            <div class="text-xs text-slate-500 font-mono">
              Última actualización: {{ targetRun()?.updated_at || 'Reciente' }}
            </div>
        </div>
      </div>
    </div>
  `
})
export class TrabajoActualComponent implements OnDestroy {
  private route = inject(ActivatedRoute);
  private api = inject(ApiService);
  public refresh = inject(RefreshService);

  readonly operatorResponse = signal<string>('');
  readonly clipboardMessage = signal<string | null>(null);
  readonly clipboardSuccess = signal<boolean>(false);
  readonly isSubmitting = signal<boolean>(false);
  readonly submissionMessage = signal<string | null>(null);
  readonly submissionSuccess = signal<boolean>(false);
  readonly pendingGateAcknowledgement = signal<{ runId: string; identity: string } | null>(null);
  readonly pendingNativeRecovery = signal<{ runId: string; stage: string; attemptId: string | null } | null>(null);
  readonly isRecoveringCodeReview = signal<boolean>(false);
  readonly codeReviewRecoveryMessage = signal<string | null>(null);
  readonly codeReviewRecoverySuccess = signal<boolean>(false);
  readonly isRecoveringProposalReview = signal<boolean>(false);
  readonly proposalReviewRecoveryMessage = signal<string | null>(null);
  readonly proposalReviewRecoverySuccess = signal<boolean>(false);
  readonly isRecoveringNativeStage = signal<boolean>(false);
  readonly nativeRecoveryMessage = signal<string | null>(null);
  readonly nativeRecoverySuccess = signal<boolean>(false);
  readonly cancellationReason = signal<string>('');
  readonly isCancelling = signal<boolean>(false);
  readonly cancellationMessage = signal<string | null>(null);
  readonly cancellationSuccess = signal<boolean>(false);
  readonly watchdogData = signal<RunWatchdogData | null>(null);
  private readonly invocationClock = signal(Date.now());
  readonly elapsedInvocationSeconds = computed(() => {
    const invocation = this.watchdogData()?.active_invocation;
    if (!invocation?.started_at) return 0;
    const started = Date.parse(invocation.started_at);
    return Number.isFinite(started) ? Math.max(0, Math.floor((this.invocationClock() - started) / 1000)) : 0;
  });
  readonly watchdogRequestState = signal<'idle' | 'running' | 'accepted' | 'completed' | 'error'>('idle');
  readonly watchdogRequestMessage = signal<string | null>(null);
  private clipboardFeedbackTimer: ReturnType<typeof setTimeout> | null = null;
  private watchdogFetchKey = '';
  private invocationTimer: ReturnType<typeof setInterval> | null = null;

  readonly pipelineStages = PIPELINE_STAGES;

  readonly globalProgress = computed(() => getGlobalPipelineProgress(this.targetRun()?.stage));
  readonly nonOpenSpecProgress = computed(() => getNonOpenSpecStageProgress(this.targetRun()));

  readonly targetRun = computed(() => {
    const all = this.refresh.allRuns();
    const runs = all.length > 0 ? all : this.refresh.runs();
    const queryRunId = this.route.snapshot.queryParamMap.get('run');
    if (queryRunId) {
      const found = runs.find(r => r.run_id === queryRunId);
      if (found) return found;
    }
    const queryProjectId = this.route.snapshot.queryParamMap.get('project');
    if (queryProjectId) {
      return runs.find(r => r.project_id === queryProjectId && r.is_active) || null;
    }
    // Default only to current work; historical runs require explicit selection.
    return runs.find(r => r.is_active) || null;
  });

  readonly runReservations = computed(() => {
    const runId = this.targetRun()?.run_id;
    const raw = this.refresh.budgetUsage()?.['reservations'];
    if (!runId || !Array.isArray(raw)) return [];
    return raw.filter((item): item is Record<string, unknown> =>
      !!item && typeof item === 'object' && (item as Record<string, unknown>)['run_id'] === runId
    );
  });

  stageIllustrationPath(): string | null {
    const stage = this.targetRun()?.stage;
    return getStageIllustrationPath(stage);
  }

  assignedComplexity(): 'high' | 'moderate' | 'low' | 'Pendiente' {
    const complexity = this.targetRun()?.stop_details?.['complexity'];
    return complexity === 'high' || complexity === 'moderate' || complexity === 'low'
      ? complexity
      : 'Pendiente';
  }

  complexityEvidence(): string | null {
    const evidence = this.targetRun()?.stop_details?.['complexity_evidence'];
    if (evidence === null || evidence === undefined || evidence === '') return null;
    if (typeof evidence === 'string') return evidence;
    try {
      return JSON.stringify(evidence);
    } catch {
      return null;
    }
  }

  isHighComplexity(): boolean {
    return this.targetRun()?.stop_details?.['complexity'] === 'high';
  }

  constructor() {
    effect(() => {
      const run = this.targetRun();
      const refreshedAt = this.refresh.lastUpdated()?.getTime() || 0;
      const key = run ? `${run.project_id}:${run.run_id}:${run.updated_at || ''}:${refreshedAt}` : '';
      if (key === this.watchdogFetchKey) return;
      this.watchdogFetchKey = key;
      if (!run) {
        this.watchdogData.set(null);
        return;
      }
      const previousData = this.watchdogData();
      if (previousData && previousData.run_id !== run.run_id) this.watchdogData.set(null);
      void this.loadWatchdogData(run.project_id, run.run_id);
    });
    effect((onCleanup) => {
      const invocation = this.watchdogData()?.active_invocation;
      if (!invocation?.started_at) return;
      this.invocationClock.set(Date.now());
      const timer = setInterval(() => this.invocationClock.set(Date.now()), 1000);
      this.invocationTimer = timer;
      onCleanup(() => {
        clearInterval(timer);
        if (this.invocationTimer === timer) this.invocationTimer = null;
      });
    });
    effect(() => {
      const pending = this.pendingGateAcknowledgement();
      if (!pending) return;

      const run = this.refresh.runs().find(candidate => candidate.run_id === pending.runId);
      if (!run || !this.hasHumanGate(run) || this.humanGateIdentity(run) !== pending.identity) {
        this.pendingGateAcknowledgement.set(null);
        this.submissionMessage.set(null);
        this.submissionSuccess.set(false);
      }
    });
    effect(() => {
      const pending = this.pendingNativeRecovery();
      if (!pending) return;

      const runs = this.refresh.allRuns().length > 0 ? this.refresh.allRuns() : this.refresh.runs();
      const run = runs.find(candidate => candidate.run_id === pending.runId);
      const hold = run?.stop_details?.['recovery_hold'];
      const currentAttemptId = hold && typeof hold === 'object' ? (hold['attempt_id'] || null) : null;
      if (!run || !run.is_active || !hold || hold['stage'] !== pending.stage || currentAttemptId !== pending.attemptId) {
        this.pendingNativeRecovery.set(null);
        this.nativeRecoveryMessage.set(null);
        this.nativeRecoverySuccess.set(false);
      }
    });
  }

  ngOnDestroy(): void {
    if (this.invocationTimer !== null) {
      clearInterval(this.invocationTimer);
      this.invocationTimer = null;
    }
  }

  private async loadWatchdogData(projectId: string, runId: string): Promise<void> {
    const response = await this.api.get<RunWatchdogData>(`/api/v1/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/watchdog`);
    if (
      response.ok && response.data && response.data.run_id === runId && response.data.project_id === projectId &&
      this.targetRun()?.run_id === runId && this.targetRun()?.project_id === projectId
    ) {
      this.watchdogData.set(response.data);
    } else {
      this.watchdogData.set(null);
    }
  }

  async requestWatchdogDiagnosis(): Promise<void> {
    const run = this.targetRun();
    if (!run || this.watchdogRequestState() === 'running') return;
    this.watchdogRequestState.set('running');
    this.watchdogRequestMessage.set('Enviando solicitud de diagnóstico…');
    const response = await this.api.post<{ status: string; result: string; mode?: string; human_reason?: string; diagnosis?: RunWatchdogData['items'][number] }>(
      `/api/v1/projects/${encodeURIComponent(run.project_id)}/runs/${encodeURIComponent(run.run_id)}/watchdog/diagnose`, { force: true }
    );
    if (!response.ok || !response.data || !['accepted', 'completed'].includes(response.data.status)) {
      this.watchdogRequestState.set('error');
      this.watchdogRequestMessage.set(`El diagnóstico falló: ${response.error || 'sin resultado confirmado'}`);
      return;
    }
    const requestState = response.data.status === 'accepted' ? 'accepted' : 'completed';
    this.watchdogRequestState.set(requestState);
    this.watchdogRequestMessage.set(response.data.result === 'no_stall_observed'
      ? 'Diagnóstico completado: no se observó un bloqueo.'
      : response.data.result === 'recovery_accepted'
        ? 'Reanudación automática aceptada y persistida; el scheduler evaluará el mismo Run con sus controles de seguridad.'
        : response.data.result === 'human_intervention_required'
          ? `Intervención humana requerida: ${response.data.human_reason || 'el estado actual no autoriza una reanudación automática.'}`
        : response.data.mode === 'diagnostic_only'
          ? 'Diagnóstico persistido. El modo Solo diagnóstico no solicita recuperación automática.'
          : 'Diagnóstico completado y persistido.');
    await this.loadWatchdogData(run.project_id, run.run_id);
  }

  private hasHumanGate(run: any): boolean {
    const status = String(run.status || '').toUpperCase();
    if (['COMPLETED', 'SUCCEEDED', 'FAILED', 'CANCELLED'].includes(status) || run.stage === 'COMPLETED') {
      return false;
    }
    const gate = run.human_gate || run.status;
    return gate === 'HUMAN_REQUIRED' || gate === 'NEEDS_HUMAN';
  }

  private humanGateIdentity(run: any): string {
    const payload = run.stop_details?.['human_payload'] || {};
    return JSON.stringify(Object.keys(payload).length > 0 ? payload : {
      gate: run.human_gate || run.status,
      stage: run.stage,
      question: '',
      options: [],
    });
  }

  private async humanResponseIdempotencyKey(run: any, answer: string): Promise<string> {
    const source = `${run.run_id}:${this.humanGateIdentity(run)}:${answer.trim()}`;
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(source));
    const hex = Array.from(new Uint8Array(digest), value => value.toString(16).padStart(2, '0')).join('');
    return `gate-response-${hex}`;
  }

  isGateResponsePending(): boolean {
    const pending = this.pendingGateAcknowledgement();
    const run = this.targetRun();
    return !!pending && !!run && pending.runId === run.run_id && this.hasHumanGate(run)
      && this.humanGateIdentity(run) === pending.identity;
  }

  isHumanRequired(): boolean {
    const run = this.targetRun();
    if (!run) return false;
    if (this.isGateResponsePending()) return false;
    return this.hasHumanGate(run);
  }

  canCancelHumanRun(): boolean {
    const run = this.targetRun();
    return !!run && !!run.is_active && this.isHumanRequired() && !run.active_job_id;
  }

  @ViewChild('cancelConfirmDialog') cancelConfirmDialog?: ElementRef<HTMLDialogElement>;
  cancelDialogRunId = signal<string | null>(null);

  cancelHumanRun(): void {
    const run = this.targetRun();
    const reason = this.cancellationReason().trim();
    if (!run || !this.canCancelHumanRun() || !reason || this.isCancelling()) return;
    const dialog = this.cancelConfirmDialog?.nativeElement;
    if (!dialog) return;
    this.cancelDialogRunId.set(run.run_id);
    dialog.returnValue = '';
    dialog.showModal();
  }

  onCancelDialogClose(): void {
    const dialog = this.cancelConfirmDialog?.nativeElement;
    if (!dialog) return;
    const confirmed = dialog.returnValue === 'confirm';
    dialog.returnValue = '';
    this.cancelDialogRunId.set(null);
    if (confirmed) {
      void this.executeCancelHumanRun();
    }
  }

  private async executeCancelHumanRun(): Promise<void> {
    const run = this.targetRun();
    const reason = this.cancellationReason().trim();
    if (!run || !this.canCancelHumanRun() || !reason || this.isCancelling()) return;

    this.isCancelling.set(true);
    this.cancellationSuccess.set(false);
    this.cancellationMessage.set('Cancelando Run…');
    try {
      const response = await this.api.post<any>(
        `/api/v1/projects/${encodeURIComponent(run.project_id)}/runs/${encodeURIComponent(run.run_id)}/cancel`,
        {
          reason,
          idempotency_key: `cancel-run-${crypto.randomUUID()}`,
        }
      );
      if (!response.ok || !response.data) {
        this.cancellationMessage.set(`No se canceló el Run: ${response.error || 'respuesta inválida del servidor'}`);
        return;
      }
      this.cancellationSuccess.set(true);
      this.cancellationMessage.set(
        response.data.workspace_cleanup === 'PENDING'
          ? 'Run cancelado y proyecto liberado. La limpieza del worktree quedó pendiente de verificación.'
          : 'Run cancelado y proyecto liberado.'
      );
      await this.refresh.read();
    } catch (error: any) {
      this.cancellationMessage.set(`No se canceló el Run: ${error?.message || 'error de comunicación'}`);
    } finally {
      this.isCancelling.set(false);
    }
  }

  private codeReviewDetails(): Record<string, any> | null {
    const value = this.targetRun()?.stop_details?.['code_review'];
    return value && typeof value === 'object' ? value : null;
  }

  canRecoverCodeReview(): boolean {
    const run = this.targetRun();
    const details = this.codeReviewDetails();
    const reviewStatus = String(details?.['status'] || '').toLowerCase();
    return !!run?.is_active
      && run.stage === 'CODE_REVIEW'
      && !!details?.['attempt_id']
      && !!(details?.['candidate_sha'] || run.candidate_sha || run.current_candidate_sha)
      && ['invalid_response', 'technical_failure', 'provider_error', 'failed', 'error'].includes(reviewStatus);
  }

  codeReviewAttemptId(): string {
    return String(this.codeReviewDetails()?.['attempt_id'] || 'N/A');
  }

  codeReviewFailureMessage(): string {
    const details = this.codeReviewDetails();
    const status = String(details?.['status'] || '').toLowerCase();
    const error = String(details?.['error'] || details?.['raw_diagnostic'] || '')
      .replace(/[\u0000-\u001f\u007f]/g, ' ')
      .replace(/\s+/g, ' ')
      .trim()
      .slice(0, 300);
    if (status === 'provider_error') {
      return `El proveedor de revisión falló: ${error || 'causa no disponible'}. No hubo reintento automático.`;
    }
    return 'El intento anterior no produjo un veredicto estructurado.';
  }

  codeReviewCandidateSha(): string {
    const run = this.targetRun();
    return String(this.codeReviewDetails()?.['candidate_sha'] || run?.candidate_sha || run?.current_candidate_sha || 'N/A');
  }

  async recoverCodeReview(): Promise<void> {
    const run = this.targetRun();
    const details = this.codeReviewDetails();
    if (!run || !details?.['attempt_id'] || !this.canRecoverCodeReview() || this.isRecoveringCodeReview()) return;

    this.isRecoveringCodeReview.set(true);
    this.codeReviewRecoveryMessage.set(null);
    try {
      const authorization = await this.api.post<{ action_request_id: string }>(
        `/api/v1/projects/${encodeURIComponent(run.project_id)}/runs/${encodeURIComponent(run.run_id)}/code-review-recovery-authorizations`,
        { prior_attempt_id: details['attempt_id'] }
      );
      if (!authorization.ok || !authorization.data?.action_request_id) {
        throw new Error(authorization.error || 'La autorización de recuperación fue rechazada');
      }

      const resumed = await this.api.post(
        `/api/v1/projects/${encodeURIComponent(run.project_id)}/requests/run`,
        {
          target_run_id: run.run_id,
          code_review_recovery_authorization_id: authorization.data.action_request_id
        }
      );
      if (!resumed.ok) throw new Error(resumed.error || 'No se pudo reanudar el Run');

      this.codeReviewRecoverySuccess.set(true);
      this.codeReviewRecoveryMessage.set('Revisión autorizada. El mismo Run fue reanudado con el revisor independiente; actualizando…');
      await this.refresh.refreshRuns();
    } catch (error: any) {
      this.codeReviewRecoverySuccess.set(false);
      this.codeReviewRecoveryMessage.set(error?.message || 'No se pudo recuperar la revisión');
      await this.refresh.refreshRuns();
    } finally {
      this.isRecoveringCodeReview.set(false);
    }
  }

  private proposalReviewDetails(): Record<string, any> | null {
    const value = this.targetRun()?.stop_details?.['proposal_review'];
    return value && typeof value === 'object' ? value : null;
  }

  canRecoverProposalReview(): boolean {
    const run = this.targetRun();
    const details = this.proposalReviewDetails();
    const reviewStatus = String(details?.['status'] || '').toLowerCase();
    return !!run?.is_active
      && run.stage === 'PROPOSAL_REVIEW'
      && !!details?.['attempt_id']
      && ['invalid_response', 'provider_error', 'failed', 'error'].includes(reviewStatus);
  }

  proposalReviewAttemptId(): string {
    return String(this.proposalReviewDetails()?.['attempt_id'] || 'N/A');
  }

  async recoverProposalReview(): Promise<void> {
    const run = this.targetRun();
    const details = this.proposalReviewDetails();
    if (!run || !details?.['attempt_id'] || !this.canRecoverProposalReview() || this.isRecoveringProposalReview()) return;

    this.isRecoveringProposalReview.set(true);
    this.proposalReviewRecoveryMessage.set(null);
    try {
      const authorization = await this.api.post<{ action_request_id: string }>(
        `/api/v1/projects/${encodeURIComponent(run.project_id)}/runs/${encodeURIComponent(run.run_id)}/proposal-review-recovery-authorizations`,
        { prior_attempt_id: details['attempt_id'] }
      );
      if (!authorization.ok || !authorization.data?.action_request_id) {
        throw new Error(authorization.error || 'La autorización de recuperación fue rechazada');
      }

      const resumed = await this.api.post(
        `/api/v1/projects/${encodeURIComponent(run.project_id)}/requests/run`,
        {
          target_run_id: run.run_id,
          proposal_review_recovery_authorization_id: authorization.data.action_request_id
        }
      );
      if (!resumed.ok) throw new Error(resumed.error || 'No se pudo reanudar el Run');

      this.proposalReviewRecoverySuccess.set(true);
      this.proposalReviewRecoveryMessage.set('Revisión de propuesta autorizada. El mismo Run fue reanudado con el revisor independiente; actualizando…');
      await this.refresh.refreshRuns();
    } catch (error: any) {
      this.proposalReviewRecoverySuccess.set(false);
      this.proposalReviewRecoveryMessage.set(error?.message || 'No se pudo recuperar la revisión de propuesta');
      await this.refresh.refreshRuns();
    } finally {
      this.isRecoveringProposalReview.set(false);
    }
  }

  nativeRecoveryHold(): Record<string, any> | null {
    const hold = this.targetRun()?.stop_details?.['recovery_hold'];
    return hold && typeof hold === 'object' ? hold : null;
  }

  isNativeRecoveryPending(): boolean {
    const pending = this.pendingNativeRecovery();
    const run = this.targetRun();
    const hold = this.nativeRecoveryHold();
    if (!pending || !run || !run.is_active || !hold) return false;
    return pending.runId === run.run_id
      && hold['stage'] === pending.stage
      && (hold['attempt_id'] || null) === pending.attemptId;
  }

  canRecoverNativeStage(): boolean {
    const run = this.targetRun();
    const stage = this.nativeRecoveryHold()?.['stage'];
    return !!run?.is_active && (stage === 'explore' || stage === 'propose')
      && run.stage === (stage === 'explore' ? 'EXPLORING' : 'PROPOSING')
      && !this.isNativeRecoveryPending();
  }

  nativeRecoveryStageLabel(): string {
    return this.nativeRecoveryHold()?.['stage'] === 'explore' ? 'Explore' : 'Propose';
  }

  async recoverNativeStage(): Promise<void> {
    const run = this.targetRun();
    const hold = this.nativeRecoveryHold();
    const stage = hold?.['stage'];
    if (!run || !this.canRecoverNativeStage() || this.isRecoveringNativeStage()) return;
    this.isRecoveringNativeStage.set(true);
    this.nativeRecoveryMessage.set(null);
    try {
      const endpoint = stage === 'explore' ? 'explore' : 'propose';
      const authorization = await this.api.post<{ action_request_id: string }>(
        `/api/v1/projects/${encodeURIComponent(run.project_id)}/runs/${encodeURIComponent(run.run_id)}/${endpoint}-recovery-authorizations`,
        { prior_attempt_id: hold?.['attempt_id'] || null }
      );
      if (!authorization.ok || !authorization.data?.action_request_id) {
        throw new Error(authorization.error || `No se autorizó la recuperación de ${endpoint}`);
      }
      const resumed = await this.api.post(
        `/api/v1/projects/${encodeURIComponent(run.project_id)}/requests/run`,
        { target_run_id: run.run_id, [`${endpoint}_recovery_authorization_id`]: authorization.data.action_request_id }
      );
      if (!resumed.ok) throw new Error(resumed.error || 'No se pudo reanudar el Run');
      this.pendingNativeRecovery.set({
        runId: run.run_id,
        stage,
        attemptId: hold?.['attempt_id'] || null,
      });
      this.nativeRecoverySuccess.set(true);
      this.nativeRecoveryMessage.set(`Autorización de ${endpoint} registrada; se reanuda el mismo Run.`);
      await this.refresh.refreshRuns();
    } catch (error: any) {
      this.nativeRecoverySuccess.set(false);
      this.nativeRecoveryMessage.set(error?.message || 'No se pudo recuperar la etapa');
      await this.refresh.refreshRuns();
    } finally {
      this.isRecoveringNativeStage.set(false);
    }
  }

  humanGatePresentation(): ReturnType<typeof normalizeHumanGatePayload> {
    return normalizeHumanGatePayload(this.targetRun()?.stop_details?.['human_payload']);
  }

  async copyHumanGate(): Promise<void> {
    const run = this.targetRun();
    if (!run) return;
    const payload = run.stop_details?.['human_payload'];
    try {
      const clipboard = typeof navigator === 'undefined' ? undefined : navigator.clipboard;
      if (!clipboard?.writeText) throw new Error('Clipboard unavailable');
      await clipboard.writeText(formatHumanGateForClipboard(run, payload));
      this.showClipboardFeedback('Gate copiado al portapapeles.', true);
    } catch {
      this.showClipboardFeedback('No se pudo copiar el gate. Revisa el permiso del navegador e inténtalo de nuevo.', false);
    }
  }

  private showClipboardFeedback(message: string, success: boolean): void {
    if (this.clipboardFeedbackTimer) clearTimeout(this.clipboardFeedbackTimer);
    this.clipboardSuccess.set(success);
    this.clipboardMessage.set(message);
    this.clipboardFeedbackTimer = setTimeout(() => this.clipboardMessage.set(null), 4000);
  }

  humanGatePendingItems(): HumanGateDisplayItem[] {
    return this.humanGatePresentation().pendingItems;
  }

  humanGateDisplayOptions(): HumanGateDisplayOption[] {
    return this.humanGatePresentation().options;
  }

  humanGateDescription(): string {
    const payload = this.targetRun()?.stop_details?.['human_payload'];
    return typeof payload?.description === 'string' ? payload.description : '';
  }

  humanGateOriginalQuestion(): string {
    const run = this.targetRun();
    if (!run) return '';
    const payload = run.stop_details?.['human_payload'];
    const original = payload?.question || payload?.prompt || '';
    return original && original !== payload?.question_es ? original : '';
  }

  humanGateStageContext(): string {
    const value = this.targetRun()?.stop_details?.['human_payload']?.stage_context_es;
    return typeof value === 'string' ? value : '';
  }

  humanGateCandidateContext(): string {
    const value = this.targetRun()?.stop_details?.['human_payload']?.candidate_context_es;
    return typeof value === 'string' ? value : '';
  }

  selectHumanGateOption(option: any): void {
    const responseText = typeof option?.value === 'string' ? option.value : option?.response_text;
    this.operatorResponse.set(responseText || option?.label || option?.id || option || '');
  }

  humanGateFindings(): any[] {
    const run = this.targetRun();
    if (!run) return [];
    const payload = run.stop_details?.['human_payload'];
    return Array.isArray(payload?.review_findings) ? payload.review_findings : [];
  }

  humanGateAffectedItems(): any[] {
    const payload = this.targetRun()?.stop_details?.['human_payload'];
    return Array.isArray(payload?.affected_items) ? payload.affected_items : [];
  }

  humanGateAffectedItemLabel(item: any): string {
    if (typeof item === 'string') return item;
    if (!item || typeof item !== 'object') return String(item ?? '');
    return [item.id, item.title, item.name, item.description]
      .find(value => typeof value === 'string' && value.trim()) || JSON.stringify(item);
  }

  humanGateDiff(): string {
    const diff = this.targetRun()?.stop_details?.['human_payload']?.diff;
    if (typeof diff === 'string') return diff;
    if (!diff || typeof diff !== 'object') return '';
    if (diff.status === 'NOT_APPLICABLE') {
      return typeof diff.description === 'string' ? `No aplica: ${diff.description}` : 'No aplica un diff de tareas o requisitos.';
    }
    if (diff.status === 'UNAVAILABLE') {
      return typeof diff.description === 'string' ? diff.description : 'No se pudo observar el diff de los artefactos implicados.';
    }
    const summary = JSON.stringify({
      status: diff.status,
      tasks: diff.tasks,
      scenarios: diff.scenarios,
    }, null, 2);
    return typeof diff.text === 'string' && diff.text
      ? `${diff.text}\n\nEvidencia de identidad:\n${summary}`
      : `No se pudo observar el diff textual. Evidencia disponible:\n${summary}`;
  }

  humanGateReviewerSummary(): string {
    const run = this.targetRun();
    if (!run) return '';
    const payload = run.stop_details?.['human_payload'];
    return typeof payload?.reviewer_summary === 'string' ? payload.reviewer_summary : '';
  }

  humanGateAttempts(): number | null {
    const run = this.targetRun();
    if (!run) return null;
    const payload = run.stop_details?.['human_payload'];
    return typeof payload?.attempts === 'number' ? payload.attempts : null;
  }

  activeApplyCycle(): { attempts: number; hard_limit: number; no_progress: number; no_progress_limit: number } | null {
    const cycle = this.targetRun()?.['apply_cycle'];
    return cycle && typeof cycle.attempts === 'number' && typeof cycle.hard_limit === 'number'
      ? cycle
      : null;
  }

  humanGateHardLimit(): number | null {
    const run = this.targetRun();
    if (!run) return null;
    const payload = run.stop_details?.['human_payload'];
    return typeof payload?.hard_limit === 'number' ? payload.hard_limit : null;
  }

  humanGateNoProgress(): number | null {
    const run = this.targetRun();
    if (!run) return null;
    const payload = run.stop_details?.['human_payload'];
    return typeof payload?.no_progress === 'number' ? payload.no_progress : null;
  }

  humanGatePendingTasks(): string[] {
    const run = this.targetRun();
    if (!run) return [];
    const payload = run.stop_details?.['human_payload'];
    return Array.isArray(payload?.pending_tasks) ? payload.pending_tasks : [];
  }

  humanGateCandidateSha(): string {
    const run = this.targetRun();
    if (!run) return '';
    const payload = run.stop_details?.['human_payload'];
    return typeof payload?.candidate_sha === 'string' ? payload.candidate_sha : '';
  }

  humanGateTestsPassed(): boolean | null {
    const run = this.targetRun();
    if (!run) return null;
    const payload = run.stop_details?.['human_payload'];
    return typeof payload?.tests_passed === 'boolean' ? payload.tests_passed : null;
  }

  humanGateLogsAvailable(): boolean {
    const run = this.targetRun();
    if (!run) return true;
    const payload = run.stop_details?.['human_payload'];
    return payload?.logs_available !== false;
  }

  humanGateSeverityLabel(severity: unknown): string {
    switch (String(severity || '').toUpperCase()) {
      case 'BLOCKER': return 'bloqueante';
      case 'MAJOR': return 'importante';
      case 'MINOR': return 'menor';
      default: return 'sin severidad indicada';
    }
  }

  getStageClass(stageKey: string): string {
    return getStagePanelClass(stageKey, this.targetRun()?.stage);
  }

  getBadgeClass(stageKey: string): string {
    return getStageBadgeClass(stageKey, this.targetRun()?.stage);
  }

  async submitHumanResponse(event: Event): Promise<void> {
    event.preventDefault();
    const run = this.targetRun();
    const answer = this.operatorResponse().trim();
    if (!run || !answer) return;

    const gateIdentity = this.humanGateIdentity(run);
    this.pendingGateAcknowledgement.set({ runId: run.run_id, identity: gateIdentity });
    this.isSubmitting.set(true);
    this.submissionSuccess.set(false);
    this.submissionMessage.set('Enviando respuesta…');

    try {
      const idempotencyKey = await this.humanResponseIdempotencyKey(run, answer);
      const response = await this.api.post(
        `/api/v1/projects/${encodeURIComponent(run.project_id)}/requests/run`,
        { operator_clarification: answer, idempotency_key: idempotencyKey }
      );

      if (response.ok) {
        this.submissionSuccess.set(true);
        this.submissionMessage.set(run.stage === 'DOC_CLOSING'
          ? 'Respuesta aceptada. DOC_CLOSING queda pendiente del Scheduler; el Run aún no confirma que haya comenzado.'
          : 'Respuesta aceptada. Esperando la actualización del Run para confirmar la siguiente etapa.');
        this.operatorResponse.set('');
        await this.refresh.refreshRuns();
      } else {
        this.pendingGateAcknowledgement.set(null);
        this.submissionSuccess.set(false);
        this.submissionMessage.set(`Error al confirmar respuesta: ${response.error || 'Error no especificado'}`);
      }
    } catch (e: any) {
      this.pendingGateAcknowledgement.set(null);
      this.submissionSuccess.set(false);
      this.submissionMessage.set(`Error de comunicación: ${e.message || e}`);
    } finally {
      this.isSubmitting.set(false);
    }
  }
}
