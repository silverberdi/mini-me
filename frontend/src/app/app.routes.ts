import { Routes } from '@angular/router';
import { DashboardComponent } from './features/dashboard/dashboard.component';
import { TrabajoActualComponent } from './features/trabajo-actual/trabajo-actual.component';
import { ProyectosComponent } from './features/proyectos/proyectos.component';
import { BacklogComponent } from './features/backlog/backlog.component';
import { AdminModelsComponent } from './features/admin-models/admin-models.component';
import { MejoraContinuaComponent } from './features/mejora-continua/mejora-continua.component';
import { McpConnectionsComponent } from './features/mcp-connections/mcp-connections.component';

export const routes: Routes = [
  { path: '', redirectTo: 'dashboard', pathMatch: 'full' },
  { path: 'dashboard', component: DashboardComponent },
  {
    path: 'trabajo',
    loadComponent: () => import('./features/trabajo/trabajo.component').then((m) => m.TrabajoComponent),
  },
  { path: 'trabajo-actual', component: TrabajoActualComponent },
  { path: 'proyectos', component: ProyectosComponent },
  { path: 'administracion/modelos-proveedores', component: AdminModelsComponent },
  { path: 'mejora-continua', component: MejoraContinuaComponent },
  { path: 'conexiones-mcp', component: McpConnectionsComponent },
  { path: 'backlog', component: BacklogComponent },
  { path: '**', redirectTo: 'dashboard' }
];
