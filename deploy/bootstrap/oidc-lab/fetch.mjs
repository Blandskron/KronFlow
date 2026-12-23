// KronIAM closes idle connections after two seconds, about what a key rotation
// takes. A reused one can be reset, so every request opens its own.
const pooledFetch = globalThis.fetch;
globalThis.fetch = (url, init = {}) => {
  const headers = new Headers(init.headers);
  headers.set('connection', 'close');
  return pooledFetch(url, {...init, headers});
};
