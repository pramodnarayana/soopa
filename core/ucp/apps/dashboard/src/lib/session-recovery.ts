/**
 * Enterprise singleflight 401 session recovery coordinator.
 *
 * Guarantees that N concurrent HTTP 401 responses trigger at most ONE recovery attempt:
 * 1. If a silent token renewal is possible and produces a genuinely new access token, keep the session.
 * 2. Otherwise atomically clear all cached application state and evict the stale OIDC session
 *    so the authenticated layout returns cleanly to the login screen.
 */

export interface UnauthorizedRecoveryDeps {
  readonly getCurrentToken: () => string | null | undefined;
  readonly attemptSilentRenew: () => Promise<string | null | undefined>;
  readonly clearSession: () => Promise<void>;
}

export function createSingleflightUnauthorizedHandler(
  deps: UnauthorizedRecoveryDeps,
): () => Promise<void> {
  let inflight: Promise<void> | null = null;

  return () => {
    if (inflight !== null) {
      return inflight;
    }

    const rejectedToken = deps.getCurrentToken() ?? null;

    inflight = (async () => {
      try {
        const renewedToken = await deps.attemptSilentRenew();
        if (renewedToken && renewedToken !== rejectedToken) {
          return;
        }
      } catch {
        // Silent renewal failed (e.g. IdP session revoked or signing keys rotated) -> evict cleanly.
      }
      await deps.clearSession();
    })().finally(() => {
      inflight = null;
    });

    return inflight;
  };
}
