import { Injectable, signal, computed, OnDestroy } from "@angular/core";
import { ApiService } from "./api.service";
import { ApiResponse, ConfigurationComparisonProjection, DashboardCost, DashboardSettledCost, Project, OrchestrationRun, RequestItem, QuotaObservation, StageBottleneckProjection, TemporalTelemetryProjection } from "./models";
import { InFlightGetRegistry } from "./in-flight-get-registry";
import { Subject } from "rxjs";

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
  private readonly inFlightGets = new InFlightGetRegistry();

  private mergeMonotonic<T extends { updated_at?: string }>(
    current: T[], incoming: T[], identity: (value: T) => string,
  ): T[] {
    const merged = new Map(current.map(value => [identity(value), value]));
    for (const value of incoming) {
      const key = identity(value);
      const previous = merged.get(key);
      if (!previous) {
        merged.set(key, value);
      } else if (value.updated_at && (!previous.updated_at || value.updated_at >= previous.updated_at)) {
        merged.set(key, value);
      }
    }
    return Array.from(merged.values());
  }

  private getDeduplicated<T>(path: string, signal?: AbortSignal): Promise<ApiResponse<T>> {
    return this.inFlightGets.get(
      path,
      requestSignal => this.api.get<T>(path, { signal: requestSignal }),
      signal,
    );
  }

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
  readonly requestObservationState = signal<Record<string, 'unknown' | 'loading' | 'available' | 'error'>>({});
  readonly quotas = signal<QuotaObservation[]>([]);
  readonly budgetUsage = signal<Record<string, unknown> | null>(null);
  private readonly improvementFeedChanged = new Subject<void>();
  readonly improvementFeedChanges = this.improvementFeedChanged.asObservable();
  private readonly providerAdminChanged = new Subject<void>();
  readonly providerAdminChanges = this.providerAdminChanged.asObservable();
  private readonly mcpConnectionsChanged = new Subject<void>();
  readonly mcpConnectionsChanges = this.mcpConnectionsChanged.asObservable();
  private readonly noticesChanged = new Subject<void>();
  readonly noticesChanges = this.noticesChanged.asObservable();
  private readonly operatorNotificationsChanged = new Subject<void>();
  readonly operatorNotificationsChanges = this.operatorNotificationsChanged.asObservable();
  readonly cost = signal<DashboardCost>({ status: 'no_data', providers: [], series: [] });
  readonly settledCost = signal<DashboardSettledCost | null>(null);
  readonly temporalTelemetry = signal<Record<string, TemporalTelemetryProjection>>({});
  readonly configurationComparison = signal<ConfigurationComparisonProjection | null>(null);
  readonly stageBottlenecks = signal<StageBottleneckProjection | null>(null);
  readonly telemetryWindowDays = signal<7 | 14 | 30 | 90>(30);
  readonly syncState = signal<'idle' | 'syncing' | 'error'>('idle');
  readonly updateCheckRequested = signal<number>(0);
  readonly apiVersion = signal<{ version: string; commit_sha?: string | null; build_at?: string | null } | null>(null);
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

    const current = () => currentGen === this.generation;
    const coreResults: { projects?: ApiResponse<Project[]>; runs?: ApiResponse<OrchestrationRun[]> } = {};
    const requests: Promise<unknown>[] = [];
    const track = <T>(promise: Promise<T>) => requests.push(promise.catch(() => undefined));
    const updateConnectivity = () => {
      if (!current() || !coreResults.projects || !coreResults.runs) return;
      const { projects: projRes, runs: runsRes } = coreResults;
      const browserOffline = typeof navigator !== 'undefined' && !navigator.onLine;
      const coreOffline = Boolean(projRes.offline && runsRes.offline);
      if (browserOffline || coreOffline) {
        this.isConnected.set(false);
        this.stale.set(this.lastUpdated() !== null);
      } else if (projRes.ok || runsRes.ok) {
        this.isConnected.set(true);
        this.stale.set(false);
      }
      if (!projRes.offline || !runsRes.offline) {
        this.lastUpdated.set(new Date());
        this.syncState.set('idle');
      }
    };

    const projectsPath = "/api/v1/projects";
    track(this.getDeduplicated<Project[]>(projectsPath, signal).then((res) => {
      if (!current() || res.aborted) return;
      coreResults.projects = res;
      if (res.ok && Array.isArray(res.data)) {
        const nextList = this.mergeMonotonic(this.projects(), res.data, project => project.project_id);
        const previous = this.projects();
        const changed = previous.length !== nextList.length || previous.some((p, i) => {
          const next = nextList[i];
          return !next || p.project_id !== next.project_id || p.status !== next.status;
        });
        if (changed) this.projects.set(nextList);
        if (shouldFetchDashboard) {
          for (const project of nextList.filter(p => (p.status || 'ACTIVE') === 'ACTIVE' && p.project_id !== activeId)) {
            const path = `/api/v1/projects/${encodeURIComponent(project.project_id)}/requests`;
            this.setRequestObservation(project.project_id, 'loading');
            track(this.getDeduplicated<RequestItem[]>(path, signal).then((requestRes) => {
              if (!current() || requestRes.aborted) return;
              if (requestRes.ok && requestRes.data !== null) {
                this.setRequestObservation(project.project_id, 'available');
                this.recordProjectRequests(project.project_id, requestRes.data);
              } else {
                this.setRequestObservation(project.project_id, 'error');
              }
            }));
          }
        }
        // On first load there may be no persisted project selection yet, so the
        // initial request could not scope itself. Fetch the now-resolved active
        // project's Requests as soon as the project catalog provides it.
        const resolvedActiveId = this.activeProject()?.project_id;
        if (!activeId && resolvedActiveId) {
          const path = `/api/v1/projects/${encodeURIComponent(resolvedActiveId)}/requests`;
          this.setRequestObservation(resolvedActiveId, 'loading');
          track(this.getDeduplicated<RequestItem[]>(path, signal).then((requestRes) => {
            if (!current() || requestRes.aborted) return;
            if (requestRes.ok && requestRes.data !== null) {
              this.setRequestObservation(resolvedActiveId, 'available');
              this.applyRequestsPayload(requestRes.data);
              this.recordProjectRequests(resolvedActiveId, requestRes.data);
            } else this.setRequestObservation(resolvedActiveId, 'error');
          }));
        }
      }
      updateConnectivity();
    }));

    track(this.getDeduplicated<OrchestrationRun[]>(`/api/v1/orchestration/runs${query}`, signal).then((res) => {
      if (!current() || res.aborted) return;
      coreResults.runs = res;
      if (res.ok && Array.isArray(res.data)) {
        const nextRuns = this.mergeMonotonic(this.runs(), res.data, run => run.run_id);
        this.runs.set(nextRuns);
        if (!activeId) this.allRuns.set(this.mergeMonotonic(this.allRuns(), nextRuns, run => run.run_id));
      }
      updateConnectivity();
    }));

    if (activeId) {
      track(this.getDeduplicated<OrchestrationRun[]>("/api/v1/orchestration/runs", signal).then((res) => {
        if (current() && !res.aborted && res.ok && Array.isArray(res.data)) this.allRuns.set(res.data);
      }));
      const requestPath = `/api/v1/projects/${encodeURIComponent(activeId)}/requests`;
      this.setRequestObservation(activeId, 'loading');
      track(this.getDeduplicated<RequestItem[]>(requestPath, signal).then((res) => {
        if (!current() || res.aborted) return;
        if (res.ok && res.data !== null) {
          this.setRequestObservation(activeId, 'available');
          this.applyRequestsPayload(res.data);
          this.recordProjectRequests(activeId, res.data);
        } else this.setRequestObservation(activeId, 'error');
      }));
    }

    if (shouldFetchDashboard) {
      track(this.getDeduplicated<{
        cost: DashboardCost;
        settled_cost?: DashboardSettledCost;
        temporal_telemetry?: Record<string, TemporalTelemetryProjection>;
      }>(
        `/api/v1/dashboard/overview${dashboardQuery}`, signal
      ).then((res) => {
        if (current() && !res.aborted && res.ok && res.data?.cost) {
          this.cost.set(res.data.cost);
          if (res.data.settled_cost) this.settledCost.set(res.data.settled_cost);
          if (res.data.temporal_telemetry) this.temporalTelemetry.set(res.data.temporal_telemetry);
          this.lastDashboardFetchTime = Date.now();
        }
      }));
    }

    track(this.getDeduplicated<{ providers: QuotaObservation[] }>("/api/v1/providers/quotas", signal).then((res) => {
      if (current() && !res.aborted && res.ok && res.data?.providers) this.quotas.set(res.data.providers);
    }));

    try {
      await Promise.all(requests);
    } catch {
      if (current()) this.syncState.set('error');
      if (typeof navigator !== 'undefined' && !navigator.onLine && current()) this.isConnected.set(false);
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
        this.getDeduplicated<OrchestrationRun[]>(`/api/v1/orchestration/runs${query}`),
        query ? this.getDeduplicated<OrchestrationRun[]>(`/api/v1/orchestration/runs`) : Promise.resolve(null),
      ]);
      if (!runsRes.ok || !Array.isArray(runsRes.data)) {
        this.stale.set(true);
        return;
      }
      const nextRuns = this.mergeMonotonic(this.runs(), runsRes.data, run => run.run_id);
      this.runs.set(nextRuns);
      const effectiveAllRuns = (allRunsRes && allRunsRes.ok && Array.isArray(allRunsRes.data))
        ? (() => {
          // The two reads may straddle a committed transition. The scoped
          // response is authoritative for the selected project; merge it so
          // an older unscoped response cannot roll the selected Run back.
          const merged = this.mergeMonotonic(this.allRuns(), allRunsRes.data, run => run.run_id);
          return this.mergeMonotonic(merged, nextRuns, run => run.run_id);
        })()
        : this.mergeMonotonic(this.allRuns(), nextRuns, run => run.run_id);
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
          this.setRequestObservation(pid, 'loading');
          const reqsRes = await this.getDeduplicated<RequestItem[]>(`/api/v1/projects/${encodeURIComponent(pid)}/requests`);
          if (reqsRes.ok && reqsRes.data) {
            this.setRequestObservation(pid, 'available');
            this.recordProjectRequests(pid, reqsRes.data);
            if (pid === activeId) {
              this.applyRequestsPayload(reqsRes.data);
            }
          } else this.setRequestObservation(pid, 'error');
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
        this.projects.set(this.mergeMonotonic(this.projects(), projRes.data, project => project.project_id));
      }
      this.lastUpdated.set(new Date());
    } catch {
      // Ignored in background
    }
  }

  async refreshBudgetUsage(): Promise<void> {
    const projectId = this.activeProject()?.project_id || this.selectedProjectId();
    if (!projectId) return;
    try {
      const res = await this.api.get<Record<string, unknown>>(
        `/budget/usage?project_id=${encodeURIComponent(projectId)}`
      );
      if (res.ok && res.data && projectId === (this.activeProject()?.project_id || this.selectedProjectId())) {
        this.budgetUsage.set(res.data);
      }
    } catch {
      // Preserve the last authoritative snapshot on transient background errors.
    }
  }

  async refreshDashboard(): Promise<void> {
    const projectId = this.activeProject()?.project_id || this.selectedProjectId();
    const query = projectId
      ? `?project_id=${encodeURIComponent(projectId)}&window_days=${this.telemetryWindowDays()}`
      : `?window_days=${this.telemetryWindowDays()}`;
    try {
      const res = await this.api.get<{
        cost: DashboardCost;
        settled_cost?: DashboardSettledCost;
        temporal_telemetry?: Record<string, TemporalTelemetryProjection>;
      }>(`/api/v1/dashboard/overview${query}`);
      if (res.ok && res.data?.cost && projectId === (this.activeProject()?.project_id || this.selectedProjectId())) {
        this.cost.set(res.data.cost);
        if (res.data.settled_cost) this.settledCost.set(res.data.settled_cost);
        if (res.data.temporal_telemetry) this.temporalTelemetry.set(res.data.temporal_telemetry);
        this.lastDashboardFetchTime = Date.now();
      }
      const quotas = await this.api.get<{ providers: QuotaObservation[] }>("/api/v1/providers/quotas");
      if (quotas.ok && quotas.data?.providers) this.quotas.set(quotas.data.providers);
      await this.loadConfigurationComparison();
      await this.loadStageBottlenecks();
    } catch {
      // Keep the last complete dashboard snapshot on transient background errors.
    }
  }

  async loadStageBottlenecks(filters?: {
    windowDays?: number;
    projectId?: string | null;
  }): Promise<void> {
    const params = new URLSearchParams();
    params.set('window_days', String(filters?.windowDays ?? this.telemetryWindowDays()));
    if (filters?.projectId) params.set('project_id', filters.projectId);
    try {
      const res = await this.api.get<StageBottleneckProjection>(
        `/api/v1/dashboard/stage-bottlenecks?${params.toString()}`
      );
      if (res.ok && res.data) {
        this.stageBottlenecks.set(res.data);
      }
    } catch {
      // Keep last complete bottleneck snapshot on transient errors.
    }
  }

  async loadConfigurationComparison(filters?: {
    windowDays?: number;
    projectId?: string | null;
    configKey?: string | null;
    cohortId?: string | null;
  }): Promise<void> {
    const params = new URLSearchParams();
    params.set('window_days', String(filters?.windowDays ?? this.telemetryWindowDays()));
    if (filters?.projectId) params.set('project_id', filters.projectId);
    if (filters?.configKey) params.set('config_key', filters.configKey);
    if (filters?.cohortId) params.set('cohort_id', filters.cohortId);
    try {
      const res = await this.api.get<ConfigurationComparisonProjection>(
        `/api/v1/dashboard/configuration-comparison?${params.toString()}`
      );
      if (res.ok && res.data) {
        this.configurationComparison.set(res.data);
      }
    } catch {
      // Keep last complete comparison snapshot on transient errors.
    }
  }

  /**
   * Update the temporal telemetry projection window (e.g. 7, 14, 30, 90 days)
   * and fetch updated telemetry projections across all dimensions.
   */
  async setTelemetryWindowDays(days: 7 | 14 | 30 | 90): Promise<void> {
    this.telemetryWindowDays.set(days);
    await this.refreshDashboard();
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

  private setRequestObservation(projectId: string, state: 'unknown' | 'loading' | 'available' | 'error'): void {
    this.requestObservationState.update(previous => ({ ...previous, [projectId]: state }));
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

    this.events.addEventListener('run.transition', handleRunEvent);
    this.events.addEventListener('run.resync', handleRunEvent);
    this.events.addEventListener('run.accepted', handleRunEvent);
    this.events.addEventListener('run.failed', handleRunEvent);
    this.events.addEventListener('run.gate_acknowledged', handleRunEvent);
    this.events.addEventListener('request.created', handleRunEvent);
    this.events.addEventListener('request.deactivated', handleRunEvent);
    this.events.addEventListener('request.reactivated', handleRunEvent);

    this.events.addEventListener('project.pause_changed', handleProjectEvent);
    this.events.addEventListener('projection.changed', (event: MessageEvent) => {
      try {
        const data = JSON.parse(event.data);
        const projectId = this.activeProject()?.project_id || this.selectedProjectId();
        if (!data || (data.project_id && projectId && data.project_id !== projectId)) return;
        if (data.projection === 'budget') {
          void this.refreshBudgetUsage();
          void this.refreshDashboard();
        }
        if (data.projection === 'projects') void this.refreshProjects();
        if (data.projection === 'improvement') this.improvementFeedChanged.next();
        if (data.projection === 'providers') this.providerAdminChanged.next();
        if (data.projection === 'mcp_connections') this.mcpConnectionsChanged.next();
        if (data.projection === 'notices') this.noticesChanged.next();
        if (data.projection === 'operator_notifications') this.operatorNotificationsChanged.next();
      } catch {
        // Ignore malformed browser events; reconnect will reconcile state.
      }
    });
    this.events.addEventListener('state.resync', () => {
      void this.reconcileVisibleProjections();
    });

    this.events.addEventListener('app.version', (event: MessageEvent) => {
      try {
        const data = JSON.parse(event.data);
        if (data && typeof data === 'object') {
          this.apiVersion.set(data);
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
      void this.reconcileVisibleProjections().then(() => {
        if (this.events?.readyState === EventSource.OPEN) {
          this.isConnected.set(true);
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

  private async reconcileVisibleProjections(): Promise<void> {
    await this.read(true);
    await this.refreshBudgetUsage();
    this.improvementFeedChanged.next();
    this.providerAdminChanged.next();
    this.mcpConnectionsChanged.next();
    this.noticesChanged.next();
    this.operatorNotificationsChanged.next();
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
