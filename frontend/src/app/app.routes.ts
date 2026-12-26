import { Routes } from '@angular/router';
import { DashboardComponent } from './features/dashboard/dashboard.component';
import { TrabajoActualComponent } from './features/trabajo-actual/trabajo-actual.component';
import { BacklogComponent } from './features/backlog/backlog.component';
import { McpConnectionsComponent } from './features/mcp-connections/mcp-connections.component';

export const routes: Routes = [
  { path: '', redirectTo: 'dashboard', pathMatch: 'full' },
  { path: 'dashboard', component: DashboardComponent },
  {
    path: 'trabajo',
    loadComponent: () => import('./features/trabajo/trabajo.component').then((m) => m.TrabajoComponent),
  },
  { path: 'trabajo-actual', component: TrabajoActualComponent },
  {
    path: 'proyectos',
    loadComponent: () => import('./features/proyectos/proyectos.component').then((m) => m.ProyectosComponent),
  },
  {
    path: 'administracion/modelos-proveedores',
    loadComponent: () =>
      import('./features/admin-models/admin-models.component').then((m) => m.AdminModelsComponent),
  },
  {
    path: 'mejora-continua',
    loadComponent: () =>
      import('./features/mejora-continua/mejora-continua.component').then((m) => m.MejoraContinuaComponent),
  },
  { path: 'conexiones-mcp', component: McpConnectionsComponent },
  { path: 'backlog', component: BacklogComponent },
  { path: '**', redirectTo: 'dashboard' }
];
