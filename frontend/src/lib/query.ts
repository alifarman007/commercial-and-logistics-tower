/** Puts a choice in the address without loading the page again, so it can be shared and reloaded. */
export function replaceQuery(query: Record<string, string | null>) {
  const params = new URLSearchParams(window.location.search);
  for (const [key, value] of Object.entries(query)) {
    if (value === null) params.delete(key);
    else params.set(key, value);
  }
  const search = params.toString();
  window.history.replaceState(null, "", window.location.pathname + (search ? `?${search}` : ""));
}
