import { Component, HostListener, OnDestroy, OnInit, effect } from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterModule, Router } from '@angular/router';
import { SwUpdate } from '@angular/service-worker';
import { AuthService } from './core/auth.service';
import { NoticesService } from './core/notices.service';
import { RefreshService } from './core/refresh.service';
import { VersionService } from './core/version.service';

export const PWA_UPDATE_CHECK_INTERVAL_MS = 60_000;
const DESKTOP_NAVIGATION_COLLAPSED_KEY = 'minime_desktop_navigation_collapsed';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [CommonModule, RouterModule],
  styles: [`
    .desktop-navigation-sidebar {
      height: calc(100vh - 4rem);
      height: calc(100dvh - 4rem);
    }
  `],
  template: `
    <div *ngIf="updateAvailable" class="flex flex-col gap-3 border-b border-sky-400/30 bg-sky-500/10 px-4 py-3 text-sky-100 sm:flex-row sm:items-center sm:justify-center" role="status" aria-live="polite">
      <span class="text-sm">Hay una nueva versión de mini me disponible.</span>
      <button type="button" (click)="loadAvailableUpdate()" class="inline-flex min-h-10 items-center justify-center rounded-lg bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 hover:bg-sky-400 focus:outline-none focus:ring-2 focus:ring-sky-200">
        Recargar
      </button>
    </div>

    <ng-container *ngIf="!auth.isLoaded()">
      <main class="min-h-screen bg-slate-900 text-slate-100 flex items-center justify-center p-6">
        <p class="text-sm text-slate-400" role="status" aria-live="polite">Comprobando sesión…</p>
      </main>
    </ng-container>

    <ng-container *ngIf="auth.isLoaded() && !auth.session().authenticated">
      <main class="min-h-screen bg-slate-900 text-slate-100 flex items-center justify-center p-6">
        <section class="w-full max-w-md rounded-2xl border border-slate-800 bg-slate-900/90 p-8 text-center shadow-2xl">
          <div class="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-sky-500/20 text-3xl">🤖</div>
          <h1 class="text-2xl font-bold text-white">Ingresar a mini me</h1>
          <p class="mt-2 text-sm text-slate-400">Tu sesión no está activa. Inicia sesión con la cuenta autorizada para continuar.</p>
          <a href="/api/v1/auth/google/login" role="button" (click)="beginLogin()"
             class="mt-6 inline-flex w-full items-center justify-center rounded-xl bg-sky-500 px-4 py-3 text-sm font-bold text-slate-950 transition-colors hover:bg-sky-400 focus:outline-none focus:ring-2 focus:ring-sky-300">
            Continuar con Google
          </a>
          <p class="mt-8 text-[11px] text-slate-600 font-mono">
            v{{ version.info()?.version || '—' }}<span *ngIf="version.info()?.commit_sha"> · {{ version.info()?.commit_sha?.slice(0, 7) }}</span>
          </p>
        </section>
      </main>
    </ng-container>

    <ng-container *ngIf="auth.isLoaded() && auth.session().authenticated">
    <!-- Top Global Header -->
    <header class="h-16 border-b border-slate-800 bg-slate-900/80 backdrop-blur-md sticky top-0 z-50 flex items-center justify-between px-4 sm:px-6">
      <div class="flex items-center gap-6">
        <a routerLink="/dashboard" class="flex items-center gap-2.5 text-white font-bold text-lg hover:text-sky-400 transition-colors">
          <span class="w-8 h-8 rounded-lg bg-sky-500/20 border border-sky-500/30 flex items-center justify-center text-lg">🤖</span>
          <span>mini me</span>
        </a>
      </div>

      <!-- Controls & Session -->
      <div class="flex items-center gap-2 sm:gap-3">
        <button type="button"
                (click)="toggleMobileNavigation()"
                [attr.aria-label]="mobileNavigationOpen ? 'Cerrar menú de navegación' : 'Abrir menú de navegación'"
                [attr.aria-expanded]="mobileNavigationOpen"
                aria-controls="mobile-navigation-drawer"
                class="inline-flex min-h-10 min-w-10 items-center justify-center rounded-lg border border-slate-700 bg-slate-800 p-2 text-slate-200 hover:bg-slate-700 focus:outline-none focus:ring-2 focus:ring-sky-300 sm:hidden"
                data-testid="mobile-navigation-toggle">
          <svg aria-hidden="true" class="h-5 w-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 6h16M4 12h16M4 18h16"></path>
          </svg>
        </button>

        <!-- Connection Status -->
        <span class="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium"
              [ngClass]="refresh.isConnected() ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20' : 'bg-rose-500/10 text-rose-400 border border-rose-500/20'">
          <span class="w-1.5 h-1.5 rounded-full" [ngClass]="refresh.isConnected() ? 'bg-emerald-400 animate-pulse' : 'bg-rose-400'"></span>
          {{ refresh.isConnected() ? 'Conectado' : 'Sin conexión' }}
        </span>

        <!-- Operational Notices Bell Inbox Button -->
        <button type="button"
                (click)="toggleNoticesInbox()"
                [attr.aria-expanded]="showNoticesInbox"
                aria-label="Bandeja de avisos"
                data-testid="notices-bell-button"
                class="p-2 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-300 transition-colors relative cursor-pointer">
          <span class="text-sm" aria-hidden="true">🔔</span>
          <span *ngIf="notices.unreadCount() > 0"
                data-testid="notices-unread-badge"
                class="absolute -top-1 -right-1 min-w-[1.15rem] h-[1.15rem] px-1 rounded-full bg-rose-500 text-white text-[10px] font-bold flex items-center justify-center">
            {{ notices.unreadCount() }}
          </span>
        </button>

        <!-- Logout Button -->
        <button (click)="auth.logout()"
                class="px-3 py-1.5 text-xs font-semibold rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-300 transition-colors">
          Salir
        </button>
      </div>
    </header>

    <!-- Operational Notices Inbox Drawer / Modal -->
    <div *ngIf="showNoticesInbox"
         data-testid="notices-inbox-panel"
         class="fixed inset-0 z-50 flex items-start justify-end p-4 pt-20 bg-slate-950/60 backdrop-blur-[1px]">
      <div role="dialog" aria-modal="true" aria-labelledby="notices-inbox-heading"
           class="bg-slate-900 border border-slate-800 rounded-2xl max-w-md w-full p-5 shadow-2xl relative max-h-[80vh] flex flex-col">
        <div class="flex items-center justify-between gap-3 pb-3 border-b border-slate-800">
          <div>
            <h3 id="notices-inbox-heading" class="font-bold text-white text-base">Avisos operativos</h3>
            <p class="text-xs text-slate-400">
              {{ notices.unreadCount() > 0 ? notices.unreadCount() + ' sin leer' : 'Todo al día' }}
            </p>
          </div>
          <div class="flex items-center gap-2">
            <button *ngIf="notices.unreadCount() > 0"
                    type="button"
                    (click)="notices.markAllRead()"
                    data-testid="notices-mark-all-read"
                    class="rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs font-medium text-slate-200 hover:bg-slate-700 cursor-pointer">
              Marcar todo leído
            </button>
            <button type="button"
                    (click)="showNoticesInbox = false"
                    aria-label="Cerrar bandeja de avisos"
                    class="text-slate-400 hover:text-white text-lg px-1 cursor-pointer">✕</button>
          </div>
        </div>

        <p *ngIf="notices.errorMessage()" role="alert" class="mt-3 rounded-lg border border-rose-500/30 bg-rose-500/10 p-2.5 text-xs text-rose-200">
          {{ notices.errorMessage() }}
        </p>

        <div class="mt-3 space-y-2.5 flex-1" style="overflow-y: auto">
          <div *ngIf="notices.isLoading()" class="py-6 text-center text-xs text-slate-400">
            Cargando avisos…
          </div>

          <div *ngIf="!notices.isLoading() && notices.items().length === 0"
               data-testid="notices-empty-state"
               class="py-8 text-center space-y-1.5">
            <p class="text-sm font-medium text-slate-300">No hay avisos operativos</p>
            <p class="text-xs text-slate-400">Cuando ocurra un evento relevante aparecerá aquí sin pausar la cola.</p>
          </div>

          <article *ngFor="let item of notices.items()"
                   [attr.data-testid]="'notice-item-' + item.id"
                   [ngClass]="item.is_read ? 'border-slate-800 bg-slate-900/60 opacity-80' : 'border-amber-500/40 bg-slate-800/70'"
                   class="rounded-xl border p-3.5 space-y-2">
            <div class="flex items-start justify-between gap-2">
              <div class="flex items-center gap-2 min-w-0">
                <span *ngIf="!item.is_read"
                      data-testid="notice-unread-dot"
                      class="w-2 h-2 rounded-full bg-amber-400 shrink-0"
                      title="No leído"></span>
                <h4 class="text-xs font-semibold text-white truncate">{{ item.title }}</h4>
              </div>
              <span class="rounded-full bg-rose-500/15 border border-rose-500/30 px-2 py-0.5 text-[10px] font-semibold text-rose-300 shrink-0">
                {{ item.status }}
              </span>
            </div>

            <p class="text-xs text-slate-300 leading-relaxed">{{ item.message }}</p>

            <dl class="grid grid-cols-2 gap-x-3 gap-y-1 text-[11px] text-slate-400">
              <div><dt class="inline text-slate-500">Proyecto:</dt> <dd class="inline text-slate-200">{{ item.project_id }}</dd></div>
              <div *ngIf="item.issue_number"><dt class="inline text-slate-500">Issue:</dt> <dd class="inline text-slate-200">#{{ item.issue_number }}</dd></div>
              <div *ngIf="!item.issue_number && item.run_id"><dt class="inline text-slate-500">Run:</dt> <dd class="inline font-mono text-slate-200">{{ item.run_id }}</dd></div>
              <div *ngIf="item.candidate_version"><dt class="inline text-slate-500">Candidata:</dt> <dd class="inline font-mono text-slate-200">{{ item.candidate_version }}</dd></div>
              <div *ngIf="item.published_version"><dt class="inline text-slate-500">Publicada:</dt> <dd class="inline font-mono text-slate-200">{{ item.published_version }}</dd></div>
              <div *ngIf="item.created_at" class="col-span-2"><dt class="inline text-slate-500">Fecha:</dt> <dd class="inline">{{ item.created_at | date:'dd/MM/yyyy HH:mm' }}</dd></div>
            </dl>

            <div class="flex items-center justify-between pt-1">
              <a *ngIf="item.failure_url"
                 [href]="item.failure_url"
                 target="_blank"
                 rel="noopener noreferrer"
                 class="text-xs font-medium text-sky-400 hover:text-sky-300 underline">
                Ver fallo
              </a>
              <span *ngIf="!item.failure_url"></span>

              <button *ngIf="!item.is_read"
                      type="button"
                      (click)="notices.markRead(item.id)"
                      data-testid="notice-mark-read"
                      class="rounded-lg border border-slate-600 bg-slate-800 px-2.5 py-1 text-[11px] font-semibold text-slate-200 hover:bg-slate-700 cursor-pointer">
                Marcar como leído
              </button>
              <span *ngIf="item.is_read" class="text-[11px] text-slate-500">Leído</span>
            </div>
          </article>
        </div>

        <div class="mt-3 pt-3 border-t border-slate-800 flex items-center justify-between text-[11px] text-slate-400">
          <span>Preferencias de envío externo</span>
          <a routerLink="/administracion/modelos-proveedores"
             (click)="showNoticesInbox = false"
             class="text-sky-400 hover:text-sky-300 font-medium">
            Administración → Notificaciones
          </a>
        </div>
      </div>
    </div>

    <!-- Offline Banner -->
    <div *ngIf="!refresh.isConnected()" class="bg-rose-500/20 border-b border-rose-500/30 text-rose-200 text-xs py-2 px-4 text-center" role="status" aria-live="polite">
      Sin conexión con el servidor mini me. Las observaciones retenidas están obsoletas desde {{ refresh.lastUpdated() | date:'HH:mm:ss' }}; no se permiten mutaciones ni se encolan acciones.
    </div>

    <!-- Main Navigation & Content Layout -->
    <div class="flex min-h-[calc(100vh-4rem)]">
      <!-- Sidebar Navigation -->
      <aside id="desktop-navigation-sidebar" data-testid="desktop-navigation-sidebar"
             class="desktop-navigation-sidebar sticky top-16 self-start hidden sm:flex shrink-0 flex-col border-r border-slate-800 bg-slate-900/50"
             [ngClass]="desktopNavigationCollapsed ? 'w-16 p-2' : 'w-64 p-4'">
        <div class="flex shrink-0 mb-3" [ngClass]="desktopNavigationCollapsed ? 'justify-center' : 'justify-end'">
          <button type="button" (click)="toggleDesktopNavigation()"
                  [attr.aria-label]="desktopNavigationCollapsed ? 'Expandir menú lateral' : 'Colapsar menú lateral'"
                  [attr.title]="desktopNavigationCollapsed ? 'Expandir menú lateral' : 'Colapsar menú lateral'"
                  [attr.aria-expanded]="!desktopNavigationCollapsed"
                  aria-controls="desktop-navigation-content"
                  data-testid="desktop-navigation-toggle"
                  class="inline-flex h-10 w-10 items-center justify-center rounded-lg border border-slate-700 text-slate-400 hover:text-white hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400">
            <svg aria-hidden="true" class="w-4 h-4" [class.rotate-180]="desktopNavigationCollapsed" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 19l-7-7 7-7"/>
            </svg>
          </button>
        </div>
        <div id="desktop-navigation-content" data-testid="desktop-navigation-content"
             class="min-h-0 flex-1 overflow-y-auto [scrollbar-width:thin]">
          <ng-container *ngTemplateOutlet="globalNavigation; context: { compact: desktopNavigationCollapsed }"></ng-container>
        </div>
        <div *ngIf="!desktopNavigationCollapsed" data-testid="desktop-navigation-version"
             class="shrink-0 mt-3 p-3 bg-slate-800/40 border border-slate-700/40 rounded-xl text-xs text-slate-400 space-y-1">
          <div class="font-medium text-slate-300">v{{ version.info()?.version || '—' }}</div>
          <div class="text-[11px] text-slate-500 font-mono">{{ version.info()?.commit_sha?.slice(0, 7) || '' }}</div>
        </div>
      </aside>

      <!-- Mobile Navigation Drawer -->
      <div *ngIf="mobileNavigationOpen" class="fixed inset-x-0 bottom-0 top-16 z-40 sm:hidden" data-testid="mobile-navigation-layer">
        <button type="button"
                (click)="closeMobileNavigation()"
                aria-label="Cerrar menú de navegación"
                class="absolute inset-0 h-full w-full bg-slate-950/70 backdrop-blur-[1px]"
                data-testid="mobile-navigation-backdrop"></button>
        <aside id="mobile-navigation-drawer" class="relative z-10 h-full w-72 max-w-full overflow-y-auto border-r border-slate-800 bg-slate-900 p-4 shadow-2xl" aria-label="Menú de navegación móvil">
          <ng-container *ngTemplateOutlet="globalNavigation"></ng-container>
        </aside>
      </div>

      <ng-template #globalNavigation let-compact="compact">
        <nav class="space-y-1.5" aria-label="Navegación principal">
          <a routerLink="/dashboard" routerLinkActive="bg-sky-500/10 text-sky-400 border-sky-500/30"
             (click)="closeMobileNavigation()"
             class="group relative flex items-center py-2.5 rounded-xl text-sm font-medium text-slate-400 hover:text-white hover:bg-slate-800/60 border border-transparent transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
             [ngClass]="compact ? 'justify-center px-0' : 'gap-3 px-3.5'">
            <svg aria-hidden="true" class="w-4 h-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M3 12l2-2m0 0l7-7 7 7M5 10v10a1 1 0 001 1h3m10-11l2 2m-2-2v10a1 1 0 01-1 1h-3m-6 0a1 1 0 001-1v-4a1 1 0 011-1h2a1 1 0 011 1v4a1 1 0 001 1m-6 0h6"/></svg>
            <span [ngClass]="compact ? 'pointer-events-none fixed left-[4.5rem] z-[60] rounded-md border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-white whitespace-nowrap opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100' : ''">Dashboard</span>
          </a>

          <a routerLink="/backlog" routerLinkActive="bg-sky-500/10 text-sky-400 border-sky-500/30"
             (click)="closeMobileNavigation()"
             class="group relative flex items-center py-2.5 rounded-xl text-sm font-medium text-slate-400 hover:text-white hover:bg-slate-800/60 border border-transparent transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
             [ngClass]="compact ? 'justify-center px-0' : 'gap-3 px-3.5'">
            <svg aria-hidden="true" class="w-4 h-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2"/></svg>
            <span [ngClass]="compact ? 'pointer-events-none fixed left-[4.5rem] z-[60] rounded-md border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-white whitespace-nowrap opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100' : ''">Backlog</span>
          </a>

          <a routerLink="/trabajo" routerLinkActive="bg-sky-500/10 text-sky-400 border-sky-500/30"
             (click)="closeMobileNavigation()"
             class="group relative flex items-center py-2.5 rounded-xl text-sm font-medium text-slate-400 hover:text-white hover:bg-slate-800/60 border border-transparent transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
             [ngClass]="compact ? 'justify-center px-0' : 'gap-3 px-3.5'">
            <svg aria-hidden="true" class="w-4 h-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 11H5m14 0a2 2 0 012 2v6a2 2 0 01-2 2H5a2 2 0 01-2-2v-6a2 2 0 012-2m14 0V9a2 2 0 00-2-2M5 11V9a2 2 0 012-2m0 0V5a2 2 0 012-2h6a2 2 0 012 2v2M7 7h10"/></svg>
            <span [ngClass]="compact ? 'pointer-events-none fixed left-[4.5rem] z-[60] rounded-md border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-white whitespace-nowrap opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100' : ''">Trabajo</span>
          </a>

          <a routerLink="/trabajo-actual" routerLinkActive="bg-sky-500/10 text-sky-400 border-sky-500/30"
             (click)="closeMobileNavigation()"
             class="group relative flex items-center py-2.5 rounded-xl text-sm font-medium text-slate-400 hover:text-white hover:bg-slate-800/60 border border-transparent transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
             [ngClass]="compact ? 'justify-center px-0' : 'gap-3 px-3.5'">
            <svg aria-hidden="true" class="w-4 h-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M13 10V3L4 14h7v7l9-11h-7z"/></svg>
            <span [ngClass]="compact ? 'pointer-events-none fixed left-[4.5rem] z-[60] rounded-md border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-white whitespace-nowrap opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100' : ''">Trabajo Actual</span>
          </a>
          <a routerLink="/mejora-continua" routerLinkActive="bg-sky-500/10 text-sky-400 border-sky-500/30"
             (click)="closeMobileNavigation()"
             class="group relative flex items-center py-2.5 rounded-xl text-sm font-medium text-slate-400 hover:text-white hover:bg-slate-800/60 border border-transparent transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
             [ngClass]="compact ? 'justify-center px-0' : 'gap-3 px-3.5'">
            <svg aria-hidden="true" class="w-4 h-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 3l1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2L12 3zm7 11l1.1 2.9L23 18l-2.9 1.1L19 22l-1.1-2.9L15 18l2.9-1.1L19 14z"/></svg>
            <span [ngClass]="compact ? 'pointer-events-none fixed left-[4.5rem] z-[60] rounded-md border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-white whitespace-nowrap opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100' : ''">Mejora Continua</span>
          </a>

          <a routerLink="/proyectos" routerLinkActive="bg-sky-500/10 text-sky-400 border-sky-500/30"
             (click)="closeMobileNavigation()"
             class="group relative flex items-center py-2.5 rounded-xl text-sm font-medium text-slate-400 hover:text-white hover:bg-slate-800/60 border border-transparent transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
             [ngClass]="compact ? 'justify-center px-0' : 'gap-3 px-3.5'">
            <svg aria-hidden="true" class="w-4 h-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M3 7v10a2 2 0 002 2h14a2 2 0 002-2V9a2 2 0 00-2-2h-6l-2-2H5a2 2 0 00-2 2z"/></svg>
            <span [ngClass]="compact ? 'pointer-events-none fixed left-[4.5rem] z-[60] rounded-md border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-white whitespace-nowrap opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100' : ''">Proyectos</span>
          </a>

          <a routerLink="/administracion/modelos-proveedores" routerLinkActive="bg-sky-500/10 text-sky-400 border-sky-500/30"
             (click)="closeMobileNavigation()"
             class="group relative flex items-center py-2.5 rounded-xl text-sm font-medium text-slate-400 hover:text-white hover:bg-slate-800/60 border border-transparent transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
             [ngClass]="compact ? 'justify-center px-0' : 'gap-3 px-3.5'">
            <svg aria-hidden="true" class="w-4 h-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z"/><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z"/></svg>
            <span [ngClass]="compact ? 'pointer-events-none fixed left-[4.5rem] z-[60] rounded-md border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-white whitespace-nowrap opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100' : ''">Administración</span>
          </a>
          <a routerLink="/conexiones-mcp" routerLinkActive="bg-sky-500/10 text-sky-400 border-sky-500/30"
             (click)="closeMobileNavigation()"
             class="group relative flex items-center py-2.5 rounded-xl text-sm font-medium text-slate-400 hover:text-white hover:bg-slate-800/60 border border-transparent transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
             [ngClass]="compact ? 'justify-center px-0' : 'gap-3 px-3.5'">
            <svg aria-hidden="true" class="w-4 h-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M11 4a2 2 0 114 0v1a1 1 0 001 1h3a1 1 0 011 1v3a1 1 0 01-1 1h-1a2 2 0 100 4h1a1 1 0 011 1v3a1 1 0 01-1 1h-3a1 1 0 01-1-1v-1a2 2 0 10-4 0v1a1 1 0 01-1 1H7a1 1 0 01-1-1v-3a1 1 0 00-1-1H4a2 2 0 110-4h1a1 1 0 001-1V7a1 1 0 011-1h3a1 1 0 001-1V4z"/></svg>
            <span [ngClass]="compact ? 'pointer-events-none fixed left-[4.5rem] z-[60] rounded-md border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-white whitespace-nowrap opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100' : ''">Conexiones MCP</span>
          </a>
        </nav>
      </ng-template>

      <!-- Main Content Area -->
      <main class="flex-1 min-w-0 overflow-x-clip p-4 sm:p-6 lg:p-8 max-w-7xl mx-auto w-full">
        <router-outlet></router-outlet>
      </main>
    </div>
    </ng-container>
  `
})
export class AppComponent implements OnInit, OnDestroy {
  showNoticesInbox = false;
  updateAvailable = false;
  mobileNavigationOpen = false;
  desktopNavigationCollapsed = this.readDesktopNavigationPreference();
  private updateCheckTimer: ReturnType<typeof setInterval> | null = null;

  constructor(
    public auth: AuthService,
    public refresh: RefreshService,
    public notices: NoticesService,
    public version: VersionService,
    private swUpdate: SwUpdate,
    private router: Router
  ) {
    this.refresh.noticesChanges.subscribe(() => void this.notices.load());
    effect(() => {
      const trigger = this.refresh.updateCheckRequested();
      if (trigger > 0 && this.swUpdate.isEnabled) {
        void this.checkForUpdate();
      }
    });
  }

  async ngOnInit(): Promise<void> {
    if (this.swUpdate.isEnabled) {
      this.swUpdate.versionUpdates.subscribe((event) => {
        if (event.type === 'VERSION_READY') {
          this.updateAvailable = true;
        }
      });
      this.updateCheckTimer = setInterval(() => {
        void this.checkForUpdate();
      }, PWA_UPDATE_CHECK_INTERVAL_MS);
    }

    this.version.load();
    const isAuthed = await this.auth.checkSession();
    if (isAuthed) {
      this.refresh.start();
      await this.refresh.read();
      void this.notices.load();
    }
  }

  beginLogin(): void {
    window.location.assign('/api/v1/auth/google/login');
  }

  private readDesktopNavigationPreference(): boolean {
    try {
      return typeof localStorage !== 'undefined' &&
        localStorage.getItem(DESKTOP_NAVIGATION_COLLAPSED_KEY) === 'true';
    } catch {
      return false;
    }
  }

  toggleDesktopNavigation(): void {
    this.desktopNavigationCollapsed = !this.desktopNavigationCollapsed;
    try {
      localStorage.setItem(DESKTOP_NAVIGATION_COLLAPSED_KEY, String(this.desktopNavigationCollapsed));
    } catch {
      // The in-memory presentation choice remains usable when storage is unavailable.
    }
  }

  toggleMobileNavigation(): void {
    this.mobileNavigationOpen = !this.mobileNavigationOpen;
  }

  closeMobileNavigation(): void {
    this.mobileNavigationOpen = false;
  }

  ngOnDestroy(): void {
    if (this.updateCheckTimer !== null) {
      clearInterval(this.updateCheckTimer);
      this.updateCheckTimer = null;
    }
  }

  @HostListener('window:focus')
  onWindowFocus(): void {
    void this.checkForUpdate();
  }

  @HostListener('document:visibilitychange')
  onVisibilityChange(): void {
    if (typeof document !== 'undefined' && document.visibilityState === 'visible') {
      void this.checkForUpdate();
    }
  }

  @HostListener('document:keydown.escape')
  closeMobileNavigationOnEscape(): void {
    if (this.mobileNavigationOpen) {
      this.closeMobileNavigation();
    }
  }

  async checkForUpdate(): Promise<void> {
    if (!this.swUpdate.isEnabled) {
      return;
    }
    try {
      await this.swUpdate.checkForUpdate();
    } catch {
      // Gracefully ignored when offline or failed
    }
  }

  async loadAvailableUpdate(): Promise<void> {
    if (!this.updateAvailable || !this.swUpdate.isEnabled) {
      return;
    }

    const activated = await this.swUpdate.activateUpdate();
    if (activated) {
      window.location.reload();
    }
  }

  toggleNoticesInbox(): void {
    this.showNoticesInbox = !this.showNoticesInbox;
    if (this.showNoticesInbox) {
      void this.notices.load();
    }
  }
}
