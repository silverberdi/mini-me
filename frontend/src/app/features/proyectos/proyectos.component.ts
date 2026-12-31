import { Component, signal, inject, OnInit, OnDestroy, HostListener } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Subscription } from 'rxjs';
import { RouterModule, Router } from '@angular/router';
import { AgGridAngular, ICellRendererAngularComp } from 'ag-grid-angular';
import type { ColDef, GetRowIdParams, ICellRendererParams, RowClickedEvent } from 'ag-grid-community';
import { RefreshService } from '../../core/refresh.service';
import { ApiService } from '../../core/api.service';
import { ProjectAgentProfile, ProjectExecutionPolicy } from '../../core/models';
import { ModelComboboxComponent, ModelOption } from '../../shared/model-combobox.component';
import {
  MINIME_AG_GRID_DEFAULT_COL_DEF,
  MINIME_AG_GRID_LOCALE_ES,
  minimeAgGridTheme,
} from '../../shared/ag-grid-theme';

interface ProjectActiveCellParams extends ICellRendererParams<any> {
  isActive: (project: any) => boolean;
  isBusy: () => boolean;
  onToggle: (project: any, event: Event) => void;
}

@Component({
  selector: 'app-project-active-cell',
  standalone: true,
  imports: [CommonModule],
  template: `
    <label
      *ngIf="project"
      (click)="$event.stopPropagation()"
      class="inline-flex items-center gap-2 cursor-pointer"
      [attr.aria-label]="(active() ? 'Desactivar ' : 'Activar ') + (project.display_name || project.project_id)">
      <input
        type="checkbox"
        data-testid="project-active-checkbox"
        [checked]="active()"
        [disabled]="isBusy()"
        (click)="$event.stopPropagation()"
        (change)="handleToggle($event)"
        class="h-4 w-4 rounded border-slate-600 bg-slate-800 text-sky-500">
      <span [ngClass]="active() ? 'text-emerald-400 font-medium' : 'text-slate-400'">
        {{ active() ? 'Activo' : 'Pausado' }}
      </span>
    </label>
  `,
})
export class ProjectActiveCellComponent implements ICellRendererAngularComp {
  project: any = null;
  private params?: ProjectActiveCellParams;

  agInit(params: ProjectActiveCellParams): void {
    this.params = params;
    this.project = params.data ?? null;
  }

  refresh(params: ProjectActiveCellParams): boolean {
    this.params = params;
    this.project = params.data ?? null;
    return true;
  }

  active(): boolean {
    return this.project ? Boolean(this.params?.isActive(this.project)) : false;
  }

  isBusy(): boolean {
    return Boolean(this.params?.isBusy());
  }

  handleToggle(event: Event): void {
    event.stopPropagation();
    if (this.project && this.params) {
      this.params.onToggle(this.project, event);
    }
  }
}

@Component({
  selector: 'app-proyectos',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterModule, ModelComboboxComponent, AgGridAngular],
  template: `
    <div class="space-y-5">
      <!-- Header (compact, without outer card or subtitle) -->
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3" data-testid="proyectos-header">
        <h1 class="text-xl font-bold tracking-tight text-white">Proyectos Administrados</h1>
        <div class="flex items-center gap-3">
          <label class="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
            <span>Rotación automática</span>
            <input type="checkbox" [checked]="isRotationEnabled()" (change)="toggleRotation($event)"
                   [disabled]="isActionRunning()" aria-label="Rotación automática">
          </label>
          <button (click)="openCreateModal()"
                  class="px-4 py-2 rounded-xl bg-sky-500 hover:bg-sky-400 text-slate-950 font-bold text-xs tracking-wide shadow-lg shadow-sky-500/20 transition-all flex items-center gap-2 cursor-pointer">
            <span>+</span>
            <span>Nuevo Proyecto</span>
          </button>
        </div>
      </div>

      <!-- Action Feedback Banner -->
      <div *ngIf="actionMsg()"
           role="status"
           class="p-4 rounded-xl text-xs font-mono flex items-center justify-between"
           [ngClass]="actionOk() ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20' : 'bg-rose-500/10 text-rose-400 border border-rose-500/20'">
        <span>{{ actionMsg() }}</span>
        <button (click)="actionMsg.set(null)" class="text-slate-400 hover:text-white ml-2">✕</button>
      </div>

      <div *ngIf="isGlobalPauseActive()"
           class="px-4 py-3 rounded-xl bg-amber-500/10 text-amber-300 border border-amber-500/30 text-sm font-semibold"
           role="status">
        Pausado globalmente
      </div>

      <!-- Projects Grid (AG Grid, 10/page) -->
      <div class="bg-slate-800/40 rounded-2xl border border-slate-700/50 overflow-hidden backdrop-blur-sm shadow-xl">
        <div class="p-4 border-b border-slate-700/60 flex items-center justify-between">
          <h2 class="text-base font-semibold text-white">Proyectos</h2>
          <span class="text-xs font-mono text-slate-400" data-testid="proyectos-total-count">{{ refresh.projects().length }} proyectos registrados</span>
        </div>

        <ag-grid-angular
          data-testid="proyectos-grid"
          class="w-full"
          [theme]="gridTheme"
          [rowData]="refresh.projects()"
          [columnDefs]="columnDefs"
          [defaultColDef]="defaultColDef"
          [localeText]="localeText"
          [getRowId]="getRowId"
          [pagination]="true"
          [paginationPageSize]="10"
          [paginationPageSizeSelector]="false"
          [domLayout]="'autoHeight'"
          [animateRows]="false"
          (rowClicked)="onRowClicked($event)">
        </ag-grid-angular>
      </div>

      <!-- Active Project Detail Panel -->
      <div *ngIf="refresh.activeProject() && showDetailModal" role="dialog" aria-modal="true" tabindex="-1" class="fixed inset-0 z-40 flex items-center justify-center bg-slate-950/80 p-4" (keydown.escape)="closeProjectDetail()">
      <div class="bg-slate-800/95 rounded-2xl border border-slate-700/50 p-6 backdrop-blur-sm space-y-6 shadow-xl max-h-[80vh] overflow-y-auto w-full max-w-5xl relative">
        <button type="button"
                (click)="closeProjectDetail()"
                aria-label="Cerrar"
                class="absolute top-4 right-4 text-slate-400 hover:text-white text-xl p-2 cursor-pointer z-10">✕</button>
        <div class="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-slate-700/60 pb-4 pr-10">
          <div>
            <h3 class="text-lg font-bold text-white flex items-center gap-3">
              <span>Gestión: {{ refresh.activeProject().display_name || refresh.activeProject().project_id }}</span>
              <span class="px-2.5 py-0.5 text-xs font-semibold rounded-full uppercase font-mono"
                    [ngClass]="refresh.activeProject().status === 'ACTIVE' ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20' : 'bg-amber-500/10 text-amber-400 border border-amber-500/20'">
                {{ refresh.activeProject().status || 'ACTIVE' }}
              </span>
            </h3>
            <p class="text-xs text-slate-400 mt-1">Configuración técnica, perfiles de agentes y modelos asignados por etapa.</p>
          </div>

          <!-- Project Actions Toolbar -->
          <div class="flex items-center gap-2 flex-wrap">
            <button type="button" (click)="closeProjectDetail()" class="px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-300 text-xs font-semibold">Cerrar</button>
            <button
              (click)="openEditModal()"
              class="px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-sky-400 text-xs font-semibold transition-all cursor-pointer flex items-center gap-1.5">
              <span>✏️</span>
              <span>Editar Modelos & Ajustes</span>
            </button>

            <button
              (click)="toggleProjectPause()"
              [disabled]="isActionRunning()"
              class="px-3.5 py-2 rounded-xl text-xs font-semibold border transition-all cursor-pointer"
              [ngClass]="refresh.activeProject().status === 'PAUSED' ? 'bg-emerald-600 hover:bg-emerald-500 text-white border-emerald-500/30' : 'bg-amber-600/20 hover:bg-amber-600/30 text-amber-300 border-amber-500/30'">
              {{ refresh.activeProject().status === 'PAUSED' ? '▶ Reanudar' : '⏸ Pausar' }}
            </button>

            <button
              (click)="verifyConnections()"
              [disabled]="isActionRunning()"
              class="px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-xs font-semibold transition-all cursor-pointer">
              Verificar Conexiones
            </button>

            <button
              type="button"
              (click)="openCurrentWork()"
              class="px-3.5 py-2 rounded-xl bg-emerald-600/20 hover:bg-emerald-600/30 border border-emerald-500/30 text-emerald-300 text-xs font-semibold transition-all cursor-pointer">
              Trabajo Actual &rarr;
            </button>

            <button
              (click)="openBacklog()"
              class="px-3.5 py-2 rounded-xl bg-sky-600 hover:bg-sky-500 text-white text-xs font-semibold shadow-md transition-all cursor-pointer">
              Abrir Backlog &rarr;
            </button>
          </div>
        </div>

        <!-- Details Grid -->
        <div class="grid grid-cols-1 md:grid-cols-2 gap-6 text-xs font-mono">
          <div class="space-y-3 bg-slate-900/60 p-4 rounded-xl border border-slate-800">
            <div class="text-slate-300 font-bold uppercase font-sans mb-2">Identidad & Repositorio</div>
            <div class="flex justify-between py-1.5 border-b border-slate-800">
              <span class="text-slate-400 font-sans">Identificador:</span>
              <span class="text-white">{{ refresh.activeProject().project_id }}</span>
            </div>
            <div class="flex justify-between py-1.5 border-b border-slate-800">
              <span class="text-slate-400 font-sans">Repositorio GitHub:</span>
              <span class="text-slate-200">{{ refresh.activeProject().repository || refresh.activeProject().github_repo || 'No vinculado' }}</span>
            </div>
            <div class="flex justify-between py-1.5 border-b border-slate-800">
              <span class="text-slate-400 font-sans">Rama Base:</span>
              <span class="text-slate-200">{{ refresh.activeProject().base_branch || 'main' }}</span>
            </div>
            <div class="flex justify-between py-1.5 border-b border-slate-800">
              <span class="text-slate-400 font-sans">Ruta en Host:</span>
              <span class="text-slate-200 truncate max-w-[220px]">{{ refresh.activeProject().repo_path || refresh.activeProject().local_path || 'No definida' }}</span>
            </div>
          </div>

          <div class="space-y-3 bg-slate-900/60 p-4 rounded-xl border border-slate-800">
            <div class="text-slate-300 font-bold uppercase font-sans mb-2">Asignación de Modelos por Rol / Etapa</div>
            <div class="flex justify-between py-1.5 border-b border-slate-800">
              <span class="text-slate-400 font-sans">Thinking (Exploración / Propuesta):</span>
              <span class="text-sky-300 font-bold">{{ getRoleModel('thinking') }}</span>
            </div>
            <div class="flex justify-between py-1.5 border-b border-slate-800">
              <span class="text-slate-400 font-sans">Execution (Implementación):</span>
              <span class="text-emerald-300 font-bold">{{ getRoleModel('execution') }}</span>
            </div>
            <div class="flex justify-between py-1.5 border-b border-slate-800">
              <span class="text-slate-400 font-sans">Independent Review (Revisión):</span>
              <span class="text-amber-300 font-bold">{{ getRoleModel('independent_review') }}</span>
            </div>
            <div class="flex justify-between py-1.5 border-b border-slate-800">
              <span class="text-slate-400 font-sans">Fallback (Agotamiento):</span>
              <span class="text-purple-300 font-bold">{{ getRoleModel('fallback') }}</span>
            </div>
          </div>
        </div>
      </div>
      </div>
    </div>

    <!-- Modal: Crear Proyecto -->
    <div *ngIf="showCreateModal" class="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-4 bg-slate-950/80 backdrop-blur-sm animate-fade-in overscroll-contain">
      <div class="bg-slate-900 border border-slate-800 rounded-2xl w-full max-w-[min(64rem,calc(100vw-1.5rem))] sm:max-w-[min(64rem,calc(100vw-2rem))] shadow-2xl flex flex-col max-h-[calc(100dvh-1.5rem)] sm:max-h-[calc(100dvh-2rem)] overflow-hidden">
        <div class="shrink-0 px-5 sm:px-6 pt-5 pb-3 border-b border-slate-800/80 flex items-start justify-between gap-4">
          <div class="min-w-0">
            <h2 class="text-lg font-bold text-white">Registrar Nuevo Proyecto</h2>
            <p class="text-xs text-slate-400 mt-0.5">Ingresa los datos para registrar un repositorio bajo la autoridad de mini me.</p>
          </div>
          <button type="button" (click)="showCreateModal = false" aria-label="Cerrar modal" class="shrink-0 text-slate-400 hover:text-white text-lg leading-none p-1 cursor-pointer">✕</button>
        </div>

        <form (ngSubmit)="submitCreateProject()" class="flex-1 min-h-0 flex flex-col text-xs">
          <div class="flex-1 min-h-0 overflow-y-auto overflow-x-hidden px-5 sm:px-6 py-4 space-y-4">
            <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 items-end">
              <div class="min-w-0">
                <label class="block text-slate-300 font-medium mb-1">ID del Proyecto (slug único)</label>
                <input type="text" [(ngModel)]="newProject.project_id" name="project_id" required
                       placeholder="ej. mini-me, my-service"
                       class="w-full bg-slate-800 border border-slate-700 rounded-xl px-3 py-2 text-white focus:outline-none focus:border-sky-500 font-mono">
              </div>

              <div class="min-w-0">
                <label class="block text-slate-300 font-medium mb-1">Nombre Descriptivo</label>
                <input type="text" [(ngModel)]="newProject.display_name" name="display_name" required
                       placeholder="ej. Mini Me Core"
                       class="w-full bg-slate-800 border border-slate-700 rounded-xl px-3 py-2 text-white focus:outline-none focus:border-sky-500">
              </div>

              <div class="min-w-0">
                <label class="block text-slate-300 font-medium mb-1">Repositorio GitHub (owner/repo)</label>
                <input type="text" [(ngModel)]="newProject.repository" name="repository" required
                       placeholder="ej. silverberdi/mini-me"
                       class="w-full bg-slate-800 border border-slate-700 rounded-xl px-3 py-2 text-white focus:outline-none focus:border-sky-500 font-mono">
              </div>

              <div class="min-w-0">
                <label class="block text-slate-300 font-medium mb-1">Rama Base</label>
                <input type="text" [(ngModel)]="newProject.base_branch" name="base_branch" required
                       placeholder="main"
                       class="w-full bg-slate-800 border border-slate-700 rounded-xl px-3 py-2 text-white focus:outline-none focus:border-sky-500 font-mono">
              </div>
            </div>

            <div class="p-3 rounded-xl border border-slate-800 bg-slate-800/40 space-y-2">
              <label class="flex items-center gap-2.5 cursor-pointer text-slate-200 font-medium">
                <input type="checkbox" [(ngModel)]="newProject.deployment_preview_enabled" name="new_deployment_preview_enabled"
                       class="rounded border-slate-600 bg-slate-900 text-sky-500 focus:ring-sky-500">
                <span>Ambiente de pruebas (Gate E2E post-PR1)</span>
              </label>
              <div *ngIf="newProject.deployment_preview_enabled" class="pt-1">
                <label class="block text-xs text-slate-400 mb-1">Nombre del check E2E en GitHub (opcional)</label>
                <input type="text" [(ngModel)]="newProject.deployment_preview_check_name" name="new_deployment_preview_check_name"
                       placeholder="e2e-staging"
                       class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-1.5 text-white text-xs focus:outline-none focus:border-sky-500 font-mono">
              </div>
            </div>

            <div class="pt-3 border-t border-slate-800 space-y-3">
              <h3 class="font-bold text-slate-200">Modelos Asignados por Rol</h3>

              <div class="grid grid-cols-1 md:grid-cols-2 gap-3.5">
                <div class="space-y-1.5 bg-slate-800/40 p-3 rounded-xl border border-slate-800 min-w-0">
                <app-model-combobox
                  label="Thinking (Exploración)"
                  [models]="availableModels"
                  [loading]="isCatalogLoading()"
                  [(modelValue)]="newProjectProfiles.thinking"
                  (click)="markCreateSelectionsTouched()"
                  (keydown)="markCreateSelectionsTouched()"
                ></app-model-combobox>
                <div class="flex items-center gap-2 text-[10px] text-slate-400 font-mono pt-1 border-t border-slate-800/60">
                  <span class="text-slate-500">Esfuerzo:</span>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="new_effort_thinking" value="low" [(ngModel)]="newProjectEfforts.thinking" class="text-sky-500 focus:ring-0"> Bajo
                  </label>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="new_effort_thinking" value="medium" [(ngModel)]="newProjectEfforts.thinking" class="text-sky-500 focus:ring-0"> Medio
                  </label>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="new_effort_thinking" value="high" [(ngModel)]="newProjectEfforts.thinking" class="text-sky-500 focus:ring-0"> Alto
                  </label>
                </div>
              </div>

              <div class="space-y-1 bg-slate-800/40 p-2.5 rounded-xl border border-slate-800">
                <app-model-combobox
                  label="Execution (Código)"
                  [models]="availableModels"
                  [loading]="isCatalogLoading()"
                  [(modelValue)]="newProjectProfiles.execution"
                  (click)="markCreateSelectionsTouched()"
                  (keydown)="markCreateSelectionsTouched()"
                ></app-model-combobox>
                <div class="flex items-center gap-2 text-[10px] text-slate-400 font-mono pt-1 border-t border-slate-800/60">
                  <span class="text-slate-500">Esfuerzo:</span>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="new_effort_execution" value="low" [(ngModel)]="newProjectEfforts.execution" class="text-sky-500 focus:ring-0"> Bajo
                  </label>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="new_effort_execution" value="medium" [(ngModel)]="newProjectEfforts.execution" class="text-sky-500 focus:ring-0"> Medio
                  </label>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="new_effort_execution" value="high" [(ngModel)]="newProjectEfforts.execution" class="text-sky-500 focus:ring-0"> Alto
                  </label>
                </div>
              </div>

              <div class="space-y-1 bg-slate-800/40 p-2.5 rounded-xl border border-slate-800">
                <app-model-combobox
                  label="Review (Revisión Independiente)"
                  [models]="availableModels"
                  [loading]="isCatalogLoading()"
                  [(modelValue)]="newProjectProfiles.independent_review"
                  (click)="markCreateSelectionsTouched()"
                  (keydown)="markCreateSelectionsTouched()"
                ></app-model-combobox>
                <div class="flex items-center gap-2 text-[10px] text-slate-400 font-mono pt-1 border-t border-slate-800/60">
                  <span class="text-slate-500">Esfuerzo:</span>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="new_effort_review" value="low" [(ngModel)]="newProjectEfforts.independent_review" class="text-sky-500 focus:ring-0"> Bajo
                  </label>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="new_effort_review" value="medium" [(ngModel)]="newProjectEfforts.independent_review" class="text-sky-500 focus:ring-0"> Medio
                  </label>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="new_effort_review" value="high" [(ngModel)]="newProjectEfforts.independent_review" class="text-sky-500 focus:ring-0"> Alto
                  </label>
                </div>
              </div>

              <div class="space-y-1 bg-slate-800/40 p-2.5 rounded-xl border border-slate-800">
                <app-model-combobox
                  label="Fallback (Respaldo)"
                  [models]="availableModels"
                  [loading]="isCatalogLoading()"
                  [(modelValue)]="newProjectProfiles.fallback"
                  (click)="markCreateSelectionsTouched()"
                  (keydown)="markCreateSelectionsTouched()"
                ></app-model-combobox>
                <div class="flex items-center gap-2 text-[10px] text-slate-400 font-mono pt-1 border-t border-slate-800/60">
                  <span class="text-slate-500">Esfuerzo:</span>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="new_effort_fallback" value="low" [(ngModel)]="newProjectEfforts.fallback" class="text-sky-500 focus:ring-0"> Bajo
                  </label>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="new_effort_fallback" value="medium" [(ngModel)]="newProjectEfforts.fallback" class="text-sky-500 focus:ring-0"> Medio
                  </label>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="new_effort_fallback" value="high" [(ngModel)]="newProjectEfforts.fallback" class="text-sky-500 focus:ring-0"> Alto
                  </label>
                </div>
              </div>
            </div>

            <!-- Independence warning -->
            <div *ngIf="isReviewerConflict(newProjectProfiles)"
                 class="p-2.5 rounded-xl bg-amber-500/10 border border-amber-500/20 text-amber-300 text-[11px]">
              ⚠️ <strong>Principio de Independencia:</strong> La revisión independiente debe usar un modelo distinto al de Thinking y Execution.
            </div>
            <div *ngIf="isFallbackConflict(newProjectProfiles)"
                 class="p-2.5 rounded-xl bg-amber-500/10 border border-amber-500/20 text-amber-300 text-[11px]">
              ⚠️ <strong>Respaldo distinto del ejecutor:</strong> El modelo de Fallback debe ser distinto al de Execution.
            </div>

            <!-- Architecture Info Banner -->
            <div class="p-2.5 rounded-xl bg-slate-800/60 border border-slate-700/50 text-slate-400 text-[11px] space-y-1">
              <div class="font-semibold text-slate-300 flex items-center gap-1.5">
                <span>ℹ️</span> <span>Modelos y Proveedores (Contrato Rector 1.3):</span>
              </div>
              <p>• <strong>OpenCode CLI</strong>: Ejecuta modelos API externos (<strong class="text-sky-300">DeepSeek (API directa)</strong> y <strong class="text-sky-300">DeepSeek (OpenRouter)</strong>).</p>
              <p>• <strong>Anthropic Claude & Google Gemini</strong>: Operan vía el harness <strong>Antigravity</strong> con capacidades OpenSpec.</p>
              <p>• <strong>OpenAI GPT</strong>: Opera vía el harness <strong>Codex</strong>.</p>
              <p>• <strong>DeepSeek Directo</strong>: Auditor de solo lectura (<code class="text-sky-300">CONTRACT_REVIEW</code> y <code class="text-sky-300">REVIEW</code>).</p>
            </div>

            <!-- Stepper de 4 Etapas de Creación -->
            <div *ngIf="isActionRunning() || creationStep() > 0" class="p-3.5 bg-slate-800/80 rounded-xl border border-slate-700 space-y-2.5">
              <span class="text-[11px] font-bold text-sky-300 uppercase tracking-wider block">Progreso de Creación Guiada</span>
              <div class="space-y-2">
                <div *ngFor="let st of createStages; let i = index" class="flex items-start gap-2.5 text-xs">
                  <div class="w-5 h-5 rounded-full flex items-center justify-center text-[10px] font-bold shrink-0 mt-0.5"
                       [ngClass]="{
                         'bg-emerald-500/20 text-emerald-400 border border-emerald-500/40': creationStep() > i + 1,
                         'bg-sky-500 text-slate-950 animate-pulse font-bold': creationStep() === i + 1 && isActionRunning(),
                         'bg-slate-800 text-slate-500 border border-slate-700': creationStep() < i + 1
                       }">
                    {{ creationStep() > i + 1 ? '✓' : (i + 1) }}
                  </div>
                  <div>
                    <span class="font-medium block"
                          [ngClass]="{
                            'text-emerald-400': creationStep() > i + 1,
                            'text-sky-300 font-bold': creationStep() === i + 1 && isActionRunning(),
                            'text-slate-400': creationStep() < i + 1
                          }">
                      {{ st.label }}
                    </span>
                    <span class="text-[11px] text-slate-400 block">{{ st.desc }}</span>
                  </div>
                </div>
              </div>
            </div>

            <!-- Modal Error Feedback -->
            <div *ngIf="actionMsg() && !actionOk()" role="alert"
                 class="p-3 rounded-xl bg-red-500/15 border border-red-500/30 text-red-300 text-xs flex items-center justify-between gap-2">
              <div class="flex items-center gap-2">
                <span>⚠️</span>
                <span>{{ actionMsg() }}</span>
              </div>
              <button type="button" (click)="clearActionMsg()" class="text-red-400 hover:text-red-200 text-sm font-bold ml-2">✕</button>
            </div>

            <!-- Guidance for GitHub App Permission Grants -->
            <div *ngIf="actionMsg() && !actionOk() && isGitHubGrantError(actionMsg())"
                 class="p-3 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-300 text-xs space-y-1.5">
              <div class="font-bold flex items-center gap-1.5">
                <span>🔐</span>
                <span>Autorización de GitHub requerida</span>
              </div>
              <p>La GitHub App de mini me necesita acceso explícito a este repositorio. Puedes habilitarlo en GitHub:</p>
              <ol class="list-decimal list-inside pl-1 space-y-0.5 text-[11px] text-amber-200">
                <li>Ve a <strong>GitHub &rarr; Settings &rarr; Applications &rarr; Installed GitHub Apps</strong></li>
                <li>Selecciona la instalación de <strong>mini me</strong> &rarr; sección <em>Repository Access</em></li>
                <li>Elige <strong>All repositories</strong> o añade este repositorio a la lista seleccionada.</li>
              </ol>
            </div>
          </div>

          </div>

          <div class="shrink-0 px-5 sm:px-6 py-3.5 border-t border-slate-800/80 bg-slate-900/95 flex items-center justify-end gap-3">
            <button type="button" (click)="showCreateModal = false"
                    class="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 font-semibold cursor-pointer">
              Cancelar
            </button>
            <button type="submit" [disabled]="isActionRunning() || !isFormValid(newProjectProfiles)"
                    class="px-4 py-2 rounded-xl bg-sky-500 hover:bg-sky-400 disabled:opacity-50 text-slate-950 font-bold cursor-pointer">
              {{ isActionRunning() ? 'Guardando…' : 'Crear Proyecto' }}
            </button>
          </div>
        </form>
      </div>
    </div>

    <!-- Modal: Editar Proyecto & Asignación de Modelos -->
    <div *ngIf="showEditModal" class="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-4 bg-slate-950/80 backdrop-blur-sm animate-fade-in overscroll-contain">
      <div class="bg-slate-900 border border-slate-800 rounded-2xl w-full max-w-[min(64rem,calc(100vw-1.5rem))] sm:max-w-[min(64rem,calc(100vw-2rem))] shadow-2xl flex flex-col max-h-[calc(100dvh-1.5rem)] sm:max-h-[calc(100dvh-2rem)] overflow-hidden">
        <div class="shrink-0 px-5 sm:px-6 pt-5 pb-3 border-b border-slate-800/80 flex items-start justify-between gap-4">
          <div class="min-w-0">
            <h2 class="text-lg font-bold text-white">Editar Proyecto: {{ editProject.project_id }}</h2>
            <p class="text-xs text-slate-400 mt-0.5">Modifica nombre, rama base y los modelos autónomos asignados por etapa.</p>
          </div>
          <button type="button" (click)="showEditModal = false" aria-label="Cerrar modal" class="shrink-0 text-slate-400 hover:text-white text-lg leading-none p-1 cursor-pointer">✕</button>
        </div>

        <form (ngSubmit)="submitEditProject()" class="flex-1 min-h-0 flex flex-col text-xs">
          <div class="flex-1 min-h-0 overflow-y-auto overflow-x-hidden px-5 sm:px-6 py-4 space-y-4">
            <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3 items-end">
              <div class="min-w-0">
                <label class="block text-slate-300 font-medium mb-1">Nombre Descriptivo</label>
                <input type="text" [(ngModel)]="editProject.display_name" name="display_name" required
                       class="w-full bg-slate-800 border border-slate-700 rounded-xl px-3 py-2 text-white focus:outline-none focus:border-sky-500">
              </div>

              <div class="min-w-0">
                <label class="block text-slate-300 font-medium mb-1">Rama Base</label>
                <input type="text" [(ngModel)]="editProject.base_branch" name="base_branch" required
                       class="w-full bg-slate-800 border border-slate-700 rounded-xl px-3 py-2 text-white focus:outline-none focus:border-sky-500 font-mono">
              </div>

              <div class="p-2.5 rounded-xl border border-slate-800 bg-slate-800/40 space-y-2 md:col-span-2 lg:col-span-1 min-w-0">
                <label class="flex items-center gap-2.5 cursor-pointer text-slate-200 font-medium">
                  <input type="checkbox" [(ngModel)]="editProject.deployment_preview_enabled" name="edit_deployment_preview_enabled"
                         class="rounded border-slate-600 bg-slate-900 text-sky-500 focus:ring-sky-500">
                  <span>Ambiente de pruebas (Gate E2E post-PR1)</span>
                </label>
                <div *ngIf="editProject.deployment_preview_enabled" class="pt-1">
                  <label class="block text-xs text-slate-400 mb-1">Nombre del check E2E en GitHub (opcional)</label>
                  <input type="text" [(ngModel)]="editProject.deployment_preview_check_name" name="edit_deployment_preview_check_name"
                         placeholder="e2e-staging"
                         class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-1.5 text-white text-xs focus:outline-none focus:border-sky-500 font-mono">
                </div>
              </div>
            </div>

            <div class="pt-3 border-t border-slate-800 space-y-3">
              <h3 class="font-bold text-slate-200">Asignación de Modelos por Rol</h3>

              <div class="grid grid-cols-1 md:grid-cols-2 gap-3.5">
                <div class="space-y-1.5 bg-slate-800/40 p-3 rounded-xl border border-slate-800 min-w-0">
                <app-model-combobox
                  label="Thinking (Exploración)"
                  [models]="availableModels"
                  [loading]="isCatalogLoading()"
                  [(modelValue)]="editProjectProfiles.thinking"
                ></app-model-combobox>
                <div class="flex items-center gap-2 text-[10px] text-slate-400 font-mono pt-1 border-t border-slate-800/60">
                  <span class="text-slate-500">Esfuerzo:</span>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="edit_effort_thinking" value="low" [(ngModel)]="editProjectEfforts.thinking" class="text-sky-500 focus:ring-0"> Bajo
                  </label>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="edit_effort_thinking" value="medium" [(ngModel)]="editProjectEfforts.thinking" class="text-sky-500 focus:ring-0"> Medio
                  </label>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="edit_effort_thinking" value="high" [(ngModel)]="editProjectEfforts.thinking" class="text-sky-500 focus:ring-0"> Alto
                  </label>
                </div>
              </div>

              <div class="space-y-1 bg-slate-800/40 p-2.5 rounded-xl border border-slate-800">
                <app-model-combobox
                  label="Execution (Código)"
                  [models]="availableModels"
                  [loading]="isCatalogLoading()"
                  [(modelValue)]="editProjectProfiles.execution"
                ></app-model-combobox>
                <div class="flex items-center gap-2 text-[10px] text-slate-400 font-mono pt-1 border-t border-slate-800/60">
                  <span class="text-slate-500">Esfuerzo:</span>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="edit_effort_execution" value="low" [(ngModel)]="editProjectEfforts.execution" class="text-sky-500 focus:ring-0"> Bajo
                  </label>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="edit_effort_execution" value="medium" [(ngModel)]="editProjectEfforts.execution" class="text-sky-500 focus:ring-0"> Medio
                  </label>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="edit_effort_execution" value="high" [(ngModel)]="editProjectEfforts.execution" class="text-sky-500 focus:ring-0"> Alto
                  </label>
                </div>
              </div>

              <div class="space-y-1 bg-slate-800/40 p-2.5 rounded-xl border border-slate-800">
                <app-model-combobox
                  label="Review (Revisión Independiente)"
                  [models]="availableModels"
                  [loading]="isCatalogLoading()"
                  [(modelValue)]="editProjectProfiles.independent_review"
                ></app-model-combobox>
                <div class="flex items-center gap-2 text-[10px] text-slate-400 font-mono pt-1 border-t border-slate-800/60">
                  <span class="text-slate-500">Esfuerzo:</span>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="edit_effort_review" value="low" [(ngModel)]="editProjectEfforts.independent_review" class="text-sky-500 focus:ring-0"> Bajo
                  </label>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="edit_effort_review" value="medium" [(ngModel)]="editProjectEfforts.independent_review" class="text-sky-500 focus:ring-0"> Medio
                  </label>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="edit_effort_review" value="high" [(ngModel)]="editProjectEfforts.independent_review" class="text-sky-500 focus:ring-0"> Alto
                  </label>
                </div>
              </div>

              <div class="space-y-1 bg-slate-800/40 p-2.5 rounded-xl border border-slate-800">
                <app-model-combobox
                  label="Fallback (Respaldo)"
                  [models]="availableModels"
                  [loading]="isCatalogLoading()"
                  [(modelValue)]="editProjectProfiles.fallback"
                ></app-model-combobox>
                <div class="flex items-center gap-2 text-[10px] text-slate-400 font-mono pt-1 border-t border-slate-800/60">
                  <span class="text-slate-500">Esfuerzo:</span>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="edit_effort_fallback" value="low" [(ngModel)]="editProjectEfforts.fallback" class="text-sky-500 focus:ring-0"> Bajo
                  </label>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="edit_effort_fallback" value="medium" [(ngModel)]="editProjectEfforts.fallback" class="text-sky-500 focus:ring-0"> Medio
                  </label>
                  <label class="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                    <input type="radio" name="edit_effort_fallback" value="high" [(ngModel)]="editProjectEfforts.fallback" class="text-sky-500 focus:ring-0"> Alto
                  </label>
                </div>
              </div>
            </div>

            <!-- Independence warning -->
            <div *ngIf="isReviewerConflict(editProjectProfiles)"
                 class="p-2.5 rounded-xl bg-amber-500/10 border border-amber-500/20 text-amber-300 text-[11px]">
              ⚠️ <strong>Principio de Independencia:</strong> La revisión independiente debe usar un modelo distinto al de Thinking y Execution.
            </div>
            <div *ngIf="isFallbackConflict(editProjectProfiles)"
                 class="p-2.5 rounded-xl bg-amber-500/10 border border-amber-500/20 text-amber-300 text-[11px]">
              ⚠️ <strong>Respaldo distinto del ejecutor:</strong> El modelo de Fallback debe ser distinto al de Execution.
            </div>

            <!-- Architecture Info Banner -->
            <div class="p-2.5 rounded-xl bg-slate-800/60 border border-slate-700/50 text-slate-400 text-[11px] space-y-1">
              <div class="font-semibold text-slate-300 flex items-center gap-1.5">
                <span>ℹ️</span> <span>Modelos y Proveedores (Contrato Rector 1.3):</span>
              </div>
              <p>• <strong>OpenCode CLI</strong>: Ejecuta modelos API externos (<strong class="text-sky-300">DeepSeek (API directa)</strong> y <strong class="text-sky-300">DeepSeek (OpenRouter)</strong>).</p>
              <p>• <strong>Anthropic Claude & Google Gemini</strong>: Operan vía el harness <strong>Antigravity</strong> con capacidades OpenSpec.</p>
              <p>• <strong>OpenAI GPT</strong>: Opera vía el harness <strong>Codex</strong>.</p>
              <p>• <strong>DeepSeek Directo</strong>: Auditor de solo lectura (<code class="text-sky-300">CONTRACT_REVIEW</code> y <code class="text-sky-300">REVIEW</code>).</p>
            </div>

            <!-- Modal Error Feedback -->
            <div *ngIf="actionMsg() && !actionOk()" role="alert"
                 class="p-3 rounded-xl bg-red-500/15 border border-red-500/30 text-red-300 text-xs flex items-center justify-between gap-2">
              <div class="flex items-center gap-2">
                <span>⚠️</span>
                <span>{{ actionMsg() }}</span>
              </div>
              <button type="button" (click)="clearActionMsg()" class="text-red-400 hover:text-red-200 text-sm font-bold ml-2">✕</button>
            </div>
          </div>

          </div>

          <div class="shrink-0 px-5 sm:px-6 py-3.5 border-t border-slate-800/80 bg-slate-900/95 flex items-center justify-end gap-3">
            <button type="button" (click)="showEditModal = false"
                    class="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 font-semibold cursor-pointer">
              Cancelar
            </button>
            <button type="submit" [disabled]="isActionRunning() || !isFormValid(editProjectProfiles)"
                    class="px-4 py-2 rounded-xl bg-sky-500 hover:bg-sky-400 disabled:opacity-50 text-slate-950 font-bold cursor-pointer">
              {{ isActionRunning() ? 'Guardando…' : 'Guardar Cambios' }}
            </button>
          </div>
        </form>
      </div>
    </div>
  `
})
export class ProyectosComponent implements OnInit, OnDestroy {
  private router = inject(Router);
  private api = inject(ApiService);
  public refresh = inject(RefreshService);
  private providerChangesSub: Subscription | null = null;
  private catalogLoadSeq = 0;
  private createSelectionsTouched = false;

  readonly isActionRunning = signal<boolean>(false);
  readonly actionMsg = signal<string | null>(null);
  readonly actionOk = signal<boolean>(false);

  readonly gridTheme = minimeAgGridTheme;
  readonly defaultColDef = MINIME_AG_GRID_DEFAULT_COL_DEF;
  readonly localeText = MINIME_AG_GRID_LOCALE_ES;
  readonly getRowId = (params: GetRowIdParams<any>) => params.data.project_id;
  readonly columnDefs: ColDef<any>[] = [
    {
      headerName: 'Proyecto',
      colId: 'project_name',
      valueGetter: (p) => (p.data ? p.data.display_name || p.data.project_id : ''),
      filter: 'agTextColumnFilter',
      floatingFilter: true,
      flex: 1.4,
      cellClass: 'font-medium text-slate-200',
    },
    {
      headerName: 'Repositorio',
      colId: 'repository',
      valueGetter: (p) => p.data?.repository || p.data?.github_repo || 'No vinculado',
      filter: 'agTextColumnFilter',
      floatingFilter: true,
      flex: 1.5,
      cellClass: 'text-slate-300',
    },
    {
      headerName: 'Rama',
      colId: 'base_branch',
      valueGetter: (p) => p.data?.base_branch || 'main',
      filter: false,
      flex: 0.7,
      cellClass: 'text-slate-400',
    },
    {
      headerName: 'Estado',
      colId: 'operational_state',
      valueGetter: (p) => {
        const d = p.data;
        if (!d) return '';
        if (d.active_run) return 'En ejecución';
        if (d.deferred_transitions?.length) return 'Pausa pendiente';
        if (d.execution_policy?.effective_pause === true || d.status === 'PAUSED') return 'Pausado';
        return d.status || 'ACTIVE';
      },
      filter: 'agTextColumnFilter',
      floatingFilter: true,
      flex: 0.9,
      cellClassRules: {
        'text-emerald-400 font-semibold': (p) => p.value === 'ACTIVE' || p.value === 'En ejecución',
        'text-amber-400 font-semibold': (p) => p.value === 'Pausado' || p.value === 'Pausa pendiente' || p.value === 'PAUSED',
      },
    },
    {
      headerName: 'Activo',
      colId: 'is_active',
      filter: 'agTextColumnFilter',
      floatingFilter: true,
      filterValueGetter: (p) => (this.isProjectActive(p.data) ? 'Activo' : 'Pausado'),
      cellRenderer: ProjectActiveCellComponent,
      cellRendererParams: {
        isActive: (project: any) => this.isProjectActive(project),
        isBusy: () => this.isActionRunning(),
        onToggle: (project: any, event: Event) => void this.toggleProjectActive(project, event),
      },
      flex: 0.9,
    },
  ];

  isProjectActive(project: any): boolean {
    if (!project) return false;
    return project.status !== 'PAUSED' && project.execution_policy?.is_executor === true;
  }

  onRowClicked(event: RowClickedEvent<any>): void {
    if (event.data?.project_id) {
      this.openProjectDetail(event.data.project_id);
    }
  }

  async toggleProjectActive(project: any, event: Event): Promise<void> {
    event.stopPropagation();
    const targetEnabled = (event.target as HTMLInputElement).checked;
    this.isActionRunning.set(true);
    this.actionMsg.set(null);
    try {
      if (targetEnabled) {
        if (project.status === 'PAUSED') {
          const resumeRes = await this.api.post(
            `/api/v1/projects/${encodeURIComponent(project.project_id)}/resume`,
            {}
          );
          if (!resumeRes.ok) throw new Error(resumeRes.error || 'No se pudo reanudar el proyecto');
        }
        if (project.execution_policy?.is_executor !== true) {
          const partRes = await this.api.post(
            `/api/v1/projects/${encodeURIComponent(project.project_id)}/participation?enabled=true`,
            {}
          );
          if (!partRes.ok) throw new Error(partRes.error || 'No se pudo activar el proyecto');
        }
        this.actionOk.set(true);
        this.actionMsg.set(`Proyecto ${project.project_id} activado.`);
      } else {
        if (project.status !== 'PAUSED') {
          const pauseRes = await this.api.post(
            `/api/v1/projects/${encodeURIComponent(project.project_id)}/pause`,
            {}
          );
          if (!pauseRes.ok) throw new Error(pauseRes.error || 'No se pudo pausar el proyecto');
        }
        if (project.execution_policy?.is_executor === true) {
          const partRes = await this.api.post(
            `/api/v1/projects/${encodeURIComponent(project.project_id)}/participation?enabled=false`,
            {}
          );
          if (!partRes.ok) throw new Error(partRes.error || 'No se pudo desactivar el proyecto');
        }
        this.actionOk.set(true);
        this.actionMsg.set(`Proyecto ${project.project_id} pausado.`);
      }
      await this.refresh.refreshProjects();
    } catch (error: any) {
      (event.target as HTMLInputElement).checked = this.isProjectActive(project);
      this.actionOk.set(false);
      this.actionMsg.set(`Error: ${error.message || error}`);
      await this.refresh.refreshProjects();
    } finally {
      this.isActionRunning.set(false);
    }
  }

  createStages = [
    { key: 'connection', label: '1. Conexión GitHub & Grants', desc: 'Validación de acceso al repositorio y permisos (issues, contents, PRs)' },
    { key: 'repository', label: '2. Repositorio Gestionado', desc: 'Aprovisionamiento de clon base y binding duradero' },
    { key: 'skills', label: '3. Aprovisionamiento de Skills', desc: 'Instalación de capacidades canónicas (Codex, Antigravity, OpenCode)' },
    { key: 'readiness', label: '4. Verificación de Preparación', desc: 'Comprobación de workflows y legibilidad de archivos' },
  ];
  creationStep = signal<number>(0);

  isGitHubGrantError(msg: string | null): boolean {
    if (!msg) return false;
    const lower = msg.toLowerCase();
    return lower.includes('github app') || lower.includes('permisos') || lower.includes('all repositories') || lower.includes('grants');
  }

  showCreateModal = false;
  showEditModal = false;
  showDetailModal = false;
  private detailTrigger: HTMLElement | null = null;

  // Available models catalog for selection (loaded authoritatively from backend)
  availableModels: ModelOption[] = [];
  isCatalogLoading = signal(false);

  newProject: any = {
    project_id: '',
    display_name: '',
    repository: '',
    base_branch: 'main',
    deployment_preview_enabled: false,
    deployment_preview_check_name: 'e2e-staging',
  };

  private defaultNewProjectProfiles(): { thinking: string; execution: string; independent_review: string; fallback: string } {
    const profiles = {
      thinking: 'gpt-5.6-luna',
      execution: 'gpt-5.6-luna',
      independent_review: 'claude-sonnet-5-5-medium',
      fallback: 'gpt-5.5-mini',
    };
    if (this.availableModels.length > 0) {
      const hasModel = (id: string) =>
        this.availableModels.some(m => m.id === id || (m.variants && Object.values(m.variants).includes(id)));
      if (!hasModel(profiles.execution)) {
        profiles.execution = this.availableModels[0].id;
        if (!hasModel(profiles.thinking)) {
          profiles.thinking = profiles.execution;
        }
      }
      if (!hasModel(profiles.independent_review) || this.isReviewerConflict(profiles)) {
        const distinctReviewer = this.availableModels.find(
          m => this.reviewModelKey(m.id) !== this.reviewModelKey(profiles.execution)
            && this.reviewModelKey(m.id) !== this.reviewModelKey(profiles.thinking)
        );
        if (distinctReviewer) profiles.independent_review = distinctReviewer.id;
      }
      if (!hasModel(profiles.fallback) || this.isFallbackConflict(profiles)) {
        const distinctFallback = this.availableModels.find(
          m => this.reviewModelKey(m.id) !== this.reviewModelKey(profiles.execution)
        );
        if (distinctFallback) profiles.fallback = distinctFallback.id;
      }
    }
    return profiles;
  }

  newProjectProfiles = this.defaultNewProjectProfiles();

  newProjectEfforts = {
    thinking: 'medium',
    execution: 'medium',
    independent_review: 'medium',
    fallback: 'medium',
  };

  editProject: any = {
    project_id: '',
    display_name: '',
    base_branch: 'main',
    deployment_preview_enabled: false,
    deployment_preview_check_name: 'e2e-staging',
  };

  editProjectProfiles = {
    thinking: 'gpt-5.6-luna',
    execution: 'gpt-5.6-luna',
    independent_review: 'claude-sonnet-5-5-medium',
    fallback: 'gpt-5.6-luna',
  };

  editProjectEfforts = {
    thinking: 'medium',
    execution: 'medium',
    independent_review: 'medium',
    fallback: 'medium',
  };

  get modelGroups() {
    const groupsMap = new Map<string, typeof this.availableModels>();
    for (const m of this.availableModels) {
      if (!groupsMap.has(m.group)) {
        groupsMap.set(m.group, []);
      }
      groupsMap.get(m.group)!.push(m);
    }
    return Array.from(groupsMap.entries()).map(([name, models]) => ({ name, models }));
  }

  isGlobalPauseActive(): boolean {
    return this.refresh.projects().some(project => project.execution_policy?.global_pause === true);
  }

  isRotationEnabled(): boolean {
    return this.refresh.projects().some(project => project.execution_policy?.rotation_enabled === true);
  }

  async toggleRotation(event: Event): Promise<void> {
    const enabled = (event.target as HTMLInputElement).checked;
    this.isActionRunning.set(true);
    this.actionMsg.set(null);
    try {
      const res = await this.api.post(`/api/v1/system/rotation?enabled=${enabled}`, {});
      if (!res.ok) throw new Error(res.error || 'No se pudo cambiar la rotación');
      this.actionOk.set(true);
      this.actionMsg.set(enabled ? 'Rotación automática activada.' : 'Rotación automática desactivada.');
      await this.refresh.refreshProjects();
    } catch (error: any) {
      this.actionOk.set(false);
      this.actionMsg.set(`Error: ${error.message || error}`);
      await this.refresh.refreshProjects();
    } finally {
      this.isActionRunning.set(false);
    }
  }

  async ngOnInit(): Promise<void> {
    this.providerChangesSub = this.refresh.providerAdminChanges.subscribe(() => {
      void this.loadAgentsCatalog(true);
    });
    await Promise.all([
      this.loadAgentsCatalog(),
      this.refresh.projects().length === 0 ? this.refresh.refreshProjects() : Promise.resolve(),
    ]);
  }

  ngOnDestroy(): void {
    this.providerChangesSub?.unsubscribe();
    this.providerChangesSub = null;
  }

  formatModelEntry(modelKey: string, providerId: string, routes: Record<string, string>, efforts: string[]): {
    label: string;
    group: string;
    provider_id: string;
    harness_id: string;
    route?: string;
    effort: string;
  } {
    let effort = 'medium';
    if (modelKey.endsWith('-high') || (efforts.includes('high') && !efforts.includes('medium'))) {
      effort = 'high';
    } else if (modelKey.endsWith('-low')) {
      effort = 'low';
    } else if (efforts.includes('medium')) {
      effort = 'medium';
    } else if (efforts.length > 0) {
      effort = efforts[0];
    }

    const route = routes[modelKey] || '';

    if (providerId === 'opencode') {
      const isOpenRouter = route === 'openrouter' || modelKey.startsWith('openrouter/');
      const isDirectDeepseek = route === 'deepseek_direct' || modelKey.startsWith('deepseek/');
      const isNative = route === 'opencode_native' || modelKey.startsWith('opencode/');

      if (isOpenRouter) {
        let clean = modelKey.replace(/^openrouter\//, '').replace(/^~/, '');
        const parts = clean.split('/');
        let vendor = '';
        let model = clean;
        if (parts.length >= 2) {
          vendor = parts[0];
          model = parts.slice(1).join('/');
        }
        const cleanModel = model
          .replace(/-latest$/, '')
          .split(/[-_]/)
          .map(w => (/^\d+/i.test(w) || ['gpt', 'oss', 'glm', 'vl'].includes(w.toLowerCase()) ? w.toUpperCase() : w.charAt(0).toUpperCase() + w.slice(1)))
          .join(' ');
        const cleanVendor = vendor ? vendor.charAt(0).toUpperCase() + vendor.slice(1) : '';
        const displayLabel = cleanVendor ? `OpenRouter — ${cleanModel} (${cleanVendor})` : `OpenRouter — ${cleanModel}`;

        return {
          label: displayLabel,
          group: 'OpenRouter (vía OpenCode)',
          provider_id: 'openrouter',
          harness_id: 'opencode',
          route: 'openrouter',
          effort,
        };
      }

      if (isDirectDeepseek) {
        const cleanName = this.friendlyDeepseekName(modelKey);
        return {
          label: `DeepSeek — ${cleanName || 'V4 Pro'} (API directa vía OpenCode)`,
          group: 'DeepSeek — API directa (vía OpenCode)',
          provider_id: 'deepseek',
          harness_id: 'opencode',
          route: 'deepseek_direct',
          effort,
        };
      }

      if (isNative) {
        const cleanName = modelKey.replace(/^opencode\//, '');
        return {
          label: `OpenCode — ${cleanName} (Nativo)`,
          group: 'OpenCode Nativo',
          provider_id: 'opencode',
          harness_id: 'opencode',
          route: 'opencode_native',
          effort,
        };
      }

      return {
        label: `${modelKey} (OpenCode)`,
        group: 'OpenCode · Otros',
        provider_id: 'opencode',
        harness_id: 'opencode',
        route,
        effort,
      };
    }

    if (providerId === 'codex') {
      const sub = modelKey.replace(/^gpt-/, '').toUpperCase();
      return {
        label: `Codex — GPT-${sub}`,
        group: 'OpenAI GPT (vía Codex)',
        provider_id: 'codex',
        harness_id: 'codex',
        route: 'native',
        effort,
      };
    }

    if (providerId === 'antigravity') {
      let group = 'Antigravity';
      let label = `Antigravity — ${modelKey}`;
      if (modelKey.startsWith('claude')) {
        group = 'Anthropic Claude (vía Antigravity)';
        const sub = modelKey.replace(/^claude-/, '').replace(/-[a-z]+$/, '');
        label = `Antigravity — Claude ${sub.replace('-', '.').toUpperCase()}`;
      } else if (modelKey.startsWith('gemini')) {
        group = 'Google Gemini (vía Antigravity)';
        const sub = modelKey.replace(/^gemini-/, '').replace(/-[a-z]+$/, '');
        label = `Antigravity — Gemini ${sub.toUpperCase()}`;
      } else if (modelKey.includes('oss')) {
        group = 'Open Source (vía Antigravity)';
        label = `Antigravity — GPT-OSS 120B`;
      }
      return {
        label,
        group,
        provider_id: 'antigravity',
        harness_id: 'antigravity',
        route: 'native',
        effort,
      };
    }

    return {
      label: `${providerId} / ${modelKey}`,
      group: 'Otros',
      provider_id: providerId,
      harness_id: providerId,
      route,
      effort,
    };
  }

  async loadAgentsCatalog(preserveSelections: boolean = false): Promise<void> {
    const seq = ++this.catalogLoadSeq;
    try {
      this.isCatalogLoading.set(true);
      const res = await this.api.get<any>('/api/v1/catalogs/agents');
      if (seq !== this.catalogLoadSeq) {
        return;
      }
      if (res.ok && res.data?.agents) {
        const parsedMap = new Map<string, ModelOption>();
        for (const agent of res.data.agents) {
          const providerId = (agent.id || '').toLowerCase();
          const modelsObj = agent.models || {};
          const routes: Record<string, string> = agent.model_routes || {};
          for (const modelKey of Object.keys(modelsObj)) {
            const efforts: string[] = modelsObj[modelKey] || [];
            const entry = this.formatModelEntry(modelKey, providerId, routes, efforts);
            const dedupKey = `${providerId}:${entry.label}:${entry.group}`;

            if (parsedMap.has(dedupKey)) {
              const existing = parsedMap.get(dedupKey)!;
              if (existing.variants) {
                existing.variants[entry.effort] = modelKey;
              }
              if (entry.effort === 'medium') {
                existing.id = modelKey;
              }
            } else {
              const variants: Record<string, string> = { [entry.effort]: modelKey };
              parsedMap.set(dedupKey, {
                id: modelKey,
                agent: providerId,
                ...entry,
                variants,
              });
            }
          }
        }
        if (parsedMap.size > 0) {
          this.availableModels = Array.from(parsedMap.values()).sort(
            (a, b) => a.group.localeCompare(b.group) || a.label.localeCompare(b.label)
          );
          if (!preserveSelections && !this.createSelectionsTouched) {
            this.newProjectProfiles = this.defaultNewProjectProfiles();
          }
        }
      }
    } catch {
      // Keep existing models
    } finally {
      this.isCatalogLoading.set(false);
    }
  }

  private reviewModelKey(modelId: string): string {
    const entry = this.availableModels.find(
      m => m.id === modelId || Object.values(m.variants ?? {}).includes(modelId)
    );
    // Let the backend resolve cross-route aliases and enforce the authoritative rule.
    return (entry?.id ?? modelId).trim().toLowerCase()
      .replace(/^openrouter\//, '')
      .replace(/^~(?=[^/]+\/)/, '')
      .replace(/:(free|exact|nitro|extended|beta|floor|thinking)$/, '');
  }

  isReviewerConflict(profiles: { thinking: string; execution: string; independent_review: string }): boolean {
    const reviewer = this.reviewModelKey(profiles.independent_review);
    return !!reviewer && [profiles.thinking, profiles.execution]
      .some(author => this.reviewModelKey(author) === reviewer);
  }

  isFallbackConflict(profiles: { execution: string; fallback: string }): boolean {
    const fallback = this.reviewModelKey(profiles.fallback);
    return !!fallback && this.reviewModelKey(profiles.execution) === fallback;
  }

  friendlyDeepseekName(modelKey: string): string {
    // Derive a short human name from the last path segment, e.g.
    // deepseek/deepseek-v4-pro -> "V4 Pro", openrouter/deepseek/deepseek-v4-pro -> "V4 Pro".
    const segments = modelKey.split('/').filter(s => s && s !== 'deepseek');
    const last = segments[segments.length - 1] || modelKey;
    const cleaned = last.replace(/^deepseek-/, '').replace(/-latest$/, '').replace(/-/g, ' ');
    return cleaned.split(' ').filter(Boolean).map(w => w[0].toUpperCase() + w.slice(1)).join(' ');
  }

  getRoleModel(role: string): string {
    const proj = this.refresh.activeProject();
    if (!proj || !proj.agent_profiles) return 'Configuración por defecto';
    const profile = proj.agent_profiles[role];
    if (!profile) return 'No asignado';
    const found = this.availableModels.find(
      m => m.id === profile.model_id || (m.variants !== undefined && Object.values(m.variants).includes(profile.model_id))
    );
    const effort = profile.effort ? ` [${profile.effort.slice(0, 3)}]` : '';
    if (found) {
      return `${found.label}${effort}`;
    }
    // Legacy persisted ids: translate to the operator-friendly deepseek routes.
    const legacyRoutes: Record<string, string> = {
      'deepseek-chat': 'DeepSeek — API directa (vía OpenCode)',
      'deepseek-reasoner': 'DeepSeek R1 — API directa (vía OpenCode)',
      'deepseek/deepseek-chat': 'DeepSeek — OpenRouter (vía OpenCode)',
      'deepseek-flash': 'DeepSeek Flash — API directa (vía OpenCode)',
      'deepseek-v4-pro': 'DeepSeek V4 Pro — API directa (vía OpenCode)',
    };
    if (legacyRoutes[profile.model_id]) {
      return `${legacyRoutes[profile.model_id]}${effort}`;
    }
    return `${profile.agent_id} (${profile.model_id})${effort}`;
  }

  selectProject(projectId: string) {
    this.refresh.setSelectedProject(projectId);
  }

  openProjectDetail(projectId: string): void {
    this.detailTrigger = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    this.selectProject(projectId);
    this.showDetailModal = true;
    setTimeout(() => {
      const dialog = document.querySelector<HTMLElement>('[role="dialog"][aria-modal="true"]');
      dialog?.focus();
    });
  }

  closeProjectDetail(event?: Event): void {
    if (event) {
      event.stopPropagation();
    }
    this.showDetailModal = false;
    this.detailTrigger?.focus();
    this.detailTrigger = null;
  }

  @HostListener('document:keydown.escape')
  onEscapeKey(): void {
    if (this.showDetailModal) this.closeProjectDetail();
  }

  openBacklog() {
    void this.router.navigate(['/backlog']);
  }

  openCurrentWork() {
    const proj = this.refresh.activeProject();
    if (!proj) {
      void this.router.navigate(['/trabajo-actual']);
      return;
    }
    const allRuns = this.refresh.allRuns().length > 0 ? this.refresh.allRuns() : this.refresh.runs();
    const activeRun = allRuns.find(r => r.project_id === proj.project_id && r.is_active);
    const queryParams: Record<string, string> = { project: proj.project_id };
    if (activeRun?.run_id) {
      queryParams['run'] = activeRun.run_id;
    }
    void this.router.navigate(['/trabajo-actual'], { queryParams });
  }

  markCreateSelectionsTouched(): void {
    this.createSelectionsTouched = true;
  }

  openCreateModal() {
    this.creationStep.set(0);
    this.actionMsg.set(null);
    this.createSelectionsTouched = false;
    this.newProject = {
      project_id: '',
      display_name: '',
      repository: '',
      base_branch: 'main',
      deployment_preview_enabled: false,
      deployment_preview_check_name: 'e2e-staging',
    };
    this.newProjectProfiles = this.defaultNewProjectProfiles();
    this.newProjectEfforts = {
      thinking: 'medium',
      execution: 'medium',
      independent_review: 'medium',
      fallback: 'medium',
    };
    this.showCreateModal = true;
  }

  clearActionMsg(): void {
    this.actionMsg.set(null);
  }

  openEditModal() {
    this.actionMsg.set(null);
    const proj = this.refresh.activeProject();
    if (!proj) return;
    const preview = proj.deployment_preview || {};
    this.editProject = {
      project_id: proj.project_id,
      display_name: proj.display_name || proj.name || proj.project_id,
      base_branch: proj.base_branch || 'main',
      deployment_preview_enabled: preview.enabled === true,
      deployment_preview_check_name: preview.e2e_check_name || 'e2e-staging',
    };

    const profiles = proj.agent_profiles || {};
    this.editProjectProfiles = {
      thinking: profiles['thinking']?.model_id || 'gpt-5.6-luna',
      execution: profiles['execution']?.model_id || 'gpt-5.6-luna',
      independent_review: profiles['independent_review']?.model_id || 'claude-sonnet-5-5-medium',
      fallback: profiles['fallback']?.model_id || 'gpt-5.6-luna',
    };
    this.editProjectEfforts = {
      thinking: profiles['thinking']?.effort || 'medium',
      execution: profiles['execution']?.effort || 'medium',
      independent_review: profiles['independent_review']?.effort || 'medium',
      fallback: profiles['fallback']?.effort || 'medium',
    };
    this.showEditModal = true;
  }

  isFormValid(profiles: { thinking: string; execution: string; independent_review: string; fallback: string }): boolean {
    if (!profiles.thinking || !profiles.execution || !profiles.independent_review || !profiles.fallback) return false;
    for (const role of ['thinking', 'execution', 'independent_review', 'fallback'] as const) {
      const modelKey = profiles[role];
      const found = this.availableModels.find(
        m => m.id === modelKey || (m.variants !== undefined && Object.values(m.variants).includes(modelKey))
      );
      if (!found || !found.provider_id || !found.harness_id) return false;
    }
    return !this.isReviewerConflict(profiles) && !this.isFallbackConflict(profiles);
  }

  resolveAgentForModel(modelId: string): string {
    const found = this.availableModels.find(
      m => m.id === modelId || (m.variants !== undefined && Object.values(m.variants).includes(modelId))
    );
    if (found) return found.agent;
    const legacyRoutes: Record<string, string> = {
      'deepseek-chat': 'deepseek',
      'deepseek-reasoner': 'openrouter',
      'deepseek-flash': 'deepseek',
      'deepseek-v4-pro': 'deepseek',
    };
    return legacyRoutes[modelId] || '';
  }

  private buildProfile(role: string, modelId: string, effortVal?: string, isNew = false) {
    const proj = isNew ? null : this.refresh.activeProject();
    const existing = proj?.agent_profiles?.[role];
    const found = this.availableModels.find(
      m => m.id === modelId || (m.variants !== undefined && Object.values(m.variants).includes(modelId))
    );

    let effort = effortVal || 'medium';
    if (!effortVal) {
      if (modelId.endsWith('-high')) effort = 'high';
      else if (modelId.endsWith('-low')) effort = 'low';
      else if (modelId.endsWith('-medium')) effort = 'medium';
      else if (found?.effort) effort = found.effort;
      else if (existing?.effort) effort = existing.effort;
    }

    let targetModelId = modelId;
    if (found?.variants && found.variants[effort]) {
      targetModelId = found.variants[effort];
    } else if (found?.agent === 'antigravity') {
      const baseName = (found?.id || modelId).replace(/-(low|medium|high)$/, '');
      targetModelId = `${baseName}-${effort}`;
    }

    if (existing && existing.model_id === modelId && existing.effort === effort && existing.provider_id && existing.harness_id) {
      return existing;
    }
    if (existing && existing.model_id === targetModelId && existing.effort === effort && existing.provider_id && existing.harness_id) {
      return existing;
    }

    let agent_id = found?.agent;
    if (!agent_id) agent_id = this.resolveAgentForModel(targetModelId);

    let workflows: string[] = [];
    let skills: string[] = [];

    if (agent_id === 'antigravity') {
      if (role === 'independent_review') {
        workflows = ['/opsx-verify'];
      } else if (role === 'thinking') {
        workflows = ['/opsx-explore', '/opsx-propose'];
      } else {
        workflows = ['/opsx-apply', '/opsx-update'];
      }
      skills = [];
    } else if (agent_id) {
      if (role === 'independent_review') {
        workflows = ['$openspec-verify-change'];
        skills = ['openspec-verify-change'];
      } else if (role === 'thinking') {
        workflows = ['$openspec-explore', '$openspec-propose'];
        skills = ['openspec-explore', 'openspec-propose'];
      } else {
        workflows = ['$openspec-apply-change', '$openspec-update-change'];
        skills = ['openspec-apply-change', 'openspec-update-change'];
      }
    } else {
      // Unknown identifiers remain invalid; the backend validates the exact
      // canonical provider/harness/model identity before persistence.
      workflows = [];
      skills = [];
    }

    const provider_id =
      found?.provider_id ||
      (agent_id === 'opencode' && modelId.startsWith('openrouter/')
        ? 'openrouter'
        : agent_id === 'opencode' && modelId.startsWith('deepseek/')
        ? 'deepseek'
        : agent_id);
    const harness_id = found?.harness_id || agent_id;
    const route =
      found?.route ||
      (provider_id === 'openrouter'
        ? 'openrouter'
        : provider_id === 'deepseek'
        ? 'deepseek_direct'
        : undefined);

    return {
      agent_id,
      model_id: targetModelId,
      provider_id,
      harness_id,
      route,
      effort,
      workflows,
      skills,
    };
  }

  async submitCreateProject() {
    if (this.isReviewerConflict(this.newProjectProfiles)) {
      this.actionOk.set(false);
      this.actionMsg.set('Conflicto de Independencia: La revisión independiente debe usar un modelo distinto al de Thinking y Execution.');
      return;
    }
    if (this.isFallbackConflict(this.newProjectProfiles)) {
      this.actionOk.set(false);
      this.actionMsg.set('Conflicto de Respaldo: El modelo de Fallback debe ser distinto al de Execution.');
      return;
    }

    if (!this.isFormValid(this.newProjectProfiles)) {
      this.actionOk.set(false);
      this.actionMsg.set('Configuración incompleta: selecciona un modelo válido para cada rol.');
      return;
    }

    this.isActionRunning.set(true);
    this.actionMsg.set(null);
    this.creationStep.set(1);

    const payload = {
      project_id: this.newProject.project_id.trim(),
      display_name: this.newProject.display_name.trim(),
      project_type: 'BROWNFIELD',
      repository: this.newProject.repository.trim(),
      base_branch: this.newProject.base_branch.trim() || 'main',
      provider_connections: {
        tickets: { provider_id: 'github', repository_url: this.newProject.repository.trim(), auth_mode: 'environment_app', secret_reference: null },
        git_pr: { provider_id: 'github', repository_url: this.newProject.repository.trim(), auth_mode: 'environment_app', secret_reference: null },
      },
      agent_profiles: {
        thinking: this.buildProfile('thinking', this.newProjectProfiles.thinking, this.newProjectEfforts.thinking, true),
        execution: this.buildProfile('execution', this.newProjectProfiles.execution, this.newProjectEfforts.execution, true),
        independent_review: this.buildProfile('independent_review', this.newProjectProfiles.independent_review, this.newProjectEfforts.independent_review, true),
        fallback: this.buildProfile('fallback', this.newProjectProfiles.fallback, this.newProjectEfforts.fallback, true),
      },
      execution_policy: {
        max_review_rounds: 2,
        max_correction_attempts: 1,
        code_review_policy: 'risk_based',
      },
      deployment_preview: {
        enabled: this.newProject.deployment_preview_enabled === true,
        environment_name: 'staging',
        e2e_check_name: (this.newProject.deployment_preview_check_name || '').trim() || 'e2e-staging',
      },
    };

    try {
      const res = await this.api.post('/api/v1/projects', payload);
      if (res.ok) {
        this.actionOk.set(true);
        this.actionMsg.set(`Proyecto '${payload.project_id}' registrado exitosamente.`);
        this.showCreateModal = false;
        await this.refresh.refreshProjects();
        this.refresh.setSelectedProject(payload.project_id);
      } else {
        this.actionOk.set(false);
        this.actionMsg.set(`Error al registrar proyecto: ${res.error || 'Verifica los datos'}`);
      }
    } catch (e: any) {
      this.actionOk.set(false);
      this.actionMsg.set(`Error de conexión: ${e.message || e}`);
    } finally {
      this.isActionRunning.set(false);
    }
  }

  async submitEditProject() {
    if (this.isReviewerConflict(this.editProjectProfiles)) {
      this.actionOk.set(false);
      this.actionMsg.set('Conflicto de Independencia: La revisión independiente debe usar un modelo distinto al de Thinking y Execution.');
      return;
    }
    if (this.isFallbackConflict(this.editProjectProfiles)) {
      this.actionOk.set(false);
      this.actionMsg.set('Conflicto de Respaldo: El modelo de Fallback debe ser distinto al de Execution.');
      return;
    }

    if (!this.isFormValid(this.editProjectProfiles)) {
      this.actionOk.set(false);
      this.actionMsg.set('Configuración incompleta: selecciona un modelo válido para cada rol.');
      return;
    }

    this.isActionRunning.set(true);
    this.actionMsg.set(null);

    const proj = this.refresh.activeProject();
    if (!proj) return;

    const payload = {
      display_name: this.editProject.display_name.trim(),
      base_branch: this.editProject.base_branch.trim() || 'main',
      agent_profiles: {
        thinking: this.buildProfile('thinking', this.editProjectProfiles.thinking, this.editProjectEfforts.thinking),
        execution: this.buildProfile('execution', this.editProjectProfiles.execution, this.editProjectEfforts.execution),
        independent_review: this.buildProfile('independent_review', this.editProjectProfiles.independent_review, this.editProjectEfforts.independent_review),
        fallback: this.buildProfile('fallback', this.editProjectProfiles.fallback, this.editProjectEfforts.fallback),
      },
      deployment_preview: {
        enabled: this.editProject.deployment_preview_enabled === true,
        environment_name: 'staging',
        e2e_check_name: (this.editProject.deployment_preview_check_name || '').trim() || 'e2e-staging',
      },
    };

    try {
      const res = await this.api.patch(`/api/v1/projects/${encodeURIComponent(proj.project_id)}`, payload);
      if (res.ok) {
        this.actionOk.set(true);
        this.actionMsg.set(`Proyecto '${proj.project_id}' actualizado con nuevos modelos y ajustes.`);
        this.showEditModal = false;
        await this.refresh.refreshProjects();
      } else {
        this.actionOk.set(false);
        this.actionMsg.set(`Error al actualizar proyecto: ${res.error || 'Verifica los parámetros'}`);
      }
    } catch (e: any) {
      this.actionOk.set(false);
      this.actionMsg.set(`Error de conexión: ${e.message || e}`);
    } finally {
      this.isActionRunning.set(false);
    }
  }

  async toggleProjectPause() {
    const proj = this.refresh.activeProject();
    if (!proj) return;

    this.isActionRunning.set(true);
    this.actionMsg.set(null);

    const isCurrentlyPaused = proj.status === 'PAUSED';
    const endpoint = isCurrentlyPaused
      ? `/api/v1/projects/${encodeURIComponent(proj.project_id)}/resume`
      : `/api/v1/projects/${encodeURIComponent(proj.project_id)}/pause`;

    try {
      const res = await this.api.post(endpoint, {});
      if (res.ok) {
        this.actionOk.set(true);
        this.actionMsg.set(isCurrentlyPaused ? `Proyecto ${proj.project_id} reanudado.` : `Proyecto ${proj.project_id} pausado.`);
        this.refresh.projects.update(list =>
          list.map(p => p.project_id === proj.project_id ? {
            ...p,
            status: isCurrentlyPaused ? 'ACTIVE' : 'PAUSED',
            execution_policy: { ...(p.execution_policy || {}), effective_pause: !isCurrentlyPaused }
          } : p)
        );
        await this.refresh.refreshProjects();
      } else {
        this.actionOk.set(false);
        this.actionMsg.set(`Error: ${res.error || 'No se pudo cambiar el estado del proyecto'}`);
      }
    } catch (e: any) {
      this.actionOk.set(false);
      this.actionMsg.set(`Error de conexión: ${e.message || e}`);
    } finally {
      this.isActionRunning.set(false);
    }
  }

  async verifyConnections() {
    const proj = this.refresh.activeProject();
    if (!proj) return;

    this.isActionRunning.set(true);
    this.actionMsg.set(null);

    try {
      const res = await this.api.post(`/api/v1/projects/${encodeURIComponent(proj.project_id)}/connections/verify`, {});
      if (res.ok) {
        this.actionOk.set(true);
        this.actionMsg.set(`Conexiones verificadas correctamente para ${proj.project_id}.`);
      } else {
        this.actionOk.set(false);
        this.actionMsg.set(`Fallo en verificación: ${res.error || 'Error'}`);
      }
    } catch (e: any) {
      this.actionOk.set(false);
      this.actionMsg.set(`Error de conexión: ${e.message || e}`);
    } finally {
      this.isActionRunning.set(false);
    }
  }
}
