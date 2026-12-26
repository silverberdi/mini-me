import { CommonModule } from '@angular/common';
import { Component, ElementRef, OnDestroy, OnInit, ViewChild, computed, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { AgGridAngular } from 'ag-grid-angular';
import type { ColDef, RowClickedEvent } from 'ag-grid-community';
import { ApiService } from '../../core/api.service';
import { RefreshService } from '../../core/refresh.service';
import {
  MINIME_AG_GRID_DEFAULT_COL_DEF,
  MINIME_AG_GRID_LOCALE_ES,
  minimeAgGridTheme,
} from '../../shared/ag-grid-theme';

export interface WatchdogSuggestion {
  id: string;
  project_id: string;
  run_id: string;
  change_name: string;
  stage: string;
  candidate_sha: string | null;
  status: string;
  root_cause: string;
  affected_component: string;
  summary: string;
  evidence: Record<string, unknown>;
  improvement_suggestion: string | null;
  source_intervention_transition_key?: string | null;
  suggestion_status: 'pending' | 'converted' | 'discarded';
  created_at: string;
}

export interface SuggestionGroup {
  key: string;
  project_id: string;
  root_cause: string;
  affected_component: string;
  stage: string;
  suggestion_status: WatchdogSuggestion['suggestion_status'];
  summary: string;
  improvement_suggestion: string | null;
  count: number;
  created_at: string;
  latest: WatchdogSuggestion;
  items: WatchdogSuggestion[];
}

export function groupSuggestions(items: WatchdogSuggestion[]): SuggestionGroup[] {
  const groups = new Map<string, WatchdogSuggestion[]>();
  for (const item of items) {
    const key = [
      item.project_id,
      item.root_cause,
      item.affected_component,
      item.suggestion_status,
    ].join('::');
    const bucket = groups.get(key);
    if (bucket) bucket.push(item);
    else groups.set(key, [item]);
  }
  const result: SuggestionGroup[] = [];
  for (const [key, groupItems] of groups.entries()) {
    const sorted = [...groupItems].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));
    const latest = sorted[0];
    result.push({
      key,
      project_id: latest.project_id,
      root_cause: latest.root_cause,
      affected_component: latest.affected_component,
      stage: latest.stage,
      suggestion_status: latest.suggestion_status,
      summary: latest.summary,
      improvement_suggestion: latest.improvement_suggestion,
      count: sorted.length,
      created_at: latest.created_at,
      latest,
      items: sorted,
    });
  }
  return result.sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));
}

@Component({
  selector: 'app-mejora-continua',
  standalone: true,
  imports: [CommonModule, FormsModule, AgGridAngular],
  template: `
    <main class="mx-auto max-w-6xl space-y-5 text-slate-100">
      <header class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <h1 class="text-2xl font-bold">Mejora Continua</h1>
        <div class="flex flex-wrap items-center gap-3">
          <label class="text-xs font-medium text-slate-300">Proyecto
            <select
              [(ngModel)]="projectFilter"
              (change)="load()"
              aria-label="Proyecto"
              class="ml-2 h-9 rounded-lg border border-slate-700 bg-slate-900 px-2.5 text-sm text-slate-100">
              <option value="">Todos</option>
              <option *ngFor="let project of refresh.projects()" [value]="project.project_id">{{ project.project_id }}</option>
            </select>
          </label>
          <label *ngIf="activeTab() === 'handled'" class="text-xs font-medium text-slate-300">Estado
            <select
              [(ngModel)]="statusFilter"
              aria-label="Estado"
              class="ml-2 h-9 rounded-lg border border-slate-700 bg-slate-900 px-2.5 text-sm text-slate-100">
              <option value="">Todas</option>
              <option value="converted">Copiada como borrador</option>
              <option value="discarded">Descartada</option>
            </select>
          </label>
        </div>
      </header>

      <div class="flex flex-wrap items-center gap-2 border-b border-slate-800 pb-3" role="tablist" aria-label="Categoría de sugerencias">
        <button
          type="button"
          role="tab"
          data-testid="mejora-tab-pending"
          [attr.aria-selected]="activeTab() === 'pending'"
          (click)="selectTab('pending')"
          class="inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-semibold transition-colors cursor-pointer"
          [ngClass]="activeTab() === 'pending'
            ? 'bg-sky-500/15 text-sky-300 border border-sky-500/40'
            : 'text-slate-400 hover:text-slate-200 border border-transparent'">
          <span>Pendientes</span>
          <span class="rounded-full bg-slate-800 px-2 py-0.5 text-xs text-slate-200">{{ pendingGroups().length }}</span>
        </button>
        <button
          type="button"
          role="tab"
          data-testid="mejora-tab-handled"
          [attr.aria-selected]="activeTab() === 'handled'"
          (click)="selectTab('handled')"
          class="inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-semibold transition-colors cursor-pointer"
          [ngClass]="activeTab() === 'handled'
            ? 'bg-sky-500/15 text-sky-300 border border-sky-500/40'
            : 'text-slate-400 hover:text-slate-200 border border-transparent'">
          <span>Gestionadas</span>
          <span class="rounded-full bg-slate-800 px-2 py-0.5 text-xs text-slate-200">{{ handledGroups().length }}</span>
        </button>
      </div>

      <p *ngIf="message()" role="status" class="rounded-lg border border-sky-500/30 bg-sky-500/10 p-3 text-sm text-sky-100">{{ message() }}</p>
      <p *ngIf="error()" role="alert" class="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-100">{{ error() }}</p>

      <div *ngIf="visibleGroups().length > 0" class="rounded-xl border border-slate-700/70 bg-slate-900/60 p-2">
        <ag-grid-angular
          data-testid="mejora-continua-grid"
          class="w-full cursor-pointer"
          [theme]="agTheme"
          [rowData]="visibleGroups()"
          [columnDefs]="columnDefs"
          [defaultColDef]="defaultColDef"
          [localeText]="localeText"
          [pagination]="true"
          [paginationPageSize]="10"
          [paginationPageSizeSelector]="[10, 20, 50]"
          [domLayout]="'autoHeight'"
          [suppressCellFocus]="true"
          (rowClicked)="onRowClicked($event)">
        </ag-grid-angular>
      </div>

      <div *ngIf="visibleGroups().length === 0 && !loading()" class="rounded-xl border border-slate-700 bg-slate-800/30 p-10 text-center text-sm text-slate-400">
        No hay sugerencias para estos filtros.
      </div>
    </main>

    <dialog
      #detailDialog
      aria-labelledby="mejora-dialog-title"
      (cancel)="closeDetail()"
      class="m-auto w-full max-w-2xl rounded-2xl border border-slate-700 bg-slate-900 p-0 text-slate-100 backdrop:bg-slate-950/75">
      <div *ngIf="selectedGroup() as group" class="flex max-h-[85vh] flex-col">
        <div class="flex items-start justify-between gap-4 border-b border-slate-800 px-6 py-4">
          <div class="space-y-1">
            <h2 id="mejora-dialog-title" class="text-lg font-bold text-slate-100">
              {{ group.root_cause }} · {{ group.affected_component }}
            </h2>
            <p class="text-xs text-slate-400">
              {{ group.project_id }} · {{ group.stage }} · {{ group.count }} {{ group.count === 1 ? 'caso' : 'casos' }}
            </p>
          </div>
          <div class="flex items-center gap-2">
            <span
              class="rounded-full px-2.5 py-1 text-xs font-semibold"
              [ngClass]="statusBadgeClass(group.suggestion_status)">
              {{ statusLabel(group.suggestion_status) }}
            </span>
            <button
              type="button"
              (click)="closeDetail()"
              class="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-semibold text-slate-300 hover:bg-slate-700 cursor-pointer">
              Cerrar
            </button>
          </div>
        </div>

        <div class="space-y-4 overflow-y-auto px-6 py-5 text-sm">
          <div>
            <h3 class="text-xs font-semibold uppercase tracking-wide text-slate-400">Resumen más reciente</h3>
            <p class="mt-1 text-slate-200">{{ group.summary }}</p>
          </div>

          <div *ngIf="group.improvement_suggestion">
            <h3 class="text-xs font-semibold uppercase tracking-wide text-slate-400">Sugerencia</h3>
            <p class="mt-1 whitespace-pre-wrap rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-slate-200">{{ group.improvement_suggestion }}</p>
          </div>

          <div>
            <h3 class="text-xs font-semibold uppercase tracking-wide text-slate-400">Evidencia observada</h3>
            <pre class="mt-1 overflow-x-auto rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs text-slate-300">{{ formatEvidence(group.latest.evidence) }}</pre>
          </div>

          <div>
            <h3 class="text-xs font-semibold uppercase tracking-wide text-slate-400">Ocurrencias registradas ({{ group.items.length }})</h3>
            <ul class="mt-2 space-y-1.5 text-xs text-slate-300">
              <li *ngFor="let entry of group.items" class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800/80 bg-slate-950/40 px-3 py-2">
                <span>{{ entry.change_name }} · Run {{ entry.run_id }}</span>
                <span class="text-slate-400">{{ entry.created_at | date:'medium' }}</span>
              </li>
            </ul>
          </div>
        </div>

        <div *ngIf="group.suggestion_status === 'pending'" class="flex items-center justify-end gap-2 border-t border-slate-800 px-6 py-4">
          <button
            type="button"
            [disabled]="saving()"
            (click)="discardGroup(group)"
            class="rounded-lg border border-slate-600 px-3.5 py-2 text-sm text-slate-200 hover:bg-slate-800 disabled:opacity-50 cursor-pointer">
            Descartar
          </button>
          <button
            type="button"
            [disabled]="saving()"
            (click)="copyGroup(group)"
            class="rounded-lg bg-sky-500 px-3.5 py-2 text-sm font-semibold text-slate-950 hover:bg-sky-400 disabled:opacity-50 cursor-pointer">
            Copiar borrador
          </button>
        </div>
      </div>
    </dialog>
  `,
})
export class MejoraContinuaComponent implements OnInit, OnDestroy {
  @ViewChild('detailDialog') detailDialog?: ElementRef<HTMLDialogElement>;

  readonly items = signal<WatchdogSuggestion[]>([]);
  readonly message = signal('');
  readonly error = signal('');
  readonly loading = signal(false);
  readonly saving = signal(false);
  readonly activeTab = signal<'pending' | 'handled'>('pending');
  readonly selectedGroupKey = signal<string | null>(null);

  projectFilter = '';
  statusFilter: '' | WatchdogSuggestion['suggestion_status'] = '';

  readonly agTheme = minimeAgGridTheme;
  readonly defaultColDef: ColDef = {
    ...MINIME_AG_GRID_DEFAULT_COL_DEF,
    filter: 'agTextColumnFilter',
    cellStyle: { display: 'flex', alignItems: 'center' },
  };
  readonly localeText = MINIME_AG_GRID_LOCALE_ES;

  readonly allGroups = computed(() => groupSuggestions(this.items()));
  readonly pendingGroups = computed(() =>
    this.allGroups().filter((group) => group.suggestion_status === 'pending'),
  );
  readonly handledGroups = computed(() =>
    this.allGroups().filter((group) => group.suggestion_status !== 'pending'),
  );
  readonly visibleGroups = computed(() => {
    if (this.activeTab() === 'pending') return this.pendingGroups();
    if (!this.statusFilter) return this.handledGroups();
    return this.handledGroups().filter((group) => group.suggestion_status === this.statusFilter);
  });
  readonly selectedGroup = computed(() => {
    const key = this.selectedGroupKey();
    if (!key) return null;
    return this.allGroups().find((group) => group.key === key) || null;
  });

  readonly columnDefs: ColDef<SuggestionGroup>[] = [
    { headerName: 'Patrón / Causa', field: 'root_cause', flex: 1.3, minWidth: 160 },
    { headerName: 'Resumen', field: 'summary', flex: 2, minWidth: 220 },
    { headerName: 'Componente', field: 'affected_component', flex: 1, minWidth: 130 },
    { headerName: 'Etapa', field: 'stage', width: 120 },
    { headerName: 'Proyecto', field: 'project_id', width: 130 },
    {
      headerName: 'Casos',
      field: 'count',
      width: 100,
      filter: false,
      valueFormatter: (params) => `${params.value ?? 1} ${(params.value ?? 1) === 1 ? 'caso' : 'casos'}`,
    },
    {
      headerName: 'Estado',
      field: 'suggestion_status',
      width: 175,
      valueGetter: (params) => (params.data ? this.statusLabel(params.data.suggestion_status) : ''),
      cellClassRules: {
        'text-amber-300 font-semibold': (p) => p.data?.suggestion_status === 'pending',
        'text-sky-300 font-semibold': (p) => p.data?.suggestion_status === 'converted',
        'text-slate-400': (p) => p.data?.suggestion_status === 'discarded',
      },
    },
    {
      headerName: 'Última observación',
      field: 'created_at',
      width: 175,
      valueFormatter: (params) => (params.value ? new Date(String(params.value)).toLocaleString() : ''),
    },
  ];

  private improvementFeedSubscription: { unsubscribe(): void } | null = null;

  constructor(private readonly api: ApiService, public readonly refresh: RefreshService) {}

  ngOnInit(): void {
    this.improvementFeedSubscription = this.refresh.improvementFeedChanges.subscribe(() => void this.load());
    void this.load();
  }

  ngOnDestroy(): void {
    this.improvementFeedSubscription?.unsubscribe();
  }

  selectTab(tab: 'pending' | 'handled'): void {
    this.activeTab.set(tab);
    if (tab === 'pending') this.statusFilter = '';
  }

  async load(): Promise<void> {
    this.loading.set(true);
    this.error.set('');
    const query = new URLSearchParams();
    if (this.projectFilter) query.set('project_id', this.projectFilter);
    const response = await this.api.get<{ items: WatchdogSuggestion[]; recurrences: Record<string, number> }>(
      `/api/v1/admin/watchdog/diagnoses?${query}`,
    );
    if (response.ok && response.data) {
      this.items.set(response.data.items || []);
    } else {
      this.error.set(`No se pudo cargar el feed: ${response.error || 'error del servidor'}`);
    }
    this.loading.set(false);
  }

  onRowClicked(event: RowClickedEvent<SuggestionGroup>): void {
    if (!event.data) return;
    this.selectedGroupKey.set(event.data.key);
    const dialog = this.detailDialog?.nativeElement;
    if (dialog && !dialog.open) dialog.showModal();
  }

  closeDetail(): void {
    const dialog = this.detailDialog?.nativeElement;
    if (dialog?.open) dialog.close();
    this.selectedGroupKey.set(null);
  }

  statusLabel(status: WatchdogSuggestion['suggestion_status']): string {
    return status === 'converted' ? 'Copiada como borrador' : status === 'discarded' ? 'Descartada' : 'Pendiente';
  }

  statusBadgeClass(status: WatchdogSuggestion['suggestion_status']): string {
    if (status === 'converted') return 'bg-sky-500/20 text-sky-300 border border-sky-500/30';
    if (status === 'discarded') return 'bg-slate-700 text-slate-300';
    return 'bg-amber-500/20 text-amber-300 border border-amber-500/30';
  }

  formatEvidence(evidence: Record<string, unknown>): string {
    return JSON.stringify(evidence || {}, null, 2);
  }

  async copyGroup(group: SuggestionGroup): Promise<void> {
    this.message.set('');
    this.error.set('');
    const item = group.latest;
    const runsList = group.items.map((entry) => `${entry.run_id} (${entry.stage})`).join(', ');
    const draft =
      `Título: Mejora detectada en ${group.root_cause}\n\n` +
      `Contexto: ${group.project_id} / ${item.change_name} / ${group.stage} (${group.count} casos)\n` +
      `Runs: ${runsList}\n\n` +
      `${group.improvement_suggestion || group.summary}\n\n` +
      `Evidencia observada: ${this.formatEvidence(item.evidence)}`;
    try {
      await navigator.clipboard.writeText(draft);
    } catch {
      this.error.set('El navegador no permitió copiar. La sugerencia sigue pendiente.');
      return;
    }
    await this.setGroupStatus(group, 'converted');
    if (!this.error()) {
      this.message.set('Borrador copiado. No se creó ni modificó ningún Issue.');
      this.closeDetail();
    }
  }

  async discardGroup(group: SuggestionGroup): Promise<void> {
    await this.setGroupStatus(group, 'discarded');
    if (!this.error()) {
      this.closeDetail();
    }
  }

  private async setGroupStatus(
    group: SuggestionGroup,
    status: 'converted' | 'discarded',
  ): Promise<void> {
    this.saving.set(true);
    const updatedById = new Map<string, WatchdogSuggestion>();
    for (const candidate of group.items) {
      const response = await this.api.patch<WatchdogSuggestion>(
        `/api/v1/admin/watchdog/diagnoses/${encodeURIComponent(candidate.id)}/suggestion`,
        { status },
      );
      if (!response.ok || !response.data) {
        this.error.set(`No se pudo guardar el estado: ${response.error || 'error del servidor'}`);
        this.saving.set(false);
        return;
      }
      updatedById.set(candidate.id, response.data);
    }
    this.items.update((list) => list.map((entry) => updatedById.get(entry.id) || entry));
    this.saving.set(false);
  }
}
