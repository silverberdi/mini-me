export interface ReadResult<T> {
  ok: boolean;
  status: number;
  data: T | null;
  error?: string;
  offline?: boolean;
  aborted?: boolean;
}

interface Entry<T> {
  controller: AbortController;
  promise: Promise<ReadResult<T>>;
  subscribers: number;
  settled: boolean;
}

export class InFlightGetRegistry {
  private readonly entries = new Map<string, Entry<unknown>>();

  get<T>(
    key: string,
    request: (signal: AbortSignal) => Promise<ReadResult<T>>,
    subscriberSignal?: AbortSignal,
  ): Promise<ReadResult<T>> {
    if (subscriberSignal?.aborted) return Promise.resolve(this.abortedResult<T>());

    let entry = this.entries.get(key) as Entry<T> | undefined;
    if (!entry || entry.controller.signal.aborted || entry.settled) {
      const controller = new AbortController();
      let promise: Promise<ReadResult<T>>;
      try {
        promise = request(controller.signal);
      } catch {
        promise = Promise.resolve({
          ok: false,
          status: 0,
          data: null,
          offline: true,
          error: "No se pudo conectar",
        });
      }
      entry = { controller, promise, subscribers: 0, settled: false };
      this.entries.set(key, entry as Entry<unknown>);
      const created = entry;
      void promise.then(
        () => this.finish(key, created),
        () => this.finish(key, created),
      );
    }

    entry.subscribers += 1;
    return this.subscribe(key, entry, subscriberSignal);
  }

  private subscribe<T>(
    key: string,
    entry: Entry<T>,
    subscriberSignal?: AbortSignal,
  ): Promise<ReadResult<T>> {
    return new Promise(resolve => {
      let active = true;
      const release = () => {
        if (!active) return;
        active = false;
        subscriberSignal?.removeEventListener("abort", onAbort);
        entry.subscribers -= 1;
        if (!entry.settled && entry.subscribers === 0) {
          if (this.entries.get(key) === entry) this.entries.delete(key);
          entry.controller.abort();
        }
      };
      const onAbort = () => {
        release();
        resolve(this.abortedResult<T>());
      };

      subscriberSignal?.addEventListener("abort", onAbort, { once: true });
      if (subscriberSignal?.aborted) {
        onAbort();
        return;
      }
      void entry.promise.then(
        result => {
          release();
          resolve(result);
        },
        () => {
          release();
          resolve({
            ok: false,
            status: 0,
            data: null,
            offline: true,
            error: "No se pudo conectar",
          });
        },
      );
    });
  }

  private finish<T>(key: string, entry: Entry<T>): void {
    entry.settled = true;
    if (this.entries.get(key) === entry) this.entries.delete(key);
  }

  private abortedResult<T>(): ReadResult<T> {
    return { ok: false, status: 0, data: null, aborted: true, error: "Lectura obsoleta" };
  }
}
