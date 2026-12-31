export function reconcileSnapshot(current, incoming, identity) {
  const previous = new Map(current.map(value => [identity(value), value]));
  return incoming.map(value => {
    const prior = previous.get(identity(value));
    if (!prior) return value;
    if (!value.updated_at) return prior;
    if (prior.updated_at && value.updated_at < prior.updated_at) return prior;
    return value;
  });
}

export function reconcileScopedSnapshot(current, incoming, scope, scopeOf, identity) {
  const retained = current.filter(value => scopeOf(value) !== scope);
  const previousScoped = current.filter(value => scopeOf(value) === scope);
  return [...retained, ...reconcileSnapshot(previousScoped, incoming, identity)];
}
