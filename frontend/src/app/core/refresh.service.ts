import { Injectable, signal, computed, OnDestroy } from "@angular/core";
import { ApiService } from "./api.service";
import { DashboardCost, Project, OrchestrationRun, RequestItem, QuotaObservation, TemporalTelemetryProjection } from "./models";

const SELECTED_PROJECT_STORAGE_KEY = 'minime_selected_project_id';

@Injectable({
  providedIn: "root"
})
export class RefreshService implements OnDestroy {
  private abortController: AbortController | null = null;
  private generation = 0;
  private started = false;
  private lastDashboardFetchTime = 0;
  private readonly DASHBOARD_CACHE_TTL_MS = 300_000; // 5 minutes amortized cache

  private static getStoredProjectId(): string | null {
    if (typeof localStorage !== 'undefined') {
      try {
        return localStorage.getItem(SELECTED_PROJECT_STORAGE_KEY);
      } catch {
        return null;
      }
    }
    return null;
  }

  // Signals for state
  readonly isConnected = signal<boolean>(true);
  readonly isRefreshing = signal<boolean>(false);
  readonly lastUpdated = signal<Date | null>(null);
  readonly stale = signal<boolean>(false);

  readonly selectedProjectId = signal<string | null>(RefreshService.getStoredProjectId());
  readonly projects = signal<Project[]>([]);
  readonly runs = signal<OrchestrationRun[]>([]);
  readonly allRuns = signal<OrchestrationRun[]>([]);
  readonly requests = signal<RequestItem[]>([]);
  readonly allRequests = signal<RequestItem[]>([]);
  readonly closedRequests = signal<RequestItem[]>([]);
  readonly projectProgressMap = signal<Record<string, { open: number; closed: number; total: number; percent: number }>>({});
  readonly projectRequestsById = signal<Record<string, RequestItem[]>>({});
  readonly quotas = signal<QuotaObservation[]>([]);
  readonly cost = signal<DashboardCost>({ status: 'no_data', providers: [], series: [] });
  readonly temporalTelemetry = signal<Record<string, TemporalTelemetryProjection>>({});
  readonly telemetryWindowDays = signal<7 | 14 | 30 | 90>(30);
  readonly syncState = signal<'idle' | 'syncing' | 'error'>('idle');
  readonly updateCheckRequested = signal<number>(0);
  private events: EventSource | null = null;

  // Computed
  readonly activeProject = computed(() => {
    const list = this.projects();
    const selected = this.selectedProjectId();
    if (selected) {
      const found = list.find(p => p.project_id === selected);
      if (found) return found;
    }
    return list.find(p => p.status === "ACTIVE") || list[0] || ({ project_id: '', name: '', status: 'ACTIVE', local_path: '', github_repo: '' } as Project);
  });

  readonly humanRequiredRun = computed(() => {
    return this.runs().find(r => r.is_active && (r.status === "HUMAN_REQUIRED" || (r as any).human_gate === "HUMAN_REQUIRED" || !!r.metadata?.['human_payload'] || !!(r as any).stop_details?.['human_payload'])) || null;
  });

  readonly projectProgressPercent = computed(() => {
    const closed = this.closedRequests().length;
    const open = this.requests().length;
    const total = closed + open;
    return total === 0 ? 0 : Math.round((closed / total) * 100);
  });

  readonly projectProgressSublabel = computed(() => {
    const closed = this.closedRequests().length;
    const open = this.requests().length;
    const total = closed + open;
    return total === 0 ? '0 solicitudes' : `${closed} de ${total} cerradas`;
  });

  constructor(private api: ApiService) {
    window.addEventListener('online', this.onOnline);
    window.addEventListener('offline', this.onOffline);
  }

  start(): void {
    if (this.started) return;
    this.started = true;
    this.connectEvents();
  }

  setSelectedProject(projectId: string): void {
    if (typeof localStorage !== 'undefined') {
      try {
        localStorage.setItem(SELECTED_PROJECT_STORAGE_KEY, projectId);
      } catch {
        // Ignored in environments where localStorage is unavailable
      }
    }
    this.selectedProjectId.set(projectId);
    void this.read(true);
  }

  /**
   * Complete revalidation: used on app initialization, manual «Refrescar» button,
   * or when switching active projects.
   */
  async read(force = false): Promise<void> {
    this.abortController?.abort();
    this.abortController = new AbortController();
    const signal = this.abortController.signal;
    const currentGen = ++this.generation;

    this.isRefreshing.set(true);
    this.syncState.set('syncing');
    const activeId = this.activeProject()?.project_id || this.selectedProjectId();
    const query = activeId ? `?project_id=${encodeURIComponent(activeId)}` : "";
    const dashboardQuery = activeId
      ? `?project_id=${encodeURIComponent(activeId)}&window_days=${this.telemetryWindowDays()}`
      : `?window_days=${this.telemetryWindowDays()}`;

    const now = Date.now();
    const shouldFetchDashboard = force || (now - this.lastDashboardFetchTime >= this.DASHBOARD_CACHE_TTL_MS);

    try {
      const [projRes, runsRes, allRunsRes, reqsRes, dashboardRes, quotaRes] = await Promise.all([
        this.api.get<Project[]>("/api/v1/projects", { signal }),
        this.api.get<OrchestrationRun[]>(`/api/v1/orchestration/runs${query}`, { signal }),
        query ? this.api.get<OrchestrationRun[]>(`/api/v1/orchestration/runs`, { signal }) : Promise.resolve(null),
        activeId ? this.api.get<RequestItem[]>(`/api/v1/projects/${encodeURIComponent(activeId)}/requests`, { signal }) : Promise.resolve(null),
        shouldFetchDashboard
          ? this.api.get<{ cost: DashboardCost; temporal_telemetry?: Record<string, TemporalTelemetryProjection> }>(`/api/v1/dashboard/overview${dashboardQuery}`, { signal })
          : Promise.resolve(null),
        this.api.get<{ providers: QuotaObservation[] }>("/api/v1/providers/quotas", { signal }),
      ]);

      if (currentGen !== this.generation || projRes.aborted || runsRes.aborted) {
        return;
      }

      const browserOffline = typeof navigator !== 'undefined' && !navigator.onLine;
      const coreOffline = Boolean(projRes.offline && runsRes.offline);

      if (browserOffline || coreOffline) {
        this.isConnected.set(false);
        this.stale.set(this.lastUpdated() !== null);
      } else if (projRes.ok || runsRes.ok) {
        this.isConnected.set(true);
        this.stale.set(false);
      }

      if (projRes.ok && Array.isArray(projRes.data)) {
        const nextList = projRes.data;
        const current = this.projects();
        const changed =
          current.length !== nextList.length ||
          current.some((p, i) => {
            const next = nextList[i];
            return !next || p.project_id !== next.project_id || p.status !== next.status;
          });
        if (changed) {
          this.projects.set(nextList);
        }
      }

      if (runsRes.ok && Array.isArray(runsRes.data)) {
        this.runs.set(runsRes.data);
        if (!allRunsRes) {
          this.allRuns.set(runsRes.data);
        }
      }
      if (allRunsRes && allRunsRes.ok && Array.isArray(allRunsRes.data)) {
        this.allRuns.set(allRunsRes.data);
      }

      if (dashboardRes && dashboardRes.ok && dashboardRes.data?.cost) {
        this.cost.set(dashboardRes.data.cost);
        if (dashboardRes.data.temporal_telemetry) {
          this.temporalTelemetry.set(dashboardRes.data.temporal_telemetry);
        }
        this.lastDashboardFetchTime = now;
      }

      if (reqsRes && reqsRes.ok && reqsRes.data) {
        this.applyRequestsPayload(reqsRes.data);
        if (activeId) {
          this.recordProjectRequests(activeId, reqsRes.data);
        }
      }

      if (shouldFetchDashboard && projRes.ok && Array.isArray(projRes.data)) {
        const activeOthers = projRes.data.filter(
          p => (p.status || 'ACTIVE') === 'ACTIVE' && p.project_id !== activeId
        );
        if (activeOthers.length > 0) {
          void Promise.all(
            activeOthers.map(async (p) => {
              try {
                const res = await this.api.get<RequestItem[]>(
                  `/api/v1/projects/${encodeURIComponent(p.project_id)}/requests`,
                  { signal }
                );
                if (res.ok && res.data && currentGen === this.generation) {
                  this.recordProjectRequests(p.project_id, res.data);
                }
              } catch {
                // Best-effort per-project progress fetch
              }
            })
          );
        }
      }

      if (quotaRes.ok && quotaRes.data?.providers) {
        this.quotas.set(quotaRes.data.providers);
      }

      if (!projRes.offline || !runsRes.offline) {
        this.lastUpdated.set(new Date());
        this.syncState.set('idle');
      }
    } catch {
      this.syncState.set('error');
      if (typeof navigator !== 'undefined' && !navigator.onLine) {
        this.isConnected.set(false);
      }
    } finally {
      if (currentGen === this.generation) {
        this.isRefreshing.set(false);
      }
    }
  }

  /**
   * Targeted update for runs and requests in response to SSE events.
   * Does NOT touch `projects` or `cost`, keeping configuration views completely undisturbed.
   */
  async refreshRuns(): Promise<void> {
    const activeId = this.activeProject()?.project_id || this.selectedProjectId();
    const query = activeId ? `?project_id=${encodeURIComponent(activeId)}` : "";

    try {
      const [runsRes, allRunsRes] = await Promise.all([
        this.api.get<OrchestrationRun[]>(`/api/v1/orchestration/runs${query}`),
        query ? this.api.get<OrchestrationRun[]>(`/api/v1/orchestration/runs`) : Promise.resolve(null),
      ]);
      if (!runsRes.ok || !Array.isArray(runsRes.data)) {
        this.stale.set(true);
        return;
      }
      this.runs.set(runsRes.data);
      const effectiveAllRuns = (allRunsRes && allRunsRes.ok && Array.isArray(allRunsRes.data))
        ? allRunsRes.data
        : runsRes.data;
      this.allRuns.set(effectiveAllRuns);
      this.lastUpdated.set(new Date());
      this.isConnected.set(true);
      this.stale.set(false);

      const targetProjectIds = new Set<string>();
      if (activeId) targetProjectIds.add(activeId);
      const currentActiveRun = effectiveAllRuns.find(r => r.is_active);
      if (currentActiveRun?.project_id) targetProjectIds.add(currentActiveRun.project_id);

      await Promise.all(
        Array.from(targetProjectIds).map(async (pid) => {
          const reqsRes = await this.api.get<RequestItem[]>(
            `/api/v1/projects/${encodeURIComponent(pid)}/requests`
          );
          if (reqsRes.ok && reqsRes.data) {
            this.recordProjectRequests(pid, reqsRes.data);
            if (pid === activeId) {
              this.applyRequestsPayload(reqsRes.data);
            }
          }
        })
      );
    } catch {
      // Background targeted refresh failure does not overwrite healthy state
    }
  }

  /**
   * Targeted update for projects list when a project lifecycle change event arrives.
   */
  async refreshProjects(): Promise<void> {
    try {
      const projRes = await this.api.get<Project[]>("/api/v1/projects");
      if (projRes.ok && Array.isArray(projRes.data)) {
        this.projects.set(projRes.data);
      }
      this.lastUpdated.set(new Date());
    } catch {
      // Ignored in background
    }
  }

  /**
   * Update the temporal telemetry projection window (e.g. 7, 14, 30, 90 days)
   * and fetch updated telemetry projections across all dimensions.
   */
  async setTelemetryWindowDays(days: 7 | 14 | 30 | 90): Promise<void> {
    this.telemetryWindowDays.set(days);
    try {
      const res = await this.api.get<Record<string, TemporalTelemetryProjection>>(
        `/api/v1/dashboard/telemetry?window_days=${days}`
      );
      if (res.ok && res.data) {
        this.temporalTelemetry.set(res.data);
      }
    } catch {
      // Best-effort fetch, preserve existing projection
    }
  }

  private applyRequestsPayload(payload: any): void {
    if (Array.isArray(payload)) {
      this.requests.set(payload);
      this.allRequests.set(payload);
    } else if (typeof payload === 'object') {
      const allRequests = Array.isArray(payload.all_requests) ? payload.all_requests : [];
      const eligibleRequests = Array.isArray(payload.eligible_requests)
        ? payload.eligible_requests
        : allRequests;
      this.requests.set(eligibleRequests);
      this.allRequests.set(allRequests.length > 0 ? allRequests : eligibleRequests);
      if (payload.closed_requests && Array.isArray(payload.closed_requests)) {
        this.closedRequests.set(payload.closed_requests);
      }
    }
  }

  private recordProjectRequests(projectId: string, payload: any): void {
    let open = 0;
    let closed = 0;
    let combined: RequestItem[] = [];

    if (Array.isArray(payload)) {
      open = payload.length;
      combined = payload;
    } else if (payload && typeof payload === 'object') {
      const allRequests: RequestItem[] = Array.isArray(payload.all_requests) ? payload.all_requests : [];
      const eligibleRequests: RequestItem[] = Array.isArray(payload.eligible_requests)
        ? payload.eligible_requests
        : allRequests;
      const closedRequests: RequestItem[] = Array.isArray(payload.closed_requests) ? payload.closed_requests : [];
      open = eligibleRequests.length;
      closed = closedRequests.length;
      combined = [...(allRequests.length > 0 ? allRequests : eligibleRequests), ...closedRequests];
    }

    const total = open + closed;
    const percent = total === 0 ? 0 : Math.round((closed / total) * 100);
    this.projectProgressMap.update(prev => ({
      ...prev,
      [projectId]: { open, closed, total, percent },
    }));
    this.projectRequestsById.update(prev => ({
      ...prev,
      [projectId]: combined,
    }));
  }

  stop(): void {
    this.abortController?.abort();
    this.events?.close();
    this.events = null;
  }

  private connectEvents(): void {
    if (typeof EventSource === 'undefined') return;
    this.events?.close();
    this.events = new EventSource('/api/v1/events');

    const handleRunEvent = () => void this.refreshRuns();
    const handleProjectEvent = () => void this.refreshProjects();
    let lastUpdateCheck = 0;
    const requestUpdateCheck = () => {
      const now = Date.now();
      if (now - lastUpdateCheck >= 30_000) {
        lastUpdateCheck = now;
        this.updateCheckRequested.update(n => n + 1);
      }
    };

    this.events.addEventListener('run.transition', handleRunEvent);
    this.events.addEventListener('run.resync', handleRunEvent);
    this.events.addEventListener('run.accepted', handleRunEvent);
    this.events.addEventListener('run.failed', handleRunEvent);
    this.events.addEventListener('run.gate_acknowledged', handleRunEvent);
    this.events.addEventListener('request.created', handleRunEvent);
    this.events.addEventListener('request.deactivated', handleRunEvent);
    this.events.addEventListener('request.reactivated', handleRunEvent);

    this.events.addEventListener('project.pause_changed', handleProjectEvent);

    this.events.addEventListener('app.version', (event: MessageEvent) => {
      try {
        const data = JSON.parse(event.data);
        if (data && typeof data === 'object') {
          requestUpdateCheck();
        }
      } catch {
        // Ignored
      }
    });

    this.events.addEventListener('quota.update', (event: MessageEvent) => {
      try {
        const data = JSON.parse(event.data);
        if (data.providers) this.quotas.set(data.providers);
      } catch {
        // Ignored
      }
    });

    this.events.onopen = () => {
      void this.refreshRuns().then(() => {
        if (this.events?.readyState === EventSource.OPEN) {
          this.isConnected.set(true);
          requestUpdateCheck();
        }
      });
    };

    this.events.onerror = () => {
      if (typeof navigator !== 'undefined' && !navigator.onLine) {
        this.isConnected.set(false);
        this.stale.set(this.lastUpdated() !== null);
      } else if (this.events?.readyState === EventSource.CLOSED) {
        // In online state, EventSource reconnects automatically or after this timeout;
        // do not oscillate isConnected to false on transient transport reconnects.
        setTimeout(() => {
          if (this.started) this.connectEvents();
        }, 3000);
      }
    };
  }

  private onOnline = () => {
    this.isConnected.set(true);
    void this.read();
  };

  private onOffline = () => {
    this.isConnected.set(false);
    this.stale.set(this.lastUpdated() !== null);
  };

  ngOnDestroy(): void {
    this.stop();
    window.removeEventListener('online', this.onOnline);
    window.removeEventListener('offline', this.onOffline);
  }
}
