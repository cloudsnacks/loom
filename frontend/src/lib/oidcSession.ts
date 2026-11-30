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
