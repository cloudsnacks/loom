/**
 * Keeping and ending a session with a generic OIDC provider.
 *
 * Kept free of React and the API client so it runs under `npm test`.
 */

export interface SessionTokens {
  idToken: string;
  accessToken: string;
  refreshToken: string;
}

/** The provider's answer to a refresh, when it was not tokens. */
export class RefreshFailed extends Error {
  status: number;

  constructor(status: number) {
    super(`Token refresh failed: ${status}`);
    this.status = status;
    this.name = "RefreshFailed";
  }
}

/**
 * Whether a failed refresh means that the session is over: the token endpoint answers 400
 * (`invalid_grant`) or 401 (`invalid_client`) then, by RFC 6749. No answer (a phone that has just
 * woken up has no network yet), a proxy's 403, a 429 and a 5xx say nothing about the session.
 */
export function isRefused(error: unknown): boolean {
  return error instanceof RefreshFailed && (error.status === 400 || error.status === 401);
}

/**
 * `work`, run once at a time: whoever calls while it runs gets the same result.
 *
 * A provider that rotates refresh tokens takes the second use of one for theft and ends the
 * session, and a page that wakes up with an expired access token gets a 401 on every request.
 */
export function onceAtATime<T>(work: () => Promise<T>): () => Promise<T> {
  let running: Promise<T> | null = null;
  return () => {
    running ??= work().finally(() => {
      running = null;
    });
    return running;
  };
}

/** The session after a refresh: the provider may rotate the refresh token and omit the ID token. */
export function tokensAfterRefresh(
  current: SessionTokens,
  response: { access_token: string; id_token?: string; refresh_token?: string },
): SessionTokens {
  return {
    accessToken: response.access_token,
    idToken: response.id_token || current.idToken,
    refreshToken: response.refresh_token || current.refreshToken,
  };
}

/**
 * The provider's sign-out URL (OpenID Connect RP-Initiated Logout).
 *
 * `idTokenHint` lets the provider skip its "do you want to sign out?" page;
 * pass null to withhold the token from the URL.
 */
export function endSessionUrl(endpoint: string, clientId: string, returnUrl: string, idTokenHint: string | null): string {
  const url = new URL(endpoint);
  url.searchParams.set("client_id", clientId);
  url.searchParams.set("post_logout_redirect_uri", returnUrl);
  if (idTokenHint) url.searchParams.set("id_token_hint", idTokenHint);
  return url.toString();
}

/** Whether an issuer URL is that of an Amazon Cognito user pool. */
export function isCognitoIssuer(issuer: string | undefined): boolean {
  return /^https:\/\/(issuer-)?cognito-idp\.[a-z0-9-]+\.amazonaws\.com(\.cn)?\/[A-Za-z0-9_-]+$/.test(issuer ?? "");
}

/**
 * Cognito's sign-out URL, which takes parameters of its own. `returnUrl` has to be among the app
 * client's allowed sign-out URLs, character by character.
 *
 * It is on the host of the user pool's domain, where the authorization endpoint is, too.
 */
export function cognitoSignOutUrl(authorizationEndpoint: string, clientId: string, returnUrl: string): string {
  const url = new URL("/logout", authorizationEndpoint);
  url.searchParams.set("client_id", clientId);
  url.searchParams.set("logout_uri", returnUrl);
  return url.toString();
}
