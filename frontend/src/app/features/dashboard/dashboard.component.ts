import { Component, ElementRef, OnInit, ViewChild, computed, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterModule } from '@angular/router';
import { RefreshService } from '../../core/refresh.service';
import { AnalogGaugeComponent } from '../../shared/analog-gauge.component';
import { LineChartComponent, type LineChartDataset } from '../../shared/line-chart/line-chart.component';
import { StackedBarChartComponent, type StackedBarDataset } from '../../shared/stacked-bar-chart/stacked-bar-chart.component';
import { ScatterChartComponent } from '../../shared/scatter-chart/scatter-chart.component';
import {
  getStageBadgeClass,
  getStageIllustrationPath,
  getStagePanelClass,
  PIPELINE_STAGES,
} from '../../shared/pipeline-stage-presentation';
import type { ConfigurationComparisonPoint, OrchestrationRun, QuotaObservation, SettledCostDetail, StageBottleneckStage, TemporalTelemetryProjection, TemporalTelemetrySeries } from '../../core/models';

@Component({
  selector: 'app-dashboard',
  standalone: true,
  imports: [CommonModule, RouterModule, AnalogGaugeComponent, LineChartComponent, StackedBarChartComponent, ScatterChartComponent],
  styles: [`
    dialog:modal {
      overscroll-behavior: contain;
    }
    dialog::backdrop {
      overflow: hidden;
      overscroll-behavior: contain;
      background: rgba(2, 6, 23, 0.78);
      backdrop-filter: blur(2px);
    }
  `],
  template: `
    <div class="space-y-6">

      <!-- Human Attention Required Alert Banner -->
      <div *ngIf="refresh.humanRequiredRun()" class="p-5 rounded-2xl bg-rose-500/10 border border-rose-500/30 flex flex-col md:flex-row md:items-center justify-between gap-4 shadow-lg shadow-rose-500/5 animate-pulse">
        <div class="flex items-start gap-3.5">
          <div class="w-10 h-10 rounded-xl bg-rose-500/20 text-rose-300 flex items-center justify-center text-xl shrink-0">
            ⚠️
          </div>
          <div>
            <h3 class="text-base font-bold text-white">Atención Humana Requerida (HUMAN_REQUIRED)</h3>
            <p class="text-xs text-slate-300 mt-0.5">
              El orquestador autónomo se encuentra detenido esperando una decisión, aclaración o confirmación del operador en el Run
              <span class="font-mono font-bold text-sky-300">{{ refresh.humanRequiredRun()?.run_id }}</span>.
            </p>
          </div>
        </div>
        <a routerLink="/trabajo-actual" class="px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-500 text-white font-semibold text-xs tracking-wide shadow-md transition-all self-end md:self-center shrink-0 flex items-center gap-1.5">
          <span>Responder en Trabajo Actual</span>
          <span>&rarr;</span>
        </a>
      </div>

      <!-- Active Change Summary (Project-independent) -->
      <section class="bg-slate-800/40 rounded-2xl border border-slate-700/50 p-4 sm:p-5 backdrop-blur-sm space-y-4" aria-labelledby="active-change-heading" data-testid="active-change-card">
        <div class="flex items-center justify-between gap-3">
          <h2 id="active-change-heading" class="text-base font-semibold text-white">Change activo</h2>
          <span *ngIf="activeRun()?.project_id as runProjectId" class="text-xs font-mono px-2.5 py-0.5 rounded-full bg-sky-500/10 text-sky-400 border border-sky-500/20 truncate">{{ runProjectId }}</span>
        </div>

        <ng-container *ngIf="activeRun() as run; else noActiveRun">
          <div class="flex items-start gap-3 sm:gap-5 min-w-0">
            <div class="flex-1 min-w-0 space-y-2">
              <h3 class="text-sm sm:text-base font-bold text-white break-words" data-testid="active-change-name">
                {{ run.change_name || 'Change sin nombre asignado' }}
              </h3>
              <div *ngIf="activeRequest() as request" class="text-xs sm:text-sm text-slate-300 break-words" data-testid="active-change-request">
                <span *ngIf="request.issue_number || request.number" class="font-mono font-bold text-sky-400 mr-1">
                  #{{ request.issue_number || request.number }}
                </span>
                <span>{{ request.title }}</span>
              </div>
              <div class="flex flex-wrap items-center gap-2">
                <span class="px-2.5 py-1 text-xs font-semibold rounded-lg border"
                      [ngClass]="getStageBadgeClass(run.stage, run.stage)"
                      [title]="run.stage"
                      data-testid="active-change-stage">
                  Etapa: {{ stageLabel(run.stage) }}
                </span>
                <span class="px-2.5 py-1 text-xs font-semibold rounded-lg border"
                      [ngClass]="runStatusClass(run.status)"
                      data-testid="active-change-status">
                  {{ run.status }}
                </span>
              </div>
            </div>
            <div *ngIf="stageIllustrationPath(run.stage) as illustrationPath" class="h-20 w-24 sm:h-24 sm:w-32 shrink-0 flex items-center justify-center" data-testid="active-change-illustration-slot">
              <img [src]="illustrationPath" [alt]="'Ilustración de la etapa ' + stageLabel(run.stage)" class="max-h-full max-w-full object-contain" data-testid="active-change-illustration" />
            </div>
          </div>

          <div *ngIf="activeStageIndex(run) !== -1" class="grid grid-cols-2 sm:grid-cols-5 lg:grid-cols-10 gap-2" role="list" aria-label="Avance por etapas" data-testid="active-change-stage-progress">
            <div *ngFor="let stage of pipelineStages; let idx = index"
                 class="p-2.5 rounded-xl border flex flex-col items-center text-center transition-all"
                 [ngClass]="getStagePanelClass(stage.key, run.stage)"
                 [attr.aria-current]="stage.key === run.stage ? 'step' : null"
                 [attr.aria-label]="stage.label + (stage.key === run.stage ? ', etapa actual' : idx < activeStageIndex(run) ? ', completada' : ', pendiente')"
                 [title]="stage.label"
                 data-testid="active-change-stage-card"
                 role="listitem">
              <span class="w-6 h-6 rounded-full flex items-center justify-center text-xs font-bold font-mono mb-1.5"
                    [ngClass]="getStageBadgeClass(stage.key, run.stage)">
                {{ idx + 1 }}
              </span>
              <span class="text-[11px] font-semibold leading-tight line-clamp-2">
                {{ stage.label }}
              </span>
            </div>
          </div>

          <div class="flex justify-end pt-1">
            <a routerLink="/trabajo-actual" [queryParams]="{ run: run.run_id, project: run.project_id }"
               class="inline-flex min-h-10 items-center justify-center gap-1.5 rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-300"
               data-testid="active-change-link">
              Supervisar en Trabajo Actual <span aria-hidden="true">&rarr;</span>
            </a>
          </div>
        </ng-container>

        <ng-template #noActiveRun>
          <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 py-1">
            <p class="text-sm text-slate-300" role="status" data-testid="active-change-idle">Sin ejecución activa en este momento</p>
            <a routerLink="/backlog" class="inline-flex min-h-10 items-center justify-center gap-1.5 self-start rounded-xl bg-slate-700 px-4 py-2 text-xs font-semibold text-slate-100 transition-colors hover:bg-slate-600 focus:outline-none focus:ring-2 focus:ring-slate-300" data-testid="active-change-backlog-link">
              Iniciar o consultar en Backlog <span aria-hidden="true">&rarr;</span>
            </a>
          </div>
        </ng-template>
      </section>

      <!-- Independent Progress Bars per Active Project -->
      <section *ngIf="activeProjects().length > 0" class="bg-slate-800/40 rounded-2xl border border-slate-700/50 p-4 sm:p-5 backdrop-blur-sm space-y-3" aria-labelledby="active-projects-progress-heading" data-testid="active-projects-progress">
        <div class="flex items-center justify-between gap-3">
          <h2 id="active-projects-progress-heading" class="text-sm font-bold text-white uppercase tracking-wider font-mono">Avance por Proyecto Activo</h2>
          <span class="text-xs text-slate-500 font-mono">{{ activeProjects().length }} activos</span>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div *ngFor="let proj of activeProjects()" class="p-3.5 rounded-xl bg-slate-900/60 border border-slate-700/50 space-y-2" [attr.data-testid]="'project-progress-' + proj.project_id">
            <div class="flex items-center justify-between gap-2">
              <div class="flex items-center gap-2 min-w-0">
                <span class="text-sm font-semibold text-white truncate">{{ proj.display_name || proj.name || proj.project_id }}</span>
                <span class="text-[11px] font-mono text-slate-400 shrink-0">{{ proj.project_id }}</span>
              </div>
              <span class="text-xs font-mono font-bold text-emerald-400 shrink-0">{{ progressPercent(proj.project_id) }}%</span>
            </div>
            <div class="w-full bg-slate-700/80 rounded-full h-2 overflow-hidden border border-slate-600/60">
              <div class="bg-emerald-500 h-2 rounded-full transition-all duration-500" [style.width.%]="progressPercent(proj.project_id)"></div>
            </div>
            <div class="flex items-center justify-between text-[11px] font-mono text-slate-400">
              <span>{{ progressSublabel(proj.project_id) }}</span>
              <span *ngIf="proj.execution_policy?.effective_pause" class="text-amber-400">Pausado</span>
            </div>
          </div>
        </div>
      </section>

      <!-- Dashboard Charts Grid (2 per row, clean cards + on-demand modals for 1 & 5) -->
      <section class="space-y-4" aria-labelledby="dashboard-charts-heading" data-testid="temporal-telemetry-chart">
        <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <h2 id="dashboard-charts-heading" class="text-base font-bold text-white">Telemetría y Efectividad</h2>
            <p class="text-xs text-slate-400 mt-0.5">Tendencias verificables de los últimos {{ selectedWindowDays }} días; el trabajo efectivo excluye las esperas observadas.</p>
          </div>
          <div class="flex items-center gap-1 bg-slate-900/80 p-1 rounded-xl border border-slate-800 self-start sm:self-auto" role="group" aria-label="Rango temporal">
            <button
              *ngFor="let days of availableWindowDays"
              (click)="setWindowDays(days)"
              [ngClass]="selectedWindowDays === days ? 'bg-indigo-600 text-white font-bold shadow' : 'text-slate-400 hover:text-slate-200 font-medium'"
              class="px-2.5 py-1 text-xs rounded-lg transition-all cursor-pointer font-mono"
              [attr.aria-pressed]="selectedWindowDays === days"
              [attr.data-testid]="'telemetry-window-' + days + 'd'">
              {{ days }}d
            </button>
          </div>
        </div>

        <div class="grid grid-cols-1 xl:grid-cols-2 gap-4" data-testid="dashboard-charts-grid">
          <!-- Card 1: Calidad / Autonomía -->
          <article class="bg-slate-800/40 rounded-2xl border border-slate-700/50 p-5 backdrop-blur-sm space-y-3 shadow-lg flex flex-col justify-between" data-testid="chart-card-autonomy">
            <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-700/50 pb-3">
              <div>
                <h3 class="text-sm font-semibold text-white">1. Calidad / Autonomía</h3>
                <p class="text-[11px] text-slate-400">Etapas autónomas según evidencia registrada (%)</p>
              </div>
              <button
                type="button"
                (click)="openAutonomyModal()"
                class="px-2.5 py-1 rounded-lg border border-emerald-500/40 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20 text-xs font-medium transition-colors cursor-pointer"
                data-testid="open-autonomy-modal-btn">
                Ver desglose
              </button>
            </div>

            <ng-container *ngIf="autonomyProjection() as ap">
              <p *ngFor="let limitation of ap.coverage_limitations || []" class="rounded-lg border border-amber-800/70 bg-amber-950/30 px-2.5 py-1.5 text-[11px] text-amber-200" role="note" data-testid="telemetry-coverage-limitation">
                Cobertura limitada: {{ limitation }}
              </p>
              <div *ngIf="ap.no_data" class="h-52 flex flex-col items-center justify-center text-center p-6 text-slate-500 space-y-1" role="status" aria-live="polite">
                <span class="text-sm font-medium text-slate-400">Sin datos verificables para esta dimensión</span>
                <span class="text-xs font-mono">No se muestran ceros, estimaciones ni puntos inventados.</span>
              </div>
              <ng-container *ngIf="!ap.no_data">
                <app-line-chart
                  [labels]="autonomyChartLabels()"
                  [datasets]="autonomyChartDatasets()"
                  [selectedTimestamp]="effectiveSelectedAutonomyTimestamp()"
                  (timestampSelected)="selectedAutonomyTimestamp.set($event)"
                  ariaLabel="Calidad y autonomía por período"
                ></app-line-chart>
                <div class="flex flex-wrap gap-1.5 pt-1" aria-label="Leyenda de autonomía">
                  <div *ngFor="let series of ap.series || []" class="flex items-center gap-1 rounded-lg border border-slate-700 px-2 py-0.5 text-[11px]" [class.opacity-40]="!isSeriesVisible(series.series_id) || (hoveredSeriesId && hoveredSeriesId !== series.series_id)" (mouseenter)="hoveredSeriesId = series.series_id" (mouseleave)="hoveredSeriesId = null">
                    <button type="button" class="inline-flex items-center gap-1 focus:outline-none focus:ring-2 focus:ring-sky-300" [attr.aria-pressed]="isSeriesVisible(series.series_id)" [attr.aria-label]="'Mostrar u ocultar ' + series.label" (click)="toggleSeries(series.series_id)">
                      <span class="w-2 h-2 rounded-full" [style.background-color]="series.color"></span>{{ series.label }}
                    </button>
                    <button type="button" class="text-[10px] text-sky-300 hover:text-white" [attr.aria-label]="'Aislar ' + series.label" (click)="soloSeries(series.series_id)">Aislar</button>
                  </div>
                  <button type="button" class="text-[11px] text-slate-300 underline" (click)="restoreSeries()">Restaurar</button>
                </div>
              </ng-container>
            </ng-container>
            <div *ngIf="!autonomyProjection()" class="h-52 flex flex-col items-center justify-center text-center p-6 text-slate-500 space-y-1" role="status" aria-live="polite">
              <span class="text-sm font-medium text-slate-400">Sin datos verificables para esta dimensión</span>
              <span class="text-xs font-mono">No se muestran ceros, estimaciones ni puntos inventados.</span>
            </div>
          </article>

          <!-- Card 2: Tiempos de Entrega -->
          <article class="bg-slate-800/40 rounded-2xl border border-slate-700/50 p-5 backdrop-blur-sm space-y-3 shadow-lg flex flex-col justify-between" data-testid="chart-card-time">
            <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-700/50 pb-3">
              <div>
                <h3 class="text-sm font-semibold text-white">2. Tiempos de Entrega</h3>
                <p class="text-[11px] text-slate-400" data-testid="temporal-measure-definitions">Trabajo efectivo, tiempo total transcurrido y espera observada (min)</p>
              </div>
              <span class="text-[11px] font-mono text-slate-400">Unidad: min</span>
            </div>

            <ng-container *ngIf="timeProjection() as tp">
              <p *ngFor="let limitation of tp.coverage_limitations || []" class="rounded-lg border border-amber-800/70 bg-amber-950/30 px-2.5 py-1.5 text-[11px] text-amber-200" role="note" data-testid="telemetry-coverage-limitation">
                Cobertura limitada: {{ limitation }}
              </p>
              <p *ngIf="!tp.coverage_limitations?.length" class="rounded-lg border border-amber-800/70 bg-amber-950/30 px-2.5 py-1.5 text-[11px] text-amber-200" role="note" data-testid="telemetry-coverage-limitation">
                Cobertura limitada: Solo se contabilizan intervalos observados en fuentes internas vinculadas al Run.
              </p>
              <div *ngIf="tp.no_data" class="h-52 flex flex-col items-center justify-center text-center p-6 text-slate-500 space-y-1" role="status" aria-live="polite">
                <span class="text-sm font-medium text-slate-400">Sin datos verificables para esta dimensión</span>
                <span class="text-xs font-mono">No se muestran ceros, estimaciones ni puntos inventados.</span>
              </div>
              <ng-container *ngIf="!tp.no_data">
                <app-line-chart
                  [labels]="timeChartLabels()"
                  [datasets]="timeChartDatasets()"
                  [selectedTimestamp]="effectiveSelectedTimeTimestamp()"
                  (timestampSelected)="selectedTimeTimestamp.set($event)"
                  unit=" min"
                  [yMax]="null"
                  testId="time-line-chart-panel"
                  ariaLabel="Tiempos de entrega por período"
                ></app-line-chart>
                <div class="flex flex-wrap gap-1.5 pt-1 max-h-16 overflow-y-auto" aria-label="Leyenda de tiempos">
                  <div *ngFor="let series of tp.series || []" class="flex items-center gap-1 rounded-lg border border-slate-700 px-2 py-0.5 text-[11px]" [class.opacity-40]="!isSeriesVisible(series.series_id) || (hoveredSeriesId && hoveredSeriesId !== series.series_id)" (mouseenter)="hoveredSeriesId = series.series_id" (mouseleave)="hoveredSeriesId = null">
                    <button type="button" class="inline-flex items-center gap-1 focus:outline-none focus:ring-2 focus:ring-sky-300" [attr.aria-pressed]="isSeriesVisible(series.series_id)" [attr.aria-label]="'Mostrar u ocultar ' + series.label" (click)="toggleSeries(series.series_id)">
                      <span class="w-2 h-2 rounded-full" [style.background-color]="series.color"></span>{{ series.label }}
                    </button>
                    <button type="button" class="text-[10px] text-sky-300 hover:text-white" [attr.aria-label]="'Aislar ' + series.label" (click)="soloSeries(series.series_id)">Aislar</button>
                  </div>
                  <button type="button" class="text-[11px] text-slate-300 underline" (click)="restoreSeries()">Restaurar</button>
                </div>
              </ng-container>
            </ng-container>
            <div *ngIf="!timeProjection()" class="h-52 flex flex-col items-center justify-center text-center p-6 text-slate-500 space-y-1" role="status" aria-live="polite">
              <span class="text-sm font-medium text-slate-400">Sin datos verificables para esta dimensión</span>
              <span class="text-xs font-mono">No se muestran ceros, estimaciones ni puntos inventados.</span>
            </div>
          </article>

          <!-- Card 3: Costo liquidado (USD) -->
          <article class="bg-slate-800/40 rounded-2xl border border-slate-700/50 p-5 backdrop-blur-sm space-y-3 shadow-lg flex flex-col justify-between" data-testid="settled-cost-chart-panel">
            <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-700/50 pb-3">
              <div>
                <h3 class="text-sm font-semibold text-white">3. Costo liquidado (USD)</h3>
                <p class="text-[11px] text-slate-400">Cargos únicos verificables del ledger</p>
              </div>
              <span *ngIf="settledCostView() as sc" class="text-sm font-bold font-mono text-amber-300" data-testid="settled-cost-total">&#36;{{ sc.totalUsd }} USD</span>
            </div>

            <ng-container *ngIf="settledCostView() as sc; else noSettledCost">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="inline-flex rounded-lg border border-slate-800 bg-slate-900 p-0.5 text-xs" role="group" aria-label="Desglose de costo">
                  <button type="button" (click)="costBreakdownMode.set('by_project')" [ngClass]="costBreakdownMode() === 'by_project' ? 'bg-amber-500 text-slate-950 font-semibold' : 'text-slate-300 hover:text-white'" class="px-2 py-1 rounded-md transition-colors cursor-pointer">Por proyecto</button>
                  <button type="button" (click)="costBreakdownMode.set('by_model')" [ngClass]="costBreakdownMode() === 'by_model' ? 'bg-amber-500 text-slate-950 font-semibold' : 'text-slate-300 hover:text-white'" class="px-2 py-1 rounded-md transition-colors cursor-pointer">Por proveedor / modelo</button>
                </div>
                <select
                  aria-label="Filtrar costo por proyecto"
                  [value]="costProjectFilter()"
                  (change)="costProjectFilter.set($any($event.target).value)"
                  class="rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-200"
                >
                  <option value="all">Todos los proyectos</option>
                  <option *ngFor="let p of sc.projectOptions" [value]="p.key">{{ p.label }}</option>
                </select>
              </div>

              <app-stacked-bar-chart
                [labels]="sc.axis"
                [datasets]="sc.datasets"
                [selectedBucket]="effectiveSelectedCostBucket()"
                (bucketSelected)="selectedCostBucket.set($event)"
                ariaLabel="Costo liquidado real por período"
              ></app-stacked-bar-chart>
            </ng-container>
            <ng-template #noSettledCost>
              <div class="h-52 flex flex-col items-center justify-center text-center p-6 text-slate-500 space-y-1" role="status" aria-live="polite">
                <span class="text-sm font-medium text-slate-400">Sin datos de costo liquidado</span>
                <span class="text-xs font-mono">No existe un importe verificable en el ledger.</span>
              </div>
            </ng-template>
          </article>

          <!-- Card 4: Comparación de Configuraciones (Dispersión) -->
          <article class="bg-slate-800/40 rounded-2xl border border-slate-700/50 p-5 backdrop-blur-sm space-y-3 shadow-lg flex flex-col justify-between" data-testid="config-comparison-scatter-section">
            <div class="flex flex-col gap-2 border-b border-slate-700/50 pb-3">
              <div class="flex items-center justify-between gap-2">
                <div>
                  <h3 class="text-sm font-semibold text-white">4. Comparación de Configuraciones (Dispersión)</h3>
                  <p class="text-[11px] text-slate-400">Duración observada (X) vs costo USD (Y) y resultado de Verify</p>
                </div>
              </div>
              <div class="flex flex-wrap items-center gap-1.5 text-xs">
                <select
                  aria-label="Filtrar comparación por período"
                  [value]="comparisonWindowDays()"
                  (change)="onComparisonWindowChange($any($event.target).value)"
                  class="rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-slate-200"
                  data-testid="config-comparison-window-filter"
                >
                  <option value="7">7d</option>
                  <option value="14">14d</option>
                  <option value="30">30d</option>
                  <option value="90">90d</option>
                </select>
                <select
                  aria-label="Filtrar comparación por proyecto"
                  [value]="comparisonProjectFilter()"
                  (change)="onComparisonProjectChange($any($event.target).value)"
                  class="rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-slate-200"
                  data-testid="config-comparison-project-filter"
                >
                  <option value="">Todos los proyectos</option>
                  <option *ngFor="let opt of comparisonProjection()?.project_options || []" [value]="opt.key">{{ opt.label }}</option>
                </select>
                <select
                  aria-label="Filtrar por configuración efectiva"
                  [value]="comparisonConfigFilter()"
                  (change)="onComparisonConfigChange($any($event.target).value)"
                  class="rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-slate-200"
                  data-testid="config-comparison-config-filter"
                >
                  <option value="">Todas las configuraciones</option>
                  <option *ngFor="let opt of comparisonProjection()?.config_options || []" [value]="opt.key">{{ opt.label }}</option>
                </select>
                <select
                  aria-label="Filtrar por cohorte comparable"
                  [value]="comparisonCohortFilter()"
                  (change)="onComparisonCohortChange($any($event.target).value)"
                  class="rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-slate-200"
                  data-testid="config-comparison-cohort-filter"
                >
                  <option value="">Exploración (todas las cohortes)</option>
                  <option *ngFor="let opt of comparisonProjection()?.cohort_options || []" [value]="opt.key">{{ opt.label }}</option>
                </select>
              </div>
            </div>

            <ng-container *ngIf="comparisonProjection() as cmp; else loadingComparison">
              <div *ngIf="!cmp.ranking_allowed && cmp.ranking_disabled_reason" class="rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-200" role="status" data-testid="config-comparison-no-ranking-notice">
                {{ cmp.ranking_disabled_reason }}
              </div>
              <div *ngIf="cmp.points.length > 0; else noComparisonPoints">
                <app-scatter-chart
                  [points]="cmp.points"
                  [selectedRunId]="selectedComparisonRunId()"
                  (runSelected)="selectedComparisonRunId.set($event)"
                ></app-scatter-chart>
              </div>
              <ng-template #noComparisonPoints>
                <div class="h-44 flex flex-col items-center justify-center text-center p-6 text-slate-500 space-y-1 rounded-xl border border-slate-800 bg-slate-950/40" role="status">
                  <span class="text-sm font-medium text-slate-400">Sin ejecuciones graficables para estos filtros</span>
                  <span class="text-xs font-mono">Solo se grafican ejecuciones con duración observada y costo liquidado en ledger.</span>
                </div>
              </ng-template>
            </ng-container>
            <ng-template #loadingComparison>
              <div class="h-44 flex items-center justify-center text-xs font-mono text-slate-500">Cargando comparación de configuraciones...</div>
            </ng-template>
          </article>

          <!-- Card 5: Cuellos de Botella y Esperas por Etapa (min-run) -->
          <article class="bg-slate-800/40 rounded-2xl border border-slate-700/50 p-5 backdrop-blur-sm space-y-3 shadow-lg flex flex-col justify-between" data-testid="stage-bottlenecks-section">
            <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-700/50 pb-3">
              <div>
                <h3 class="text-sm font-semibold text-white">5. Cuellos de Botella (Etapas)</h3>
                <p class="text-[11px] text-slate-400">Trabajo efectivo y esperas observadas en min-run</p>
              </div>
              <div class="flex flex-wrap items-center gap-1.5 text-xs">
                <select
                  aria-label="Filtrar cuellos de botella por período"
                  [value]="bottleneckWindowDays()"
                  (change)="onBottleneckWindowChange($any($event.target).value)"
                  class="rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-slate-200"
                  data-testid="stage-bottlenecks-window-filter"
                >
                  <option value="7">7d</option>
                  <option value="14">14d</option>
                  <option value="30">30d</option>
                  <option value="90">90d</option>
                </select>
                <select
                  aria-label="Filtrar cuellos de botella por proyecto"
                  [value]="bottleneckProjectFilter()"
                  (change)="onBottleneckProjectChange($any($event.target).value)"
                  class="rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-slate-200"
                  data-testid="stage-bottlenecks-project-filter"
                >
                  <option value="">Todos los proyectos</option>
                  <option *ngFor="let opt of bottleneckProjection()?.project_options || []" [value]="opt.key">{{ opt.label }}</option>
                </select>
                <button
                  type="button"
                  (click)="openBottlenecksModal()"
                  class="px-2.5 py-1 rounded-lg border border-rose-500/40 bg-rose-500/10 text-rose-300 hover:bg-rose-500/20 text-xs font-medium transition-colors cursor-pointer"
                  data-testid="open-bottlenecks-modal-btn">
                  Ver detalle
                </button>
              </div>
            </div>

            <ng-container *ngIf="bottleneckProjection() as bn; else loadingBottlenecks">
              <div class="rounded-lg border border-sky-500/30 bg-sky-500/10 px-2.5 py-1.5 text-[11px] text-sky-200" role="note" data-testid="stage-bottlenecks-min-run-note">
                Agregados en <span class="font-mono font-bold">min-run</span> (no equivalen a tiempo de reloj en paralelo).
              </div>
              <div *ngIf="bottleneckChartLabels().length > 0; else noBottlenecks">
                <app-stacked-bar-chart
                  [labels]="bottleneckChartLabels()"
                  [datasets]="bottleneckChartDatasets()"
                  [selectedBucket]="selectedBottleneckStageLabel()"
                  (bucketSelected)="onBottleneckStageSelected($event, true)"
                  valueMode="minutes_run"
                  selectionLabel="Seleccionar etapa"
                  axisHeader="Etapa"
                  ariaLabel="Cuellos de botella y esperas por etapa en minutos-run"
                ></app-stacked-bar-chart>
              </div>
              <ng-template #noBottlenecks>
                <div class="h-44 flex flex-col items-center justify-center text-center p-6 text-slate-500 space-y-1 rounded-xl border border-slate-800 bg-slate-950/40" role="status">
                  <span class="text-sm font-medium text-slate-400">Sin mediciones verificables por etapa</span>
                  <span class="text-xs font-mono">No se imputan duraciones sin marca de tiempo de inicio y fin.</span>
                </div>
              </ng-template>
            </ng-container>
            <ng-template #loadingBottlenecks>
              <div class="h-44 flex items-center justify-center text-xs font-mono text-slate-500">Cargando cuellos de botella por etapa...</div>
            </ng-template>
          </article>

          <!-- Card 6: Cuota Disponible por Agente / Proveedor (4 relojes) -->
          <article class="bg-slate-800/40 rounded-2xl border border-slate-700/50 p-5 backdrop-blur-sm space-y-3 shadow-lg flex flex-col justify-between" data-testid="capacity-gauges-section">
            <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-700/50 pb-3">
              <div>
                <h3 class="text-sm font-semibold text-white">6. Cuota Disponible por Agente / Proveedor</h3>
                <p class="text-[11px] text-slate-400" data-testid="capacity-reference-note">Cuando no hay porcentaje informado, el saldo USD usa $20 como referencia visual del 100%.</p>
              </div>
              <span class="text-[11px] text-slate-500 font-mono">Tiempo Real</span>
            </div>
            <div class="grid grid-cols-2 gap-3">
              <app-analog-gauge
                label="Codex"
                unit="%"
                color="emerald"
                [value]="capacityGaugeValue('codex')"
                [max]="100"
                [textValue]="capacityTextValue('codex')"
                [detail]="capacitySecondaryDetail('codex')"
                [sublabel]="capacitySublabel('codex', 'Codex')">
              </app-analog-gauge>

              <app-analog-gauge
                label="Antigravity"
                unit="%"
                color="sky"
                [value]="capacityGaugeValue('antigravity')"
                [max]="100"
                [textValue]="capacityTextValue('antigravity')"
                [detail]="capacitySecondaryDetail('antigravity')"
                [sublabel]="capacitySublabel('antigravity', 'Antigravity')">
              </app-analog-gauge>

              <app-analog-gauge
                label="DeepSeek"
                unit="%"
                color="amber"
                [value]="capacityGaugeValue('deepseek')"
                [max]="100"
                [textValue]="capacityTextValue('deepseek')"
                [detail]="capacitySecondaryDetail('deepseek')"
                [sublabel]="capacitySublabel('deepseek', 'DeepSeek')">
              </app-analog-gauge>

              <app-analog-gauge
                label="OpenRouter"
                unit="%"
                color="sky"
                [value]="capacityGaugeValue('openrouter')"
                [max]="100"
                [textValue]="capacityTextValue('openrouter')"
                [detail]="capacitySecondaryDetail('openrouter')"
                [sublabel]="capacitySublabel('openrouter', 'OpenRouter')">
              </app-analog-gauge>
            </div>
          </article>
        </div>
      </section>

      <!-- Modal 1: Calidad / Autonomía breakdown -->
      <dialog #autonomyDialog closedby="any" aria-labelledby="autonomy-modal-title" class="w-full max-w-3xl rounded-2xl border border-slate-700 bg-slate-900 text-slate-200 p-5 shadow-2xl space-y-4">
        <div class="flex items-center justify-between border-b border-slate-800 pb-3">
          <h1 id="autonomy-modal-title" class="text-base font-semibold text-white">Desglose de Calidad / Autonomía</h1>
          <form method="dialog">
            <button type="submit" autofocus class="px-3 py-1 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 cursor-pointer">Cerrar</button>
          </form>
        </div>
        <ng-container *ngIf="autonomyProjection() as ap">
          <div *ngIf="autonomySelectedPointDetails() as selectedDetails" class="rounded-lg border border-emerald-500/30 bg-emerald-950/20 p-3 text-xs space-y-1" data-testid="autonomy-selected-point-detail">
            <div class="flex items-center justify-between font-mono text-emerald-300">
              <span>Punto seleccionado: {{ effectiveSelectedAutonomyTimestamp() }}</span>
              <button type="button" (click)="selectedAutonomyTimestamp.set(null)" class="text-slate-300 underline cursor-pointer">Limpiar</button>
            </div>
            <div *ngFor="let item of selectedDetails" class="text-slate-300">
              <span class="font-semibold">{{ item.label }}:</span> {{ item.summary }}
            </div>
          </div>
          <div class="grid gap-2 text-xs text-slate-300 sm:grid-cols-2" aria-label="Resultados de autonomía por serie" data-testid="autonomy-outcome-summary">
            <div *ngFor="let series of ap.series || []" class="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
              <span class="font-semibold text-white">{{ series.label }}</span>
              <span class="mt-1 block text-slate-400">{{ autonomySeriesSummary(series) }}</span>
            </div>
            <p class="text-slate-400 sm:col-span-2">Runs incompletos o con evidencia ambigua excluidos: {{ ap.excluded['unverified_or_incomplete'] || 0 }}</p>
          </div>
        </ng-container>
      </dialog>

      <!-- Modal 5: Cuellos de Botella & Intervalos por Etapa -->
      <dialog #bottlenecksDialog closedby="any" aria-labelledby="bottlenecks-modal-title" class="w-full max-w-4xl rounded-2xl border border-slate-700 bg-slate-900 text-slate-200 p-5 shadow-2xl space-y-4">
        <div class="flex items-center justify-between border-b border-slate-800 pb-3">
          <h1 id="bottlenecks-modal-title" class="text-base font-semibold text-white">Detalle de Cuellos de Botella y Esperas por Etapa</h1>
          <form method="dialog">
            <button type="submit" autofocus class="px-3 py-1 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 cursor-pointer">Cerrar</button>
          </form>
        </div>
        <ng-container *ngIf="bottleneckProjection() as bn">
          <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5 text-xs" data-testid="stage-bottlenecks-summary">
            <div class="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
              <div class="text-slate-400">Runs con medición</div>
              <div class="font-mono text-base font-bold text-emerald-300">{{ bn.measured_runs }} / {{ bn.total_runs_in_scope }}</div>
            </div>
            <div class="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
              <div class="text-slate-400">Sin medición (fuera del total)</div>
              <div class="font-mono text-base font-bold text-amber-300">{{ bn.unmeasured_runs }}</div>
            </div>
            <div class="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
              <div class="text-slate-400">Tramos contradictorios excluidos</div>
              <div class="font-mono text-base font-bold text-rose-300">{{ bn.contradictory_intervals_excluded }}</div>
            </div>
          </div>

          <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2" data-testid="stage-bottlenecks-stage-cards">
            <button
              *ngFor="let st of bn.stages"
              type="button"
              (click)="onBottleneckStageSelected(st.stage_label, false)"
              [ngClass]="selectedBottleneckStage()?.stage_key === st.stage_key ? 'border-rose-500/60 bg-rose-950/20' : 'border-slate-800 bg-slate-950/50'"
              class="text-left rounded-lg border p-2.5 text-xs space-y-1 cursor-pointer hover:border-slate-600">
              <div class="flex items-center justify-between">
                <span class="font-semibold text-white">{{ st.stage_label }}</span>
                <span class="font-mono text-slate-300">{{ st.total_min }} min-run</span>
              </div>
              <div class="text-[11px] font-mono text-slate-400">
                Medidos: {{ st.measured_run_count }} · Sin medición: {{ st.unmeasured_run_count }} · Cob. {{ st.coverage_pct }}%
              </div>
            </button>
          </div>

          <div *ngIf="selectedBottleneckStage() as selStage" class="rounded-xl border border-rose-500/30 bg-rose-950/20 p-3 space-y-2 text-xs max-h-72 overflow-y-auto" data-testid="stage-bottlenecks-selected-detail">
            <div class="flex items-center justify-between font-mono text-rose-200">
              <span>Detalle de etapa: {{ selStage.stage_label }} ({{ selStage.total_min }} min-run)</span>
            </div>
            <div *ngIf="selStage.contributions.length === 0" class="text-slate-400">Sin intervalos medidos en esta etapa (runs marcados como sin medición: {{ selStage.unmeasured_run_count }}).</div>
            <div *ngFor="let contrib of selStage.contributions" class="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5 space-y-1">
              <div class="flex items-center justify-between font-mono text-slate-200">
                <span>{{ contrib.run_id }} · {{ contrib.project_label }} ({{ contrib.change_name }})</span>
                <span class="text-amber-300">{{ contrib.total_minutes }} min-run</span>
              </div>
              <ul class="space-y-0.5 text-[11px] text-slate-400 font-mono">
                <li *ngFor="let iv of contrib.intervals">
                  {{ iv.category_label }}: {{ iv.duration_minutes }} min ({{ iv.start_at }} → {{ iv.end_at }}) · fuente: {{ iv.source }}
                </li>
              </ul>
            </div>
          </div>
        </ng-container>
      </dialog>
    </div>
  `
})
export class DashboardComponent implements OnInit {
  @ViewChild('autonomyDialog') private autonomyDialogRef?: ElementRef<HTMLDialogElement>;
  @ViewChild('bottlenecksDialog') private bottlenecksDialogRef?: ElementRef<HTMLDialogElement>;

  ngOnInit(): void {
    if (!this.refresh.configurationComparison()) {
      void this.reloadComparison();
    }
    if (!this.refresh.stageBottlenecks()) {
      void this.reloadBottlenecks();
    }
  }
  readonly autonomyProjection = computed(() => this.refresh.temporalTelemetry()['autonomy'] ?? null);
  readonly timeProjection = computed(() => this.refresh.temporalTelemetry()['time'] ?? null);
  readonly selectedAutonomyTimestamp = signal<string | null>(null);
  readonly selectedTimeTimestamp = signal<string | null>(null);
  readonly costBreakdownMode = signal<'by_project' | 'by_model'>('by_project');
  readonly costProjectFilter = signal<string>('all');
  readonly selectedCostBucket = signal<string | null>(null);
  readonly availableWindowDays: readonly (7 | 14 | 30 | 90)[] = [7, 14, 30, 90] as const;
  private readonly visibleSeriesIds = signal<Set<string>>(new Set());
  hoveredSeriesId: string | null = null;
  private readonly chartPalette = ['#f59e0b', '#38bdf8', '#a78bfa', '#34d399', '#fb7185', '#e2e8f0'];

  readonly effectiveSelectedAutonomyTimestamp = computed(() => {
    const selected = this.selectedAutonomyTimestamp();
    const axis = this.refresh.temporalTelemetry()['autonomy']?.axis ?? [];
    return selected && axis.includes(selected) ? selected : null;
  });

  readonly autonomyChartLabels = computed(() => {
    return this.refresh.temporalTelemetry()['autonomy']?.axis ?? [];
  });

  readonly autonomyChartDatasets = computed((): LineChartDataset[] => {
    return this.buildLineDatasets(this.refresh.temporalTelemetry()['autonomy']);
  });

  readonly effectiveSelectedTimeTimestamp = computed(() => {
    const selected = this.selectedTimeTimestamp();
    const axis = this.refresh.temporalTelemetry()['time']?.axis ?? [];
    return selected && axis.includes(selected) ? selected : null;
  });

  readonly timeChartLabels = computed(() => {
    return this.refresh.temporalTelemetry()['time']?.axis ?? [];
  });

  readonly timeChartDatasets = computed((): LineChartDataset[] => {
    return this.buildLineDatasets(this.refresh.temporalTelemetry()['time']);
  });

  readonly timeSelectedPointDetails = computed(() => {
    const ts = this.effectiveSelectedTimeTimestamp();
    const projection = this.refresh.temporalTelemetry()['time'];
    if (!ts || !projection) return null;
    const selectedIds = this.visibleSeriesIds();
    const activeSeries = selectedIds.size
      ? projection.series.filter((s) => selectedIds.has(s.series_id))
      : projection.series;
    return activeSeries.map((series) => {
      const pt = series.points.find((item) => item.timestamp === ts);
      const summary = pt
        ? `${pt.value} min · ${this.temporalPointEvidence(pt)}`
        : 'Sin datos elegibles';
      return { label: series.label, summary };
    });
  });

  private buildLineDatasets(projection: TemporalTelemetryProjection | undefined): LineChartDataset[] {
    if (!projection) return [];
    const selectedIds = this.visibleSeriesIds();
    const activeSeries = selectedIds.size
      ? projection.series.filter((s) => selectedIds.has(s.series_id))
      : projection.series;
    return activeSeries.map((series) => {
      const byBucket = new Map(series.points.map((pt) => [pt.timestamp, pt.value]));
      return {
        seriesId: series.series_id,
        label: series.label,
        borderColor: series.color,
        data: projection.axis.map((bucket) => (byBucket.has(bucket) ? byBucket.get(bucket)! : null)),
      };
    });
  }

  readonly autonomySelectedPointDetails = computed(() => {
    const ts = this.effectiveSelectedAutonomyTimestamp();
    const projection = this.refresh.temporalTelemetry()['autonomy'];
    if (!ts || !projection) return null;
    const selectedIds = this.visibleSeriesIds();
    const activeSeries = selectedIds.size
      ? projection.series.filter((s) => selectedIds.has(s.series_id))
      : projection.series;
    return activeSeries.map((series) => {
      const pt = series.points.find((item) => item.timestamp === ts);
      const summary = pt
        ? `${pt.value}% · ${this.autonomyOutcomeSummary(pt.autonomy_outcomes || {})}`
        : 'Sin datos elegibles';
      return { label: series.label, summary };
    });
  });

  readonly effectiveSelectedCostBucket = computed(() => {
    const selected = this.selectedCostBucket();
    const axis = this.refresh.settledCost()?.axis ?? [];
    return selected && axis.includes(selected) ? selected : null;
  });

  readonly settledCostView = computed(() => {
    const sc = this.refresh.settledCost();
    if (!sc || sc.status !== 'available' || !sc.details.length) return null;
    const projectFilter = this.costProjectFilter();
    const scopedDetails = projectFilter === 'all'
      ? sc.details
      : sc.details.filter((row) => row.project_id === projectFilter);
    const selectedBucket = this.effectiveSelectedCostBucket();
    const filteredDetails = selectedBucket
      ? scopedDetails.filter((row) => row.bucket === selectedBucket)
      : scopedDetails;
    const axis = sc.axis.filter((bucket) => scopedDetails.some((row) => row.bucket === bucket));
    const mode = this.costBreakdownMode();
    const groups = new Map<string, { label: string; buckets: Map<string, number> }>();
    let totalMicros = 0;
    for (const row of scopedDetails) {
      const val = Number(row.amount_usd || 0);
      totalMicros += Math.round(val * 1_000_000);
      const key = mode === 'by_project' ? row.project_id : row.effective_model;
      const label = mode === 'by_project' ? row.project_label : row.effective_model;
      let group = groups.get(key);
      if (!group) {
        group = { label, buckets: new Map() };
        groups.set(key, group);
      }
      group.buckets.set(row.bucket, (group.buckets.get(row.bucket) ?? 0) + val);
    }
    const datasets: StackedBarDataset[] = [...groups.entries()].map(([_, group], idx) => ({
      label: group.label,
      data: axis.map((bucket) => Number((group.buckets.get(bucket) ?? 0).toFixed(6))),
      backgroundColor: this.chartPalette[idx % this.chartPalette.length],
    }));
    const projectOptions = sc.by_project.map((p) => ({ key: p.key, label: p.label }));
    const totalUsd = (totalMicros / 1_000_000).toFixed(6).replace(/\.?0+$/, '') || '0';
    return {
      axis,
      datasets,
      filteredDetails,
      projectOptions,
      totalUsd,
    };
  });
  readonly pipelineStages = PIPELINE_STAGES;
  readonly activeProjects = computed(() =>
    this.refresh.projects().filter(p => (p.status || 'ACTIVE') === 'ACTIVE')
  );
  readonly activeRun = computed(() =>
    this.refresh.allRuns().find(run => run.is_active) ?? null
  );
  readonly activeRequest = computed(() => {
    const run = this.activeRun();
    if (!run?.request_id) return null;
    const projectReqs = this.refresh.projectRequestsById()[run.project_id] ?? [];
    return [...projectReqs, ...this.refresh.allRequests(), ...this.refresh.closedRequests()]
      .find(request => request.request_id === run.request_id) ?? null;
  });

  progressPercent(projectId: string): number {
    return this.refresh.projectProgressMap()[projectId]?.percent ?? 0;
  }

  progressSublabel(projectId: string): string {
    const entry = this.refresh.projectProgressMap()[projectId];
    if (!entry) return 'Cargando...';
    return entry.total === 0 ? '0 solicitudes' : `${entry.closed} de ${entry.total} cerradas`;
  }

  constructor(public refresh: RefreshService) {}

  get selectedWindowDays(): 7 | 14 | 30 | 90 {
    return this.refresh.telemetryWindowDays();
  }

  setWindowDays(days: 7 | 14 | 30 | 90): void {
    void this.refresh.setTelemetryWindowDays(days);
  }

  activeStageIndex(run: OrchestrationRun): number {
    return this.pipelineStages.findIndex(stage => stage.key === run.stage);
  }

  stageLabel(stageKey: string): string {
    return this.pipelineStages.find(stage => stage.key === stageKey)?.label ?? stageKey;
  }

  stageIllustrationPath(stageKey: string): string | null {
    return getStageIllustrationPath(stageKey);
  }

  runStatusClass(status: string): string {
    switch (status) {
      case 'SUCCEEDED':
      case 'COMPLETED':
        return 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20';
      case 'RUNNING':
      case 'IN_PROGRESS':
        return 'bg-sky-500/10 text-sky-400 border-sky-500/20';
      case 'FAILED':
      case 'ERRORED':
        return 'bg-rose-500/10 text-rose-400 border-rose-500/20';
      case 'PAUSED':
      case 'WAITING':
      case 'WAITING_CAPACITY':
      case 'HUMAN_REQUIRED':
        return 'bg-amber-500/10 text-amber-400 border-amber-500/20';
      default:
        return 'bg-slate-800 text-slate-300 border-slate-700';
    }
  }

  getStageBadgeClass(stageKey: string, currentStage: string): string {
    return getStageBadgeClass(stageKey, currentStage);
  }

  getStagePanelClass(stageKey: string, currentStage: string): string {
    return getStagePanelClass(stageKey, currentStage);
  }

  get projectProgressPercent(): number {
    const closed = this.refresh.closedRequests().length;
    const open = this.refresh.requests().length;
    const total = closed + open;
    return total === 0 ? 0 : Math.round((closed / total) * 100);
  }

  get projectProgressSublabel(): string {
    const closed = this.refresh.closedRequests().length;
    const open = this.refresh.requests().length;
    const total = closed + open;
    return total === 0 ? '0 solicitudes' : `${closed} de ${total} cerradas`;
  }

  private getQuota(provider: string) {
    return this.refresh.quotas().find(q => q.provider.toLowerCase() === provider.toLowerCase());
  }

  private observationDetails(quota: QuotaObservation): string {
    return `fuente ${quota.source}; observado ${quota.observed_at}`;
  }

  private quotaPercent(quota: QuotaObservation | undefined): number | null {
    const value = quota?.remaining_percent;
    return typeof value === 'number' && Number.isFinite(value) ? value : null;
  }

  private quotaBalance(quota: QuotaObservation | undefined): { amount: number; currency: string } | null {
    if (typeof quota?.balance !== 'number' || !Number.isFinite(quota.balance) || !quota.currency?.trim()) return null;
    return { amount: quota.balance, currency: quota.currency.trim().toUpperCase() };
  }

  private formatQuotaBalance(balance: { amount: number; currency: string }): string {
    const amount = balance.amount.toFixed(2);
    return balance.currency === 'USD' ? `$${amount} USD` : `${amount} ${balance.currency}`;
  }

  capacityGaugeValue(provider: string): number | null {
    const quota = this.getQuota(provider);
    const reportedPercent = this.quotaPercent(quota);
    if (reportedPercent !== null) return reportedPercent;

    const balance = this.quotaBalance(quota);
    if (balance?.currency === 'USD') return Math.min(100, Math.max(0, Math.round((balance.amount / 20) * 100)));
    return null;
  }

  capacityTextValue(provider: string): string | null {
    const quota = this.getQuota(provider);
    if (this.quotaPercent(quota) !== null) return null;

    const balance = this.quotaBalance(quota);
    return balance?.currency === 'USD' ? `${this.capacityGaugeValue(provider)}%` : null;
  }

  capacitySecondaryDetail(provider: string): string | null {
    const quota = this.getQuota(provider);
    const balance = this.quotaBalance(quota);
    if (!balance) return null;

    if (balance.currency !== 'USD') return `${this.formatQuotaBalance(balance)} observado; sin escala porcentual definida`;
    const projection = this.quotaPercent(quota) === null
      ? 'porcentaje visual con referencia USD 20 = 100%'
      : 'saldo observado; porcentaje informado por el proveedor';
    return `${this.formatQuotaBalance(balance)} observado; ${projection}`;
  }

  capacitySublabel(provider: string, fallbackModel: string): string {
    const quota = this.getQuota(provider);
    if (!quota) return 'No disponible (sin telemetría)';

    const model = quota.model_id || fallbackModel;
    const percent = this.quotaPercent(quota);
    if (percent !== null) return `${model} (${percent}% disponible; ${this.observationDetails(quota)})`;

    const balance = this.quotaBalance(quota);
    if (balance) {
      const scale = balance.currency === 'USD' ? 'arco con referencia visual USD 20 = 100%' : 'sin escala visual definida para esta moneda';
      return `${this.formatQuotaBalance(balance)} observado; ${scale}; ${this.observationDetails(quota)}`;
    }

    return `Estado observado: ${quota.state}; capacidad no disponible; ${this.observationDetails(quota)}`;
  }

  isSeriesVisible(seriesId: string): boolean {
    return this.visibleSeriesIds().size === 0 || this.visibleSeriesIds().has(seriesId);
  }

  toggleSeries(seriesId: string): void {
    const all = [
      ...(this.autonomyProjection()?.series ?? []),
      ...(this.timeProjection()?.series ?? []),
    ];
    const next = new Set(this.visibleSeriesIds().size ? this.visibleSeriesIds() : all.map(series => series.series_id));
    if (next.has(seriesId)) next.delete(seriesId); else next.add(seriesId);
    this.visibleSeriesIds.set(next.size === all.length ? new Set() : next);
  }

  soloSeries(seriesId: string): void {
    this.visibleSeriesIds.set(new Set([seriesId]));
  }

  restoreSeries(): void {
    this.visibleSeriesIds.set(new Set());
  }

  autonomyOutcomeSummary(outcomes: Record<string, number>): string {
    return `Sin rescate interno registrado: ${outcomes['no_intervention'] || 0}; recuperación autónoma: ${outcomes['autonomous_recovery'] || 0}; autorización de gobernanza: ${outcomes['governance_authorization'] || 0}; bloqueo técnico: ${outcomes['technical_block'] || 0}; requirió operador: ${outcomes['operator_needed'] || 0}`;
  }

  telemetrySeriesEvidence(series: TemporalTelemetrySeries): string {
    if (series.no_data || !series.points.length) return 'Sin datos elegibles';
    const runs = series.points.reduce((total, point) => total + (point.eligible_run_count || 0), 0);
    const quality = series.points.some(point => point.quality === 'partial') ? 'cobertura parcial' : 'cobertura completa';
    return `${quality} · ${runs} ejecuciones · ${series.units || ''}`;
  }

  temporalPointEvidence(point: TemporalTelemetrySeries['points'][number]): string {
    const runs = point.eligible_run_count || 0;
    const quality = point.quality === 'partial' ? 'cobertura parcial' : 'cobertura completa';
    const gateWait = point.category_values?.['human_gate_wait'];
    const gate = gateWait === undefined ? '' : ` · espera observada por gate humano: ${new Intl.NumberFormat('es').format(gateWait)} min`;
    return `${runs} ejecuciones · ${quality}${gate}`;
  }

  autonomySeriesSummary(series: TemporalTelemetrySeries): string {
    const totals = series.points.reduce<Record<string, number>>((sum, point) => {
      for (const [key, count] of Object.entries(point.autonomy_outcomes || {})) {
        sum[key] = (sum[key] || 0) + count;
      }
      return sum;
    }, {});
    return this.autonomyOutcomeSummary(totals);
  }

  readonly comparisonWindowDays = signal<number>(30);
  readonly comparisonProjectFilter = signal<string>('');
  readonly comparisonConfigFilter = signal<string>('');
  readonly comparisonCohortFilter = signal<string>('');
  readonly selectedComparisonRunId = signal<string | null>(null);

  readonly comparisonProjection = computed(() => this.refresh.configurationComparison());
  readonly selectedComparisonPoint = computed((): ConfigurationComparisonPoint | null => {
    const id = this.selectedComparisonRunId();
    if (!id) return null;
    return this.comparisonProjection()?.points.find(p => p.run_id === id) || null;
  });

  onComparisonWindowChange(raw: string): void {
    const parsed = Number(raw) || 30;
    this.comparisonWindowDays.set(parsed);
    void this.reloadComparison();
  }

  onComparisonProjectChange(value: string): void {
    this.comparisonProjectFilter.set(value);
    void this.reloadComparison();
  }

  onComparisonConfigChange(value: string): void {
    this.comparisonConfigFilter.set(value);
    void this.reloadComparison();
  }

  onComparisonCohortChange(value: string): void {
    this.comparisonCohortFilter.set(value);
    void this.reloadComparison();
  }

  private reloadComparison(): Promise<void> {
    this.selectedComparisonRunId.set(null);
    return this.refresh.loadConfigurationComparison({
      windowDays: this.comparisonWindowDays(),
      projectId: this.comparisonProjectFilter() || null,
      configKey: this.comparisonConfigFilter() || null,
      cohortId: this.comparisonCohortFilter() || null,
    });
  }

  readonly bottleneckWindowDays = signal<number>(30);
  readonly bottleneckProjectFilter = signal<string>('');
  readonly selectedBottleneckStageLabel = signal<string | null>(null);

  readonly bottleneckProjection = computed(() => this.refresh.stageBottlenecks());
  readonly bottleneckChartLabels = computed(() =>
    (this.bottleneckProjection()?.stages ?? []).map(s => s.stage_label)
  );
  readonly bottleneckChartDatasets = computed((): StackedBarDataset[] => {
    const stages = this.bottleneckProjection()?.stages ?? [];
    return [
      { label: 'Trabajo efectivo', data: stages.map(s => s.effective_work_min), backgroundColor: '#34d399' },
      { label: 'Espera por capacidad', data: stages.map(s => s.capacity_wait_min), backgroundColor: '#f59e0b' },
      { label: 'Espera por aprobación humana', data: stages.map(s => s.human_approval_wait_min), backgroundColor: '#38bdf8' },
      { label: 'Otras esperas observadas', data: stages.map(s => s.other_observed_wait_min), backgroundColor: '#a78bfa' },
      { label: 'Lapso sin cobertura', data: stages.map(s => s.uncovered_span_min), backgroundColor: '#64748b' },
    ];
  });
  readonly selectedBottleneckStage = computed((): StageBottleneckStage | null => {
    const label = this.selectedBottleneckStageLabel();
    const stages = this.bottleneckProjection()?.stages ?? [];
    if (!stages.length) return null;
    return (label ? stages.find(s => s.stage_label === label) : null) ?? stages[0];
  });

  openAutonomyModal(): void {
    this.autonomyDialogRef?.nativeElement?.showModal();
  }

  openBottlenecksModal(): void {
    this.bottlenecksDialogRef?.nativeElement?.showModal();
  }

  onBottleneckStageSelected(label: string | null, openModal = false): void {
    this.selectedBottleneckStageLabel.set(label);
    if (openModal && label) {
      this.openBottlenecksModal();
    }
  }

  onBottleneckWindowChange(raw: string): void {
    this.bottleneckWindowDays.set(Number(raw) || 30);
    void this.reloadBottlenecks();
  }

  onBottleneckProjectChange(value: string): void {
    this.bottleneckProjectFilter.set(value);
    void this.reloadBottlenecks();
  }

  private reloadBottlenecks(): Promise<void> {
    this.selectedBottleneckStageLabel.set(null);
    return this.refresh.loadStageBottlenecks({
      windowDays: this.bottleneckWindowDays(),
      projectId: this.bottleneckProjectFilter() || null,
    });
  }

}
