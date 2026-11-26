/**
 * The operator's token.
 *
 * Held in sessionStorage rather than localStorage deliberately: this UI can
 * approve an order that reaches a real venue, so closing the tab should end the
 * session. localStorage would leave a working credential on the machine
 * indefinitely, which is the wrong default for this particular app even though
 * it is the more convenient one.
 */
const KEY = 'trading-platform-token';

export const getToken = (): string => {
  try {
    return sessionStorage.getItem(KEY) || '';
  } catch {
    // Private mode, or storage disabled. Treat as signed out rather than
    // crashing the whole app on a storage exception.
    return '';
  }
};

export const setToken = (token: string): void => {
  try {
    sessionStorage.setItem(KEY, token);
  } catch {
    /* ignore: the in-memory value still works for this page load */
  }
};

export const clearToken = (): void => {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    /* ignore */
  }
};
