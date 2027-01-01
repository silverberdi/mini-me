import { CommonModule } from '@angular/common';
import { Component, OnDestroy, OnInit, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ICellRendererAngularComp } from 'ag-grid-angular';
import { AgGridAngular } from 'ag-grid-angular';
import type { ColDef, GetRowIdParams, ICellRendererParams } from 'ag-grid-community';
import { Subscription } from 'rxjs';
import { ApiService } from '../../core/api.service';
import { PushNotificationCategories, PushNotificationService } from '../../core/push-notification.service';
import { RefreshService } from '../../core/refresh.service';
import {
  MINIME_AG_GRID_DEFAULT_COL_DEF,
  MINIME_AG_GRID_LOCALE_ES,
  minimeAgGridTheme,
} from '../../shared/ag-grid-theme';

interface RegistryModel {
  id: string;
  provider_id: string;
  harness_id: string;
  canonical_model_id: string;
  origin: string;
  capabilities: Record<string, unknown>;
  discovery_status: string;
  is_enabled: boolean;
  version: number;
  diagnostic?: { code: string; summary: string; verified: boolean } | null;
}

interface ProviderCatalog {
  providers: Array<{ id: string; harnesses: string[] }>;
  harnesses: Array<{ id: string; providers: string[] }>;
  models: RegistryModel[];
}

interface ProviderRefreshResponse {
  results: Array<{ harness_id: string; status: string; code?: string; summary?: string }>;
  catalog?: ProviderCatalog;
}

interface WatchdogModelOption {
  id: string;
  provider_id: string;
  harness_id: string;
  canonical_model_id: string;
}

interface AgentCatalog {
  agents: Array<{
    id: string;
    available?: boolean;
    models?: Record<string, string[] | null>;
  }>;
}

interface WatchdogSettings {
  provider_id: string | null;
  harness_id: string | null;
  canonical_model_id: string | null;
  inactivity_threshold_minutes: number;
  mode: 'diagnostic_only' | 'mechanical_remediation';
  updated_at?: string | null;
}

interface ModelToggleCellParams extends ICellRendererParams<RegistryModel> {
  isBusy: (id: string) => boolean;
  onToggle: (model: RegistryModel, event: Event) => void;
}

@Component({
  selector: 'app-admin-model-toggle-cell',
  standalone: true,
  imports: [CommonModule],
  template: `
    <label
      *ngIf="model"
      class="inline-flex items-center gap-2 cursor-pointer"
      [attr.aria-label]="(model.is_enabled ? 'Deshabilitar ' : 'Habilitar ') + model.canonical_model_id">
      <input
        type="checkbox"
        [checked]="model.is_enabled"
        [disabled]="isBusy()"
        (change)="handleToggle($event)"
        class="h-4 w-4 rounded border-slate-600 bg-slate-800 text-sky-500">
      <span [ngClass]="model.is_enabled ? 'text-emerald-400 font-medium' : 'text-slate-400'">
        {{ model.is_enabled ? 'Habilitado' : 'Deshabilitado' }}
      </span>
    </label>
  `,
})
export class AdminModelToggleCellComponent implements ICellRendererAngularComp {
  model: RegistryModel | null = null;
  private params?: ModelToggleCellParams;

  agInit(params: ModelToggleCellParams): void {
    this.params = params;
    this.model = params.data ?? null;
  }

  refresh(params: ModelToggleCellParams): boolean {
    this.params = params;
    this.model = params.data ?? null;
    return true;
  }

  isBusy(): boolean {
    return this.model ? Boolean(this.params?.isBusy(this.model.id)) : false;
  }

  handleToggle(event: Event): void {
    if (this.model && this.params) {
      this.params.onToggle(this.model, event);
    }
  }
}

@Component({
  selector: 'app-admin-models',
  standalone: true,
  imports: [CommonModule, FormsModule, AgGridAngular],
  template: `
    <section class="space-y-5 text-slate-100">
      <header class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between" data-testid="admin-header">
        <h1 class="text-xl font-bold tracking-tight text-white">Administración / Modelos &amp; Proveedores</h1>
      </header>

      <p *ngIf="errorMessage" role="alert" class="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-200">{{ errorMessage }}</p>
      <p *ngIf="successMessage" role="status" class="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-sm text-emerald-200">{{ successMessage }}</p>

      <!-- 2-Tab Navigation -->
      <div class="flex items-center gap-2 border-b border-slate-800 pb-2" role="tablist" aria-label="Secciones de Administración">
        <button
          type="button"
          role="tab"
          data-testid="admin-tab-models"
          [attr.aria-selected]="activeTab() === 'models'"
          (click)="activeTab.set('models')"
          [ngClass]="activeTab() === 'models' ? 'bg-sky-500/10 text-sky-400 border-sky-500/30' : 'text-slate-400 hover:text-white border-transparent'"
          class="px-4 py-2 rounded-xl text-xs font-bold border transition-all flex items-center gap-2 cursor-pointer">
          <span>Modelos</span>
          <span class="px-2 py-0.5 rounded-full text-[11px] font-mono"
                [ngClass]="activeTab() === 'models' ? 'bg-sky-500 text-white' : 'bg-slate-800 text-slate-400'">
            {{ catalog?.models?.length || 0 }}
          </span>
        </button>

        <button
          type="button"
          role="tab"
          data-testid="admin-tab-settings"
          [attr.aria-selected]="activeTab() === 'settings'"
          (click)="activeTab.set('settings')"
          [ngClass]="activeTab() === 'settings' ? 'bg-sky-500/10 text-sky-400 border-sky-500/30' : 'text-slate-400 hover:text-white border-transparent'"
          class="px-4 py-2 rounded-xl text-xs font-bold border transition-all flex items-center gap-2 cursor-pointer">
          <span>Watchdog &amp; Notificaciones</span>
        </button>
      </div>

      <!-- TAB 1: Modelos (AG Grid) -->
      <section *ngIf="activeTab() === 'models'"
               aria-labelledby="models-heading"
               class="bg-slate-800/40 rounded-2xl border border-slate-700/50 overflow-hidden backdrop-blur-sm shadow-xl">
        <div class="p-4 border-b border-slate-700/60 flex items-center justify-between gap-3">
          <h2 id="models-heading" class="text-base font-semibold text-white">Catálogo de Modelos</h2>
          <div class="flex items-center gap-3">
            <span class="text-xs font-mono text-slate-400">{{ catalog?.models?.length || 0 }} modelos registrados</span>
            <button
              type="button"
              data-testid="refresh-provider-catalog"
              aria-label="Refrescar catálogo"
              (click)="refreshProviderCatalog()"
              [disabled]="refreshingCatalog"
              class="rounded-lg border border-sky-500/30 bg-sky-500/10 px-3 py-2 text-xs font-semibold text-sky-200 hover:bg-sky-500/20 disabled:cursor-not-allowed disabled:opacity-50">
              {{ refreshingCatalog ? 'Refrescando…' : 'Refrescar catálogo' }}
            </button>
          </div>
        </div>

        <ag-grid-angular
          data-testid="admin-models-grid"
          class="w-full"
          [theme]="gridTheme"
          [rowData]="catalog?.models || []"
          [columnDefs]="columnDefs"
          [defaultColDef]="defaultColDef"
          [localeText]="localeText"
          [getRowId]="getRowId"
          [pagination]="true"
          [paginationPageSize]="10"
          [paginationPageSizeSelector]="false"
          [domLayout]="'autoHeight'"
          [animateRows]="false">
        </ag-grid-angular>
      </section>

      <!-- TAB 2: Watchdog & Notificaciones -->
      <div *ngIf="activeTab() === 'settings'" class="space-y-6" data-testid="admin-settings-tab-panel">
        <section aria-labelledby="watchdog-heading" class="space-y-4 rounded-2xl border border-slate-700/50 bg-slate-800/40 p-4 sm:p-5">
          <div>
            <h2 id="watchdog-heading" class="text-base font-semibold text-white">Watchdog / SRE global</h2>
            <p class="mt-1 text-xs text-slate-400">Configuración transversal de diagnóstico y recuperación mecánica.</p>
          </div>
          <div *ngIf="watchdogSettings" class="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <label class="space-y-1.5 text-xs">
              <span class="block font-medium text-slate-300">Proveedor y modelo</span>
              <select [(ngModel)]="selectedWatchdogModelId"
                      data-testid="watchdog-model-select"
                      class="h-10 w-full rounded-xl border border-slate-700 bg-slate-950/80 px-3 text-sm text-slate-100 focus:border-sky-500 focus:outline-none">
                <option value="">Sin modelo asignado</option>
                <option *ngFor="let model of availableModels(); trackBy: trackWatchdogModel" [value]="model.id">
                  {{ model.provider_id }} / {{ model.canonical_model_id }}
                </option>
              </select>
            </label>
            <label class="space-y-1.5 text-xs">
              <span class="block font-medium text-slate-300">Umbral de inactividad (minutos)</span>
              <input type="number" min="1" step="1" [(ngModel)]="watchdogThresholdMinutes"
                     data-testid="watchdog-threshold-input"
                     class="h-10 w-full rounded-xl border border-slate-700 bg-slate-950/80 px-3 text-sm text-slate-100 focus:border-sky-500 focus:outline-none">
            </label>
            <label class="space-y-1.5 text-xs">
              <span class="block font-medium text-slate-300">Modo</span>
              <select [(ngModel)]="watchdogMode"
                      data-testid="watchdog-mode-select"
                      class="h-10 w-full rounded-xl border border-slate-700 bg-slate-950/80 px-3 text-sm text-slate-100 focus:border-sky-500 focus:outline-none">
                <option value="diagnostic_only">Solo diagnóstico</option>
                <option value="mechanical_remediation">Auto-remediación mecánica</option>
              </select>
            </label>
          </div>
          <div class="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
            <p *ngIf="watchdogSettings" class="text-xs text-slate-400">
              Guardado: {{ watchdogSettings.provider_id || 'sin modelo' }} · {{ watchdogSettings.inactivity_threshold_minutes }} min · {{ watchdogSettings.mode === 'diagnostic_only' ? 'Solo diagnóstico' : 'Auto-remediación mecánica' }}
            </p>
            <button type="button" (click)="saveWatchdogSettings()" [disabled]="savingWatchdog || !watchdogSettings"
                    class="h-10 rounded-xl border border-sky-500/30 bg-sky-500/10 hover:bg-sky-500/20 px-4 text-xs font-semibold text-sky-200 disabled:opacity-50 cursor-pointer">
              {{ savingWatchdog ? 'Guardando…' : 'Guardar Watchdog' }}
            </button>
          </div>
        </section>

        <section aria-labelledby="admin-notifications-heading"
                 data-testid="admin-notifications-section"
                 class="space-y-4 rounded-2xl border border-slate-700/50 bg-slate-800/40 p-4 sm:p-5">
          <div class="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h2 id="admin-notifications-heading" class="text-base font-semibold text-white">Notificaciones</h2>
              <p class="mt-1 text-xs text-slate-400">Preferencias de envío externo por los canales configurados; desactivarlo no oculta la bandeja ni borra el historial.</p>
            </div>
            <span class="px-2.5 py-1 rounded-full text-xs font-semibold self-start sm:self-center"
                  [ngClass]="pushService.isSubscribed() ? 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30' : 'bg-slate-700 text-slate-300'">
              {{ pushService.isSubscribed() ? 'Dispositivo suscrito' : 'Dispositivo sin suscripción Push' }}
            </span>
          </div>

          <p *ngIf="pushService.errorMessage()" role="alert" class="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">{{ pushService.errorMessage() }}</p>
          <p *ngIf="pushService.successMessage()" role="status" class="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-200">{{ pushService.successMessage() }}</p>

          <div class="rounded-xl border border-slate-700/70 bg-slate-900/60 p-4 space-y-3">
            <label class="flex items-center justify-between text-sm text-slate-200 cursor-pointer">
              <span>Enviar avisos por canales externos</span>
              <input type="checkbox"
                     data-testid="admin-external-delivery-toggle"
                     [checked]="pushService.externalDeliveryEnabled()"
                     [disabled]="pushService.savingPreferences()"
                     (change)="onExternalDeliveryChange($event)"
                     class="h-4 w-4 rounded border-slate-600 bg-slate-800 text-sky-500">
            </label>

            <div class="pt-3 border-t border-slate-800 space-y-2">
              <span class="text-xs font-semibold text-slate-400 uppercase tracking-wider block">Categorías externas</span>

              <label class="flex items-center justify-between text-xs text-slate-300 cursor-pointer">
                <span>Atención humana requerida (HUMAN_REQUIRED)</span>
                <input type="checkbox"
                       [checked]="pushService.categories().human_required"
                       [disabled]="pushService.savingPreferences()"
                       (change)="onCategoryChange('human_required', $event)"
                       class="rounded bg-slate-700 border-slate-600 text-sky-500 focus:ring-0">
              </label>

              <label class="flex items-center justify-between text-xs text-slate-300 cursor-pointer">
                <span>Resultados terminales y publicación (COMPLETED / FAILED)</span>
                <input type="checkbox"
                       [checked]="pushService.categories().terminal_outcomes"
                       [disabled]="pushService.savingPreferences()"
                       (change)="onCategoryChange('terminal_outcomes', $event)"
                       class="rounded bg-slate-700 border-slate-600 text-sky-500 focus:ring-0">
              </label>

              <label class="flex items-center justify-between text-xs text-slate-300 cursor-pointer">
                <span>Transiciones de etapa</span>
                <input type="checkbox"
                       [checked]="pushService.categories().stage_transitions"
                       [disabled]="pushService.savingPreferences()"
                       (change)="onCategoryChange('stage_transitions', $event)"
                       class="rounded bg-slate-700 border-slate-600 text-sky-500 focus:ring-0">
              </label>
            </div>
          </div>

          <div class="flex flex-wrap items-center gap-3">
            <button *ngIf="!pushService.isSubscribed()"
                    type="button"
                    (click)="pushService.subscribe()"
                    [disabled]="pushService.isLoading() || !pushService.isSupported()"
                    class="rounded-lg bg-sky-500 hover:bg-sky-400 disabled:opacity-50 px-4 py-2 text-xs font-bold text-slate-950 cursor-pointer">
              {{ pushService.isLoading() ? 'Procesando…' : 'Activar Push en este dispositivo' }}
            </button>

            <button *ngIf="pushService.isSubscribed()"
                    type="button"
                    (click)="pushService.sendTest()"
                    [disabled]="pushService.isLoading()"
                    class="rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 px-3 py-2 text-xs font-semibold text-slate-200 cursor-pointer">
              Probar Notificación
            </button>

            <button *ngIf="pushService.isSubscribed()"
                    type="button"
                    (click)="pushService.unsubscribe()"
                    [disabled]="pushService.isLoading()"
                    class="rounded-lg border border-rose-500/30 bg-rose-500/10 hover:bg-rose-500/20 px-3 py-2 text-xs font-semibold text-rose-300 cursor-pointer">
              Desactivar en este dispositivo
            </button>
          </div>
        </section>
      </div>
    </section>
  `
})
export class AdminModelsComponent implements OnInit, OnDestroy {
  readonly activeTab = signal<'models' | 'settings'>('models');
  readonly gridTheme = minimeAgGridTheme;
  readonly defaultColDef = MINIME_AG_GRID_DEFAULT_COL_DEF;
  readonly localeText = MINIME_AG_GRID_LOCALE_ES;
  readonly getRowId = (params: GetRowIdParams<RegistryModel>) => params.data.id;

  catalog: ProviderCatalog | null = null;
  busyModelId: string | null = null;
  refreshingCatalog = false;
  errorMessage = '';
  successMessage = '';
  watchdogSettings: WatchdogSettings | null = null;
  watchdogModelOptions: WatchdogModelOption[] = [];
  selectedWatchdogModelId = '';
  watchdogThresholdMinutes = 15;
  watchdogMode: WatchdogSettings['mode'] = 'diagnostic_only';
  savingWatchdog = false;
  private eventSubscriptions: Subscription[] = [];

  readonly columnDefs: ColDef<RegistryModel>[] = [
    {
      headerName: 'Proveedor / Modelo',
      colId: 'provider_model',
      valueGetter: (p) => (p.data ? `${p.data.provider_id} / ${p.data.canonical_model_id}` : ''),
      filter: 'agTextColumnFilter',
      floatingFilter: true,
      flex: 1.6,
      cellClass: 'font-medium text-slate-200',
    },
    {
      headerName: 'Origen',
      field: 'origin',
      filter: false,
      flex: 0.8,
      cellClass: 'text-slate-400',
    },
    {
      headerName: 'Harness',
      field: 'harness_id',
      filter: 'agTextColumnFilter',
      floatingFilter: true,
      flex: 0.9,
      cellClass: 'text-slate-300',
    },
    {
      headerName: 'Descubrimiento',
      colId: 'discovery_status',
      valueGetter: (p) => {
        const status = p.data?.discovery_status || '';
        const summary = p.data?.diagnostic?.summary;
        return summary ? `${status} — ${summary}` : status;
      },
      filter: 'agTextColumnFilter',
      floatingFilter: true,
      flex: 1.4,
      cellClass: 'text-slate-300',
    },
    {
      headerName: 'Estado',
      field: 'is_enabled',
      filter: 'agTextColumnFilter',
      floatingFilter: true,
      filterValueGetter: (p) => (p.data?.is_enabled ? 'Habilitado' : 'Deshabilitado'),
      cellRenderer: AdminModelToggleCellComponent,
      cellRendererParams: {
        isBusy: (id: string) => this.busyModelId === id,
        onToggle: (model: RegistryModel, event: Event) => void this.toggleModel(model, event),
      },
      flex: 1,
    },
  ];

  constructor(
    private readonly api: ApiService,
    public readonly pushService: PushNotificationService,
    private readonly refresh: RefreshService
  ) {}

  async ngOnInit(): Promise<void> {
    this.eventSubscriptions.push(
      this.refresh.providerAdminChanges.subscribe(() => void this.reloadProviderCatalog()),
      this.refresh.operatorNotificationsChanges.subscribe(() => void this.pushService.loadPreferences())
    );
    void this.pushService.loadPreferences();
    const [catalogResponse, watchdogResponse, agentCatalogResponse] = await Promise.all([
      this.api.get<ProviderCatalog>('/api/v1/admin/providers/catalog'),
      this.api.get<WatchdogSettings>('/api/v1/admin/watchdog/settings'),
      this.api.get<AgentCatalog>('/api/v1/catalogs/agents')
    ]);
    if (catalogResponse.ok && catalogResponse.data) {
      this.catalog = catalogResponse.data;
    } else {
      this.errorMessage = 'No se pudo cargar el catálogo de proveedores y modelos.';
    }
    if (agentCatalogResponse.ok && agentCatalogResponse.data) {
      this.watchdogModelOptions = this.buildWatchdogModelOptions(agentCatalogResponse.data);
    } else if (!this.errorMessage) {
      this.errorMessage = 'No se pudo cargar el catálogo global de modelos disponibles para las etapas.';
    }
    if (watchdogResponse.ok && watchdogResponse.data) {
      this.watchdogSettings = watchdogResponse.data;
      this.watchdogThresholdMinutes = watchdogResponse.data.inactivity_threshold_minutes;
      this.watchdogMode = watchdogResponse.data.mode;
      const selected = this.availableModels().find(model =>
        this.watchdogModelKey(model.provider_id, model.harness_id, model.canonical_model_id) ===
        this.watchdogModelKey(
          watchdogResponse.data!.provider_id || '',
          watchdogResponse.data!.harness_id || '',
          watchdogResponse.data!.canonical_model_id || ''
        )
      );
      this.selectedWatchdogModelId = selected?.id || '';
    } else if (!this.errorMessage) {
      this.errorMessage = 'No se pudo cargar la configuración global del Watchdog.';
    }
  }

  ngOnDestroy(): void {
    this.eventSubscriptions.forEach(subscription => subscription.unsubscribe());
  }

  private async reloadProviderCatalog(): Promise<void> {
    const [catalogResponse, watchdogResponse] = await Promise.all([
      this.api.get<ProviderCatalog>('/api/v1/admin/providers/catalog'),
      this.api.get<WatchdogSettings>('/api/v1/admin/watchdog/settings')
    ]);
    if (catalogResponse.ok && catalogResponse.data) this.catalog = catalogResponse.data;
    if (watchdogResponse.ok && watchdogResponse.data && !this.watchdogFormDirty()) {
      this.applyWatchdogSettings(watchdogResponse.data);
    }
  }

  private watchdogFormDirty(): boolean {
    if (!this.watchdogSettings) return false;
    const selected = this.availableModels().find(model => model.id === this.selectedWatchdogModelId);
    return this.watchdogThresholdMinutes !== this.watchdogSettings.inactivity_threshold_minutes
      || this.watchdogMode !== this.watchdogSettings.mode
      || (selected?.provider_id || null) !== this.watchdogSettings.provider_id
      || (selected?.harness_id || null) !== this.watchdogSettings.harness_id
      || (selected?.canonical_model_id || null) !== this.watchdogSettings.canonical_model_id;
  }

  private applyWatchdogSettings(settings: WatchdogSettings): void {
    this.watchdogSettings = settings;
    this.watchdogThresholdMinutes = settings.inactivity_threshold_minutes;
    this.watchdogMode = settings.mode;
    const selected = this.availableModels().find(model =>
      this.watchdogModelKey(model.provider_id, model.harness_id, model.canonical_model_id) ===
      this.watchdogModelKey(settings.provider_id || '', settings.harness_id || '', settings.canonical_model_id || '')
    );
    this.selectedWatchdogModelId = selected?.id || '';
  }

  availableModels(): WatchdogModelOption[] {
    const options = new Map<string, WatchdogModelOption>();
    for (const model of this.catalog?.models || []) {
      if (model.discovery_status !== 'available' || !model.is_enabled) continue;
      const key = this.watchdogModelKey(model.provider_id, model.harness_id, model.canonical_model_id);
      options.set(key, {
        id: `registry:${model.id}`,
        provider_id: model.provider_id,
        harness_id: model.harness_id,
        canonical_model_id: model.canonical_model_id
      });
    }
    for (const option of this.watchdogModelOptions) {
      const key = this.watchdogModelKey(option.provider_id, option.harness_id, option.canonical_model_id);
      if (!options.has(key)) options.set(key, option);
    }
    return [...options.values()].sort((a, b) =>
      `${a.provider_id}/${a.canonical_model_id}`.localeCompare(`${b.provider_id}/${b.canonical_model_id}`)
    );
  }

  private buildWatchdogModelOptions(catalog: AgentCatalog): WatchdogModelOption[] {
    const options = new Map<string, WatchdogModelOption>();
    for (const agent of catalog.agents || []) {
      const providerId = (agent.id || '').toLowerCase();
      if (!agent.available || !['codex', 'antigravity'].includes(providerId)) continue;
      for (const modelId of Object.keys(agent.models || {})) {
        const key = this.watchdogModelKey(providerId, providerId, modelId);
        options.set(key, {
          id: `stage:${providerId}:${modelId}`,
          provider_id: providerId,
          harness_id: providerId,
          canonical_model_id: modelId
        });
      }
    }
    return [...options.values()];
  }

  private watchdogModelKey(providerId: string, harnessId: string, modelId: string): string {
    return `${providerId.toLowerCase()}|${harnessId.toLowerCase()}|${modelId.toLowerCase()}`;
  }

  trackWatchdogModel(_index: number, model: WatchdogModelOption): string {
    return model.id;
  }

  async saveWatchdogSettings(): Promise<void> {
    if (!this.watchdogSettings || this.savingWatchdog) return;
    const selected = this.availableModels().find(model => model.id === this.selectedWatchdogModelId);
    this.savingWatchdog = true;
    this.errorMessage = '';
    this.successMessage = '';
    const response = await this.api.patch<WatchdogSettings>('/api/v1/admin/watchdog/settings', {
      provider_id: selected?.provider_id || null,
      harness_id: selected?.harness_id || null,
      canonical_model_id: selected?.canonical_model_id || null,
      inactivity_threshold_minutes: Number(this.watchdogThresholdMinutes),
      mode: this.watchdogMode
    });
    if (response.ok && response.data) {
      this.watchdogSettings = response.data;
      this.watchdogThresholdMinutes = response.data.inactivity_threshold_minutes;
      this.watchdogMode = response.data.mode;
      this.successMessage = 'La configuración global del Watchdog quedó guardada.';
    } else {
      this.errorMessage = `No se pudo guardar Watchdog: ${response.error || 'error del servidor'}`;
    }
    this.savingWatchdog = false;
  }

  async toggleModel(model: RegistryModel, event: Event): Promise<void> {
    const requestedState = (event.target as HTMLInputElement).checked;
    this.busyModelId = model.id;
    this.errorMessage = '';
    this.successMessage = '';
    const response = await this.api.patch<RegistryModel>(
      `/api/v1/admin/providers/models/${encodeURIComponent(model.id)}/enabled`,
      { is_enabled: requestedState, version: model.version }
    );
    if (response.ok && response.data) {
      this.catalog = {
        ...this.catalog!,
        models: (this.catalog?.models || []).map(item => item.id === model.id ? response.data! : item)
      };
      this.successMessage = `${model.canonical_model_id}: estado guardado en el servidor.`;
    } else {
      this.errorMessage = `No se pudo cambiar ${model.canonical_model_id}: ${response.error || 'conflicto o error del servidor'}`;
    }
    this.busyModelId = null;
  }

  async refreshProviderCatalog(): Promise<void> {
    if (this.refreshingCatalog) return;
    this.refreshingCatalog = true;
    this.errorMessage = '';
    this.successMessage = '';
    try {
      const response = await this.api.post<ProviderRefreshResponse>('/api/v1/admin/providers/refresh', {});
      if (response.ok && response.data) {
        const results = Array.isArray(response.data.results) ? response.data.results : [];
        if (response.data.catalog?.models && Array.isArray(response.data.catalog.models)) {
          this.catalog = response.data.catalog;
        }
        const unavailable = results.filter(result => result.status !== 'available');
        this.successMessage = unavailable.length > 0
          ? `Catálogo actualizado con disponibilidad parcial: ${unavailable.map(result => `${result.harness_id}: ${this.safeRefreshStatus(result.status)}`).join(', ')}.`
          : `Catálogo actualizado: ${results.length} proveedor(es) verificado(s).`;
      } else {
        this.errorMessage = this.safeRefreshError(response.status, response.error);
      }
    } finally {
      this.refreshingCatalog = false;
    }
  }

  private safeRefreshError(status: number, error?: string): string {
    if (status === 401) return 'La sesión expiró. Inicia sesión de nuevo para refrescar el catálogo.';
    if (status === 0) return 'No se pudo conectar para refrescar el catálogo.';
    if (status >= 400) return `No se pudo refrescar el catálogo (HTTP ${status}).`;
    return error === 'Sesión expirada' ? 'La sesión expiró. Inicia sesión de nuevo para refrescar el catálogo.' : 'No se pudo refrescar el catálogo.';
  }

  private safeRefreshStatus(status: string): string {
    return ['unavailable', 'blocked'].includes(status) ? status : 'no disponible';
  }

  onExternalDeliveryChange(event: Event): void {
    const enabled = (event.target as HTMLInputElement).checked;
    void this.pushService.setExternalDeliveryEnabled(enabled);
  }

  onCategoryChange(category: keyof PushNotificationCategories, event: Event): void {
    const enabled = (event.target as HTMLInputElement).checked;
    void this.pushService.updateCategory(category, enabled);
  }
}
