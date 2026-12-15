import { Injectable, signal } from "@angular/core";
import { ApiService } from "./api.service";

export interface OperationalNotice {
  id: string;
  notice_type: string;
  project_id: string;
  issue_number?: number | null;
  run_id?: string | null;
  title: string;
  message: string;
  status: string;
  failure_url?: string | null;
  candidate_version?: string | null;
  published_version?: string | null;
  read_at?: string | null;
  is_read: boolean;
  created_at?: string | null;
}

interface NoticesResponse {
  items: OperationalNotice[];
  unread_count: number;
}

@Injectable({
  providedIn: "root"
})
export class NoticesService {
  items = signal<OperationalNotice[]>([]);
  unreadCount = signal<number>(0);
  isLoading = signal<boolean>(false);
  errorMessage = signal<string | null>(null);

  constructor(private api: ApiService) {}

  async load(): Promise<void> {
    this.isLoading.set(true);
    this.errorMessage.set(null);
    try {
      const res = await this.api.get<NoticesResponse>("/api/v1/notices");
      if (res.ok && res.data) {
        this.items.set(res.data.items || []);
        this.unreadCount.set(res.data.unread_count ?? 0);
      } else {
        this.errorMessage.set(res.error || "No se pudieron cargar los avisos operativos.");
      }
    } catch (err: any) {
      this.errorMessage.set(err?.message || "No se pudieron cargar los avisos operativos.");
    } finally {
      this.isLoading.set(false);
    }
  }

  async markRead(noticeId: string): Promise<void> {
    const res = await this.api.post<{ item: OperationalNotice; unread_count: number }>(
      `/api/v1/notices/${encodeURIComponent(noticeId)}/read`,
      {}
    );
    if (res.ok && res.data) {
      const updated = res.data.item;
      this.items.set(
        this.items().map((item) => (item.id === updated.id ? updated : item))
      );
      this.unreadCount.set(res.data.unread_count ?? 0);
    }
  }

  async markAllRead(): Promise<void> {
    const res = await this.api.post<{ updated_count: number; unread_count: number }>(
      "/api/v1/notices/read-all",
      {}
    );
    if (res.ok && res.data) {
      const nowIso = new Date().toISOString();
      this.items.set(
        this.items().map((item) =>
          item.is_read ? item : { ...item, is_read: true, read_at: item.read_at || nowIso }
        )
      );
      this.unreadCount.set(res.data.unread_count ?? 0);
    }
  }
}
