import { apiFetch, getBaseUrl } from "./client";
import { assertHttpsUrl, navigateToExternal } from "@/lib/navigation";
import { checkOIDCCallback } from "@/lib/oidcCallback";
import { returnPathFor } from "@/lib/oidcAutoSignIn";
import { RefreshFailed } from "@/lib/oidcSession";

export interface AuthConfig {
  provider_type?: string;
  user_pool_id: string;
  region: string;
  // External IdP fields (present when provider_type != "cognito")
  authorization_endpoint?: string;
  token_endpoint?: string;
  /** Where the provider ends its own session, when it has such an endpoint. */
  end_session_endpoint?: string | null;
  client_id?: string;
  scopes?: string;
  issuer_url?: string;
  redirect_uri?: string;
  group_claim_path?: string;
  group_mappings?: Record<string, string[]>;
  has_client_secret?: boolean;
  client_type?: string; // "public" or "confidential"
}

export interface AuthTokens {
  idToken: string;
  accessToken: string;
  refreshToken: string;
}

export interface CognitoAuthResult {
  ChallengeName?: string;
  Session?: string;
  AuthenticationResult?: {
    IdToken: string;
    AccessToken: string;
    RefreshToken: string;
    ExpiresIn: number;
    TokenType: string;
  };
}

export interface OIDCTokenResponse {
  access_token: string;
  id_token: string;
  refresh_token?: string;
  token_type: string;
  expires_in: number;
}

export function fetchAuthConfig(): Promise<AuthConfig> {
  return apiFetch<AuthConfig>("/api/auth/config");
}

export function fetchAuthMe(): Promise<{ username: string; sub: string; groups: string[] }> {
  return apiFetch<{ username: string; sub: string; groups: string[] }>("/api/auth/me");
}

export async function initiateAuth(
  username: string,
  password: string,
  clientId: string,
  region: string,
): Promise<CognitoAuthResult> {
  const response = await fetch(
    `https://cognito-idp.${region}.amazonaws.com/`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/x-amz-json-1.1",
        "X-Amz-Target": "AWSCognitoIdentityProviderService.InitiateAuth",
      },
      body: JSON.stringify({
        AuthFlow: "USER_PASSWORD_AUTH",
        ClientId: clientId,
        AuthParameters: {
          USERNAME: username,
          PASSWORD: password,
        },
      }),
    },
  );

  if (!response.ok) {
    const error = (await response.json()) as {
      message?: string;
      __type?: string;
    };
    throw new Error(
      error.message || `Authentication failed: ${response.status}`,
    );
  }

  return response.json() as Promise<CognitoAuthResult>;
}

export async function respondToNewPasswordChallenge(
  session: string,
  username: string,
  newPassword: string,
  clientId: string,
  region: string,
): Promise<CognitoAuthResult> {
  const response = await fetch(
    `https://cognito-idp.${region}.amazonaws.com/`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/x-amz-json-1.1",
        "X-Amz-Target":
          "AWSCognitoIdentityProviderService.RespondToAuthChallenge",
      },
      body: JSON.stringify({
        ChallengeName: "NEW_PASSWORD_REQUIRED",
        ClientId: clientId,
        Session: session,
        ChallengeResponses: {
          USERNAME: username,
          NEW_PASSWORD: newPassword,
        },
      }),
    },
  );

  if (!response.ok) {
    const error = (await response.json()) as {
      message?: string;
      __type?: string;
    };
    throw new Error(
      error.message || `Password change failed: ${response.status}`,
    );
  }

  return response.json() as Promise<CognitoAuthResult>;
}

export async function refreshTokens(
  refreshToken: string,
  clientId: string,
  region: string,
): Promise<CognitoAuthResult> {
  const response = await fetch(
    `https://cognito-idp.${region}.amazonaws.com/`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/x-amz-json-1.1",
        "X-Amz-Target": "AWSCognitoIdentityProviderService.InitiateAuth",
      },
      body: JSON.stringify({
        AuthFlow: "REFRESH_TOKEN_AUTH",
        ClientId: clientId,
        AuthParameters: {
          REFRESH_TOKEN: refreshToken,
        },
      }),
    },
  );

  if (!response.ok) {
    const error = (await response.json()) as {
      message?: string;
      __type?: string;
    };
    // Modified by cloudsnacks (FORK_PATCHES.md): Cognito answers 400 to too many requests as well,
    // which says nothing about the session.
    throw new RefreshFailed(error.__type?.endsWith("TooManyRequestsException") ? 429 : response.status);
  }

  return response.json() as Promise<CognitoAuthResult>;
}

// ---------------------------------------------------------------------------
// OIDC Authorization Code + PKCE helpers
// ---------------------------------------------------------------------------

function generateRandomString(length: number): string {
  const array = new Uint8Array(length);
  crypto.getRandomValues(array);
  return Array.from(array, (b) => b.toString(16).padStart(2, "0")).join("").slice(0, length);
}

async function sha256(plain: string): Promise<ArrayBuffer> {
  const encoder = new TextEncoder();
  return crypto.subtle.digest("SHA-256", encoder.encode(plain));
}

function base64urlEncode(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

// Modified by cloudsnacks (FORK_PATCHES.md): a sign-in may be started without a press, with
// `prompt=none`, and records the page to come back to.
export interface OIDCLoginOptions {
  /** `none`: the provider answers at once, with a code or an error, and shows no page of its own. */
  prompt?: "none";
}

export async function startOIDCLogin(config: AuthConfig, options: OIDCLoginOptions = {}): Promise<void> {
  const codeVerifier = generateRandomString(64);
  const codeChallenge = base64urlEncode(await sha256(codeVerifier));

  sessionStorage.setItem("oidc_code_verifier", codeVerifier);

  const redirectUri = config.redirect_uri || `${window.location.origin}/oauth/callback`;
  sessionStorage.setItem("oidc_redirect_uri", redirectUri);

  // The page the person was on, with its query, is where the callback sends them back to.
  const returnPath = returnPathFor(window.location);
  if (returnPath) sessionStorage.setItem("loom_link_return_url", returnPath);

  const params = new URLSearchParams({
    response_type: "code",
    client_id: config.client_id || "",
    redirect_uri: redirectUri,
    scope: config.scopes || "openid profile email",
    code_challenge: codeChallenge,
    code_challenge_method: "S256",
    state: generateRandomString(32),
  });

  if (options.prompt) {
    params.set("prompt", options.prompt);
  } else {
    // Force fresh login prompt when switching users or after IdP change
    // Modified by cloudsnacks (FORK_PATCHES.md): the flag is in localStorage, so it survives a new tab.
    const forcePrompt = localStorage.getItem("oidc_force_prompt");
    if (forcePrompt) {
      params.set("prompt", forcePrompt);
      localStorage.removeItem("oidc_force_prompt");
    }
  }

  sessionStorage.setItem("oidc_state", params.get("state")!);

  // config.authorization_endpoint comes from the IdP's discovery document via
  // the unauthenticated /api/auth/config, so it is checked before navigating.
  navigateToExternal(
    `${assertHttpsUrl(config.authorization_endpoint, "sign-in URL")}?${params.toString()}`,
    "sign-in URL",
  );
}

// Modified by cloudsnacks (FORK_PATCHES.md): also called when the provider answers with an error.
/** Forget the sign-in this tab started: its PKCE verifier, state and redirect URI. */
export function forgetPendingOIDCLogin(): void {
  sessionStorage.removeItem("oidc_code_verifier");
  sessionStorage.removeItem("oidc_redirect_uri");
  sessionStorage.removeItem("oidc_state");
}

export async function exchangeOIDCCode(
  code: string,
  returnedState: string | null,
  config: AuthConfig,
): Promise<OIDCTokenResponse> {
  // The pending sign-in is single-use: read it and clear it before anything
  // else, so a replayed or repeated callback finds nothing to redeem against.
  const storedState = sessionStorage.getItem("oidc_state");
  const storedVerifier = sessionStorage.getItem("oidc_code_verifier");
  const redirectUri = sessionStorage.getItem("oidc_redirect_uri") || `${window.location.origin}/oauth/callback`;
  forgetPendingOIDCLogin();

  // Only redeem a code that answers a sign-in this tab started (login CSRF).
  const check = checkOIDCCallback(returnedState, storedState, storedVerifier);
  if (!check.ok) {
    throw new Error(`OIDC callback rejected: ${check.reason}`);
  }
  const codeVerifier = check.codeVerifier;

  let response: Response;

  if (config.client_type === "confidential") {
    // Confidential client — exchange via backend proxy which attaches the client_secret
    response = await fetch(`${getBaseUrl()}/api/auth/token`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        code,
        code_verifier: codeVerifier,
        redirect_uri: redirectUri,
      }),
    });
  } else {
    // Public client (PKCE only) — exchange directly with the IdP
    response = await fetch(config.token_endpoint!, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({
        grant_type: "authorization_code",
        client_id: config.client_id || "",
        code,
        code_verifier: codeVerifier,
        redirect_uri: redirectUri,
      }),
    });
  }

  if (!response.ok) {
    const text = await response.text();
    throw new Error(`Token exchange failed: ${text}`);
  }

  return response.json() as Promise<OIDCTokenResponse>;
}

/**
 * Exchange a refresh token for new tokens at the provider (public clients).
 *
 * A provider may rotate the refresh token and may leave out the ID token; the
 * caller keeps what it had for whatever is missing.
 */
export async function refreshOIDCTokens(
  refreshToken: string,
  config: AuthConfig,
): Promise<Partial<OIDCTokenResponse> & { access_token: string }> {
  const response = await fetch(config.token_endpoint!, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "refresh_token",
      client_id: config.client_id || "",
      refresh_token: refreshToken,
    }),
  });
  if (!response.ok) {
    throw new RefreshFailed(response.status);
  }
  return response.json();
}
