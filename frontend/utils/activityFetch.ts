type Begin = (label: string, kind: 'read' | 'write') => { finish(): void };

/** Track one logical request through parsing, retries, errors and cancellation. */
export function activityFetch<F extends (...args: never[]) => unknown>(fetcher: F, begin: Begin): F {
  function wrap<T extends (...args: never[]) => unknown>(call: T): T {
    return new Proxy(call, {
      async apply(target, thisArg, args) {
        const [request, options] = args;
        const url = typeof request === 'string' ? request : request?.url;
        const local = typeof url === 'string' && /^\/api\/(v1|auth)(\/|$)/.test(url);
        const method = String(options?.method || request?.method || 'GET').toUpperCase();
        const read = ['GET', 'HEAD', 'OPTIONS'].includes(method);
        const activity = local ? begin(read ? 'Daten werden geladen …' : 'Anfrage wird verarbeitet …', read ? 'read' : 'write') : null;
        try { return await Reflect.apply(target, thisArg, args); }
        finally { activity?.finish(); }
      },
    });
  }
  const tracked = wrap(fetcher);
  // Preserve ofetch's helper methods without mutating the original instance.
  return new Proxy(tracked, {
    get(target, key, receiver) {
      const value = Reflect.get(target, key, receiver);
      if (key === 'raw' && typeof value === 'function') return wrap(value as (...args: never[]) => unknown);
      if (key === 'create' && typeof value === 'function') return (...args: unknown[]) => activityFetch(Reflect.apply(value, fetcher, args), begin);
      return value;
    },
  });
}
