import { Component, computed, signal, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterModule, Router } from '@angular/router';
import { AgGridAngular } from 'ag-grid-angular';
import type { ColDef, RowClickedEvent } from 'ag-grid-community';
import { RefreshService } from '../../core/refresh.service';
import { ApiService } from '../../core/api.service';
import { OrchestrationRun, TerminalRunHistoryDetail } from '../../core/models';
import {
  MINIME_AG_GRID_DEFAULT_COL_DEF,
  MINIME_AG_GRID_LOCALE_ES,
  minimeAgGridTheme,
} from '../../shared/ag-grid-theme';

@Component({
  selector: 'app-trabajo',
  standalone: true,
  imports: [CommonModule, RouterModule, AgGridAngular],
  template: `
    <div class="space-y-6">
      <!-- Header (compact, without outer card, project selector, or explanatory subtitle) -->
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3" data-testid="trabajo-header">
        <h1 class="text-xl font-bold tracking-tight text-white flex items-center gap-3">
          <span>Cola de Trabajo</span>
        </h1>

        <div class="flex flex-wrap items-center gap-3">
          <button
            (click)="toggleSystemPause()"
            [disabled]="isActionRunning()"
            class="px-4 py-2 rounded-xl border text-xs font-semibold tracking-wide transition-all shadow-md flex items-center gap-2 cursor-pointer"
            [ngClass]="isSystemPaused() ? 'bg-emerald-600 hover:bg-emerald-500 text-white border-emerald-500/30' : 'bg-amber-600/20 hover:bg-amber-600/30 text-amber-300 border-amber-500/30'">
            <span>{{ isSystemPaused() ? '▶ Reanudar mini me' : '⏸ Pausa Diferida' }}</span>
          </button>
        </div>
      </div>

      <!-- Action Feedback Banner -->
      <div *ngIf="actionMsg()"
           class="p-4 rounded-xl text-xs font-mono flex items-center justify-between"
           [ngClass]="actionOk() ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20' : 'bg-rose-500/10 text-rose-400 border border-rose-500/20'">
        <span>{{ actionMsg() }}</span>
        <button (click)="actionMsg.set(null)" class="text-slate-400 hover:text-white ml-2">✕</button>
      </div>

      <!-- Operational Cards Grid (3 Paneles compactos) -->
      <div class="grid grid-cols-1 md:grid-cols-3 gap-4" data-testid="trabajo-summary-cards">
        <!-- 1. En Ejecución -->
        <div class="bg-slate-800/40 rounded-2xl border border-slate-700/50 p-4 backdrop-blur-sm flex flex-col justify-between gap-2.5">
          <div>
            <div class="flex items-center justify-between mb-1.5">
              <span class="text-xs uppercase font-semibold tracking-wider text-sky-400">En Ejecución</span>
              <span class="w-2.5 h-2.5 rounded-full" [ngClass]="activeRun() ? 'bg-sky-400 animate-pulse' : 'bg-slate-600'"></span>
            </div>
            <div *ngIf="activeRun()" class="space-y-1">
              <div class="text-sm font-semibold text-white truncate">{{ activeRun()?.change_name || 'Sin cambio asignado' }}</div>
              <div class="flex items-center gap-2 text-xs text-slate-400">
                <span class="font-medium text-slate-300">{{ activeRun()?.project_id }}</span>
                <span>·</span>
                <span class="px-2 py-0.5 text-[11px] rounded bg-slate-800 text-sky-300 border border-slate-700">
                  {{ activeRun()?.stage }}
                </span>
              </div>
            </div>
            <div *ngIf="!activeRun()" class="text-xs text-slate-500 py-1">
              No hay Run activo en este momento.
            </div>
          </div>

          <div *ngIf="activeRun()" class="pt-2 border-t border-slate-800">
            <button
              (click)="openRun(activeRun()!.run_id, activeRun()!.project_id)"
              class="w-full py-1.5 rounded-xl bg-sky-600 hover:bg-sky-500 text-white font-semibold text-xs transition-colors flex items-center justify-center gap-1.5 cursor-pointer">
              <span>Supervisar en Trabajo Actual</span>
              <span>&rarr;</span>
            </button>
          </div>
        </div>

        <!-- 2. Último Terminado -->
        <div class="bg-slate-800/40 rounded-2xl border border-slate-700/50 p-4 backdrop-blur-sm flex flex-col justify-between gap-2">
          <div>
            <div class="flex items-center justify-between mb-1.5">
              <span class="text-xs uppercase font-semibold tracking-wider text-emerald-400">Último Terminado</span>
              <span class="text-xs text-slate-500">{{ lastCompletedRun()?.project_id || 'Histórico' }}</span>
            </div>
            <div *ngIf="lastCompletedRun()" class="space-y-1.5">
              <a [routerLink]="['/trabajo-actual']"
                 [queryParams]="{ run: lastCompletedRun()!.run_id, project: lastCompletedRun()!.project_id }"
                 data-testid="last-completed-run-link"
                 class="block text-sm font-semibold text-sky-400 hover:text-sky-300 hover:underline truncate">
                {{ lastCompletedRun()?.change_name || 'Sin cambio' }}
              </a>
              <div class="flex items-center gap-2">
                <span class="px-2 py-0.5 text-[11px] font-semibold rounded bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                  {{ lastCompletedRun()?.status }}
                </span>
                <span class="text-xs text-slate-400 truncate">{{ lastCompletedRun()?.updated_at || 'Reciente' }}</span>
              </div>
            </div>
            <div *ngIf="!lastCompletedRun()" class="text-xs text-slate-500 py-1">
              Sin entregas terminadas aún.
            </div>
          </div>
        </div>

        <!-- 3. Siguiente en Cola -->
        <div class="bg-slate-800/40 rounded-2xl border border-slate-700/50 p-4 backdrop-blur-sm flex flex-col justify-between gap-2">
          <div>
            <div class="flex items-center justify-between mb-1.5">
              <span class="text-xs uppercase font-semibold tracking-wider text-amber-400">Siguiente en Cola</span>
              <span *ngIf="nextEligibleRequest()?.issue_number" class="text-xs font-semibold text-sky-400">#{{ nextEligibleRequest()?.issue_number }}</span>
            </div>
            <div *ngIf="nextEligibleRequest()">
              <div class="text-sm font-semibold text-white line-clamp-2">{{ nextEligibleRequest()?.title }}</div>
            </div>
            <div *ngIf="!nextEligibleRequest()" class="text-xs text-slate-500 py-1">
              Sin solicitudes pendientes en cola.
            </div>
          </div>
        </div>
      </div>

      <!-- Execution History Grid (AG Grid, all projects, 10/page) -->
      <div class="bg-slate-800/40 rounded-2xl border border-slate-700/50 overflow-hidden backdrop-blur-sm shadow-xl">
        <div class="p-4 border-b border-slate-700/60 flex items-center justify-between">
          <h2 class="text-base font-semibold text-white">Historial de Ejecuciones</h2>
          <span class="text-xs font-mono text-slate-400" data-testid="trabajo-total-runs">{{ sortedAllRuns().length }} ejecuciones registradas</span>
        </div>

        <ag-grid-angular
          data-testid="trabajo-runs-grid"
          class="w-full"
          [theme]="gridTheme"
          [rowData]="sortedAllRuns()"
          [columnDefs]="columnDefs"
          [defaultColDef]="defaultColDef"
          [localeText]="localeText"
          [pagination]="true"
          [paginationPageSize]="10"
          [paginationPageSizeSelector]="false"
          [domLayout]="'autoHeight'"
          [animateRows]="false"
          (rowClicked)="onRowClicked($event)">
        </ag-grid-angular>
      </div>

      <section *ngIf="selectedTerminalDetail() as detail" class="bg-slate-800/40 rounded-2xl border border-slate-700/50 p-5 space-y-5" data-testid="terminal-run-history-detail" aria-live="polite">
        <div class="flex items-start justify-between gap-4">
          <div>
            <p class="text-xs uppercase tracking-wider text-sky-400">Detalle terminal</p>
            <h2 class="text-lg font-semibold text-white">{{ detail.change_name || detail.run_id }}</h2>
            <p class="text-xs text-slate-400">{{ detail.project_id }} · {{ detail.status }}</p>
          </div>
          <button type="button" (click)="selectedTerminalDetail.set(null)" class="text-xs text-slate-300 hover:text-white" data-testid="close-terminal-detail">Cerrar</button>
        </div>
        <div class="grid grid-cols-2 md:grid-cols-5 gap-3" data-testid="terminal-summary">
          <span>Total: {{ measured(detail.summary.total_duration_ms) }}</span>
          <span>Trabajo: {{ measured(detail.summary.effective_duration_ms) }}</span>
          <span>Espera: {{ measured(detail.summary.wait_duration_ms) }}</span>
          <span>Residual: {{ measured(detail.summary.unclassified_duration_ms) }}</span>
          <span>Calidad: {{ detail.summary.quality }}</span>
        </div>
        <div *ngIf="detail.time_bar" data-testid="terminal-time-bar" class="text-xs text-slate-300">Trabajo/espera/no clasificado: {{ detail.time_bar.work_ms }}/{{ detail.time_bar.wait_ms }}/{{ detail.time_bar.unclassified_ms }} ms</div>
        <p *ngIf="!detail.time_bar" data-testid="terminal-time-bar-omitted" class="text-xs text-slate-400">Barra temporal: sin dato (intervalos no conciliables).</p>
        <div>
          <h3 class="text-sm font-semibold text-white mb-2">Etapas</h3>
          <table class="w-full text-xs" data-testid="terminal-stage-table"><tbody>
            <tr *ngFor="let stage of detail.stages" class="border-t border-slate-700/50">
              <td class="py-2 text-slate-200">{{ stage.stage }}</td><td class="py-2 text-slate-300">{{ stage.result }}</td><td class="py-2 text-slate-400">{{ measured(stage.effective_duration_ms) }}</td><td class="py-2 text-slate-400">reintentos {{ stage.retries }}</td>
              <td class="py-2"><a *ngFor="let evidence of stage.evidence" [href]="evidence.reference" class="text-sky-400 hover:underline mr-2">evidencia</a></td>
            </tr>
          </tbody></table>
        </div>
        <div data-testid="terminal-interventions"><h3 class="text-sm font-semibold text-white mb-2">Intervenciones</h3><span *ngIf="!detail.interventions.length" class="text-xs text-slate-400">parcial: sin confirmación de intervención</span><span *ngFor="let intervention of detail.interventions" class="inline-block text-xs text-slate-300 mr-3">{{ intervention.category }} · {{ intervention.source }}</span></div>
        <div data-testid="terminal-usage"><h3 class="text-sm font-semibold text-white mb-2">Consumo liquidado</h3><span class="text-xs text-slate-300">{{ detail.usage.quality }} · {{ detail.usage.total_tokens ?? 'sin dato' }} tokens · {{ detail.usage.total_cost_usd ?? 'sin dato' }} USD</span><div *ngFor="let item of detail.usage.by_provider_model" class="text-xs text-slate-400">{{ item.provider }}/{{ item.model }} · {{ item.tokens }} · {{ item.cost_usd }} USD</div></div>
      </section>
    </div>
  `
})
export class TrabajoComponent {
  private router = inject(Router);
  private api = inject(ApiService);
  public refresh = inject(RefreshService);

  readonly gridTheme = minimeAgGridTheme;
  readonly defaultColDef = MINIME_AG_GRID_DEFAULT_COL_DEF;
  readonly localeText = MINIME_AG_GRID_LOCALE_ES;
  readonly columnDefs: ColDef<OrchestrationRun>[] = [
    {
      headerName: 'Proyecto',
      field: 'project_id',
      filter: 'agTextColumnFilter',
      floatingFilter: true,
      flex: 1,
      cellClass: 'font-medium text-slate-200',
    },
    {
      headerName: 'Cambio OpenSpec',
      field: 'change_name',
      filter: false,
      flex: 1.4,
      valueFormatter: (params) => params.value || 'N/A',
      cellClass: 'text-slate-300',
    },
    {
      headerName: 'Etapa (Stage)',
      field: 'stage',
      filter: 'agTextColumnFilter',
      floatingFilter: true,
      flex: 1,
      cellClass: 'text-slate-300',
    },
    {
      headerName: 'Estado',
      field: 'status',
      filter: 'agTextColumnFilter',
      floatingFilter: true,
      flex: 1,
      cellClassRules: {
        'text-emerald-400 font-semibold': (p) => p.value === 'SUCCEEDED' || p.value === 'COMPLETED',
        'text-sky-400 font-semibold': (p) => p.value === 'RUNNING' || p.value === 'IN_PROGRESS',
        'text-rose-400 font-semibold': (p) => p.value === 'FAILED' || p.value === 'ERRORED',
        'text-amber-400 font-semibold': (p) =>
          p.value === 'PAUSED' || p.value === 'WAITING' || p.value === 'HUMAN_REQUIRED',
      },
    },
    {
      headerName: 'Última Actualización',
      field: 'updated_at',
      filter: false,
      flex: 1.2,
      valueGetter: (params) => params.data?.updated_at || params.data?.created_at || 'Reciente',
      cellClass: 'text-slate-400',
    },
  ];

  readonly isActionRunning = signal<boolean>(false);
  readonly actionMsg = signal<string | null>(null);
  readonly actionOk = signal<boolean>(false);
  readonly isSystemPaused = signal<boolean>(false);
  readonly selectedTerminalDetail = signal<TerminalRunHistoryDetail | null>(null);

  readonly sortedAllRuns = computed(() => {
    const timestamp = (run: OrchestrationRun): number => {
      const raw = run.updated_at || run.created_at || '';
      const ms = Date.parse(raw);
      return Number.isNaN(ms) ? 0 : ms;
    };
    return [...this.refresh.allRuns()].sort((a, b) => timestamp(b) - timestamp(a));
  });

  readonly activeRun = computed(() => {
    const runs = this.sortedAllRuns();
    return runs.find(r => r.is_active || r.status === 'RUNNING' || r.status === 'IN_PROGRESS' || r.status === 'HUMAN_REQUIRED') || null;
  });

  readonly lastCompletedRun = computed(() => {
    const runs = this.sortedAllRuns();
    return runs.filter(r => !r.is_active && (r.status === 'COMPLETED' || r.status === 'SUCCEEDED' || r.status === 'FAILED'))[0] || null;
  });

  readonly nextEligibleRequest = computed(() => {
    const reqs = this.refresh.requests();
    return reqs.find(r => r.status === 'ELIGIBLE') || null;
  });

  onRowClicked(event: RowClickedEvent<OrchestrationRun>) {
    if (event.data) {
      const run = event.data;
      if (run.is_active || ['RUNNING', 'IN_PROGRESS', 'HUMAN_REQUIRED'].includes(run.status)) {
        this.openRun(run.run_id, run.project_id);
      } else {
        void this.openTerminalDetail(run.run_id, run.project_id);
      }
    }
  }

  measured(value: number | null | undefined): string | number {
    return value === null || value === undefined ? 'sin dato' : `${value} ms`;
  }

  async openTerminalDetail(runId: string, projectId: string) {
    this.selectedTerminalDetail.set(null);
    const response = await this.api.get<TerminalRunHistoryDetail>(`/api/v1/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/history-detail`);
    if (response.ok && response.data) this.selectedTerminalDetail.set(response.data);
  }

  openRun(runId: string, projectId: string) {
    void this.router.navigate(['/trabajo-actual'], {
      queryParams: { run: runId, project: projectId }
    });
  }

  async toggleSystemPause() {
    this.isActionRunning.set(true);
    this.actionMsg.set(null);

    const willPause = !this.isSystemPaused();
    const endpoint = willPause ? '/api/v1/system/pause' : '/api/v1/system/resume';
    const msgConfirm = willPause
      ? '¿Deseas solicitar una pausa global diferida de mini me? Los ciclos activos concluirán limpiamente antes de detenerse.'
      : '¿Deseas reanudar la ejecución global de mini me?';

    if (!confirm(msgConfirm)) {
      this.isActionRunning.set(false);
      return;
    }

    try {
      const res = await this.api.post(endpoint, {});
      if (res.ok) {
        this.isSystemPaused.set(willPause);
        this.actionOk.set(true);
        this.actionMsg.set(willPause ? 'Pausa diferida solicitada exitosamente.' : 'mini me reanudado exitosamente.');
        await this.refresh.read();
      } else {
        this.actionOk.set(false);
        this.actionMsg.set(`Error al cambiar estado de ejecución: ${res.error || 'Error'}`);
      }
    } catch (e: any) {
      this.actionOk.set(false);
      this.actionMsg.set(`Error de conexión: ${e.message || e}`);
    } finally {
      this.isActionRunning.set(false);
    }
  }
}
