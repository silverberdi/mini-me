import { Component, computed, signal, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterModule, Router } from '@angular/router';
import { AgGridAngular } from 'ag-grid-angular';
import type { ColDef, RowClickedEvent } from 'ag-grid-community';
import { RefreshService } from '../../core/refresh.service';
import { ApiService } from '../../core/api.service';
import { OrchestrationRun } from '../../core/models';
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

      <!-- Operational Cards Grid (3 Paneles) -->
      <div class="grid grid-cols-1 md:grid-cols-3 gap-6">
        <!-- 1. En Ejecución -->
        <div class="bg-slate-800/40 rounded-2xl border border-slate-700/50 p-6 backdrop-blur-sm space-y-3 flex flex-col justify-between">
          <div>
            <div class="flex items-center justify-between mb-2">
              <span class="text-xs uppercase font-mono tracking-wider font-semibold text-sky-400">En Ejecución</span>
              <span class="w-2.5 h-2.5 rounded-full" [ngClass]="activeRun() ? 'bg-sky-400 animate-pulse' : 'bg-slate-600'"></span>
            </div>
            <div *ngIf="activeRun()" class="space-y-1.5">
              <div class="font-mono text-sm font-bold text-white truncate">{{ activeRun()?.run_id }}</div>
              <div class="text-xs text-slate-300 truncate">{{ activeRun()?.change_name || 'Sin cambio asignado' }}</div>
              <div class="inline-block px-2 py-0.5 text-[11px] rounded bg-slate-800 text-sky-300 border border-slate-700 font-mono mt-1">
                Etapa: {{ activeRun()?.stage }}
              </div>
            </div>
            <div *ngIf="!activeRun()" class="text-xs text-slate-500 py-3">
              No hay Run en ejecución activa en este momento.
            </div>
          </div>

          <div *ngIf="activeRun()" class="pt-3 border-t border-slate-800">
            <button
              (click)="openRun(activeRun()!.run_id, activeRun()!.project_id)"
              class="w-full py-2 rounded-xl bg-sky-600 hover:bg-sky-500 text-white font-semibold text-xs transition-colors flex items-center justify-center gap-1.5 cursor-pointer">
              <span>Supervisar en Trabajo Actual</span>
              <span>&rarr;</span>
            </button>
          </div>
        </div>

        <!-- 2. Último Terminado -->
        <div class="bg-slate-800/40 rounded-2xl border border-slate-700/50 p-6 backdrop-blur-sm space-y-3 flex flex-col justify-between">
          <div>
            <div class="flex items-center justify-between mb-2">
              <span class="text-xs uppercase font-mono tracking-wider font-semibold text-emerald-400">Último Terminado</span>
              <span class="text-xs font-mono text-slate-500">Histórico</span>
            </div>
            <div *ngIf="lastCompletedRun()" class="space-y-1.5">
              <div class="font-mono text-sm font-bold text-white truncate">{{ lastCompletedRun()?.run_id }}</div>
              <div class="text-xs text-slate-300 truncate">{{ lastCompletedRun()?.change_name || 'Sin cambio' }}</div>
              <div class="flex items-center gap-2 mt-1">
                <span class="px-2 py-0.5 text-[11px] font-semibold rounded bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                  {{ lastCompletedRun()?.status }}
                </span>
                <span class="text-[11px] text-slate-500 font-mono">{{ lastCompletedRun()?.updated_at || 'Reciente' }}</span>
              </div>
            </div>
            <div *ngIf="!lastCompletedRun()" class="text-xs text-slate-500 py-3">
              Sin entregas terminadas verificables aún.
            </div>
          </div>

          <div *ngIf="lastCompletedRun()" class="pt-3 border-t border-slate-800">
            <button
              (click)="openRun(lastCompletedRun()!.run_id, lastCompletedRun()!.project_id)"
              class="w-full py-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-300 font-semibold text-xs transition-colors cursor-pointer">
              Ver Evidencias y Diagnóstico
            </button>
          </div>
        </div>

        <!-- 3. Siguiente en Cola -->
        <div class="bg-slate-800/40 rounded-2xl border border-slate-700/50 p-6 backdrop-blur-sm space-y-3 flex flex-col justify-between">
          <div>
            <div class="flex items-center justify-between mb-2">
              <span class="text-xs uppercase font-mono tracking-wider font-semibold text-amber-400">Siguiente en Cola (FIFO)</span>
              <span class="text-xs font-mono text-slate-500">GitHub</span>
            </div>
            <div *ngIf="nextEligibleRequest()" class="space-y-1.5">
              <div class="text-xs font-mono font-bold text-sky-400">#{{ nextEligibleRequest()?.issue_number }}</div>
              <div class="text-sm font-semibold text-white truncate">{{ nextEligibleRequest()?.title }}</div>
              <p class="text-xs text-slate-400 line-clamp-2">{{ nextEligibleRequest()?.body || 'Sin descripción adicional' }}</p>
            </div>
            <div *ngIf="!nextEligibleRequest()" class="text-xs text-slate-500 py-3">
              No hay solicitudes pendientes elegibles en la cola FIFO.
            </div>
          </div>

          <div class="pt-3 border-t border-slate-800 text-[11px] text-slate-500 font-mono">
            La elegibilidad se determina estrictamente en el backend.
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
      cellClass: 'text-xs font-mono text-slate-300',
    },
    {
      headerName: 'Etapa (Stage)',
      field: 'stage',
      filter: 'agTextColumnFilter',
      floatingFilter: true,
      flex: 1,
      cellClass: 'text-xs font-medium text-slate-300',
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
      cellClass: 'text-xs text-slate-400 font-mono',
    },
  ];

  readonly isActionRunning = signal<boolean>(false);
  readonly actionMsg = signal<string | null>(null);
  readonly actionOk = signal<boolean>(false);
  readonly isSystemPaused = signal<boolean>(false);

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
      this.openRun(event.data.run_id, event.data.project_id);
    }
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
