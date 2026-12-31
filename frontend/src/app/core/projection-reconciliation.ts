/**
 * Reconcile a complete authoritative snapshot without allowing an older
 * entity observation to roll back a durable projection.
 */
export function reconcileSnapshot<T extends { updated_at?: string }>(
  current: T[], incoming: T[], identity: (value: T) => string,
): T[] {
  const previous = new Map(current.map(value => [identity(value), value]));
  return incoming.map(value => {
    const prior = previous.get(identity(value));
    if (!prior) return value;
    if (!value.updated_at) return prior;
    if (prior.updated_at && value.updated_at < prior.updated_at) return prior;
    return value;
  });
}

/** Replace only one project scope inside an all-project snapshot. */
export function reconcileScopedSnapshot<T extends { updated_at?: string }>(
  current: T[], incoming: T[], scope: string, scopeOf: (value: T) => string,
  identity: (value: T) => string,
): T[] {
  const retained = current.filter(value => scopeOf(value) !== scope);
  const previousScoped = current.filter(value => scopeOf(value) === scope);
  return [...retained, ...reconcileSnapshot(previousScoped, incoming, identity)];
}
