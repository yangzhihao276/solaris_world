(() => {
  "use strict";
  let state = Object.freeze({
    manifest: null, bootstrap: null, status: null, regionId: null, panelId: null, theme: "dark",
  });
  const listeners = new Set();
  window.Solaris.store = Object.freeze({
    getState: () => state,
    setState(patch) {
      const previous = state;
      state = Object.freeze({ ...previous, ...patch });
      for (const listener of [...listeners]) listener(state, previous);
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  });
  if (Solaris.mock) {
    let bridge;
    Solaris.mockBridge = {
      ready: async () => {
        bridge ??= import('./mock.js').then(m => m.createBridge()).catch(error => {
          bridge = null;
          throw error;
        });
        await bridge;
      },
      apiGet: async (...args) => (await bridge).apiGet(...args),
      apiPost: async (...args) => (await bridge).apiPost(...args),
    };
  }
})();
