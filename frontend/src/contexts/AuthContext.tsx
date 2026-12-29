import {
  createContext,
  useContext,
  useState,
  useEffect,
  useCallback,
  useRef,
  type ReactNode,
} from "react";
import { assertHttpsUrl, navigateToExternal } from "@/lib/navigation";
import { endSessionUrl, isRefused, onceAtATime, tokensAfterRefresh } from "@/lib/oidcSession";
import { AUTO_SIGN_IN_KEY, sameOriginPath, shouldAutoSignIn } from "@/lib/oidcAutoSignIn";
import {
  fetchAuthConfig,
  initiateAuth,
  respondToNewPasswordChallenge,
  refreshTokens,
  refreshOIDCTokens,
  exchangeOIDCCode,
  forgetPendingOIDCLogin,
  startOIDCLogin,
  type AuthConfig,
  type AuthTokens,
  type CognitoAuthResult,
} from "@/api/auth";
import { setAuthToken, setOnUnauthorized } from "@/api/client";
import { recordLogin } from "@/api/audit";
import { notifySignOut } from "@/extensions/registry";

interface CognitoUser {
  sub: string;
  email?: string;
  username?: string;
  groups?: string[];
  [key: string]: unknown;
}

export type Scope =
  | "catalog:read" | "catalog:write"
  | "agent:read" | "agent:write"
  | "session:read"
  | "memory:read" | "memory:write"
  | "security:read" | "security:write"
  | "tagging:read" | "tagging:write"
  | "costs:read" | "costs:write"
  | "mcp:read" | "mcp:write"
  | "a2a:read" | "a2a:write"
  | "registry:read" | "registry:write"
  | "admin:read" | "admin:write"
  | "invoke";

export const GROUP_SCOPES: Record<string, Scope[]> = {
  // Type groups (for UI routing - don't grant scopes directly)
  "t-admin": [],
  "t-user": [],

  // Admin groups (t-admin users - single group only)
  "g-admins-super": [
    "catalog:read", "catalog:write", "agent:read", "agent:write",
    "session:read",
    "memory:read", "memory:write", "security:read", "security:write",
    "tagging:read", "tagging:write",
    "costs:read", "costs:write",
    "mcp:read", "mcp:write", "a2a:read", "a2a:write",
    "registry:read", "registry:write",
    "invoke", "admin:read", "admin:write",
  ],
  "g-admins-demo": [
    "catalog:read", "agent:read", "agent:write", "session:read",
    "memory:read", "memory:write",
    "security:read", "tagging:read", "costs:read", "costs:write",
    "mcp:read", "mcp:write", "a2a:read", "a2a:write",
    "registry:read", "registry:write",
    "invoke",
  ],
  "g-admins-security": [
    "security:read", "security:write", "tagging:read",
  ],
  "g-admins-memory": [
    "memory:read", "memory:write", "tagging:read",
  ],
  "g-admins-mcp": [
    "mcp:read", "mcp:write", "tagging:read",
  ],
  "g-admins-a2a": [
    "a2a:read", "a2a:write", "tagging:read",
  ],
  "g-admins-registry": [
    "mcp:read", "a2a:read", "registry:read", "registry:write", "tagging:read",
  ],

  // User groups (t-user users - can have multiple)
  "g-users-demo": ["agent:read", "session:read", "memory:read", "mcp:read", "invoke"],
  "g-users-test": ["agent:read", "session:read", "memory:read", "mcp:read", "invoke"],
  "g-users-strategics": ["agent:read", "session:read", "memory:read", "mcp:read", "invoke"],
};

function deriveScopes(groups: string[]): Set<Scope> {
  const scopes = new Set<Scope>();
  for (const group of groups) {
    const groupScopes = GROUP_SCOPES[group];
    if (groupScopes) {
      for (const scope of groupScopes) {
        scopes.add(scope);
      }
    }
  }
  return scopes;
}

interface AuthContextValue {
  isAuthenticated: boolean;
  isLoading: boolean;
  user: CognitoUser | null;
  accessToken: string | null;
  scopes: Set<Scope>;
  hasScope: (scope: Scope) => boolean;
  authConfig: AuthConfig | null;
  login: (username: string, password: string) => Promise<CognitoAuthResult>;
  loginWithOIDC: () => Promise<void>;
  completeNewPassword: (
    session: string,
    username: string,
    newPassword: string,
  ) => Promise<void>;
  logout: () => void;
  logoutIdP: () => void;
  browserSessionId: string | null;
}

const ALL_SCOPES = new Set<Scope>([
  "catalog:read", "catalog:write", "agent:read", "agent:write",
  "memory:read", "memory:write", "security:read", "security:write",
  "tagging:read", "tagging:write",
  "costs:read", "costs:write",
  "mcp:read", "mcp:write", "a2a:read", "a2a:write", "invoke",
  "registry:read", "registry:write",
]);
const EMPTY_SCOPES = new Set<Scope>();

const LOCAL_DEV_USER: CognitoUser = { sub: "local-dev", username: "local-dev", groups: ["t-admin", "g-admins-super"] };

const AuthContext = createContext<AuthContextValue>({
  isAuthenticated: false,
  isLoading: true,
  user: null,
  accessToken: null,
  scopes: EMPTY_SCOPES,
  hasScope: () => false,
  authConfig: null,
  login: async () => ({}),
  loginWithOIDC: async () => {},
  completeNewPassword: async () => {},
  logout: () => {},
  logoutIdP: () => {},
  browserSessionId: null,
});

function decodeJwtPayload(token: string): Record<string, unknown> {
  const parts = token.split(".");
  if (parts.length !== 3) throw new Error("Invalid JWT");
  const payload = parts[1]!;
  const decoded = atob(payload.replace(/-/g, "+").replace(/_/g, "/"));
  return JSON.parse(decoded) as Record<string, unknown>;
}

/**
 * Whether `token`'s `iss` claim names the same host as `url`.
 *
 * Used to decide if an id_token may be sent to a logout endpoint as
 * `id_token_hint`. If an administrator repoints `issuer_url` after tokens were
 * issued, the hosts stop matching and the token is withheld.
 */
function issuedBySameHost(token: string, url: string): boolean {
  try {
    const iss = decodeJwtPayload(token)["iss"];
    if (typeof iss !== "string") return false;
    return new URL(iss).host === new URL(url).host;
  } catch {
    return false;
  }
}

// Modified by cloudsnacks (FORK_PATCHES.md): a public client of a generic OIDC provider
// refreshes its tokens at the provider. Returns null when it cannot (no refresh token, a
// confidential client, or the provider refused), and the caller then ends the session. Throws
// when the provider gave no usable answer, which leaves the session as it is.
async function refreshExternalTokens(current: AuthTokens, cfg: AuthConfig): Promise<AuthTokens | null> {
  if (!current.refreshToken || cfg.client_type === "confidential" || !cfg.token_endpoint) return null;
  try {
    return tokensAfterRefresh(current, await refreshOIDCTokens(current.refreshToken, cfg));
  } catch (e) {
    if (isRefused(e)) return null;
    throw e;
  }
}

/** How long to wait after a refresh that got no answer. */
const REFRESH_AGAIN_MS = 10_000;

function isExternalOIDC(cfg: AuthConfig | null): boolean {
  return !!cfg?.provider_type && cfg.provider_type !== "cognito";
}

// Modified by cloudsnacks (FORK_PATCHES.md): the backend names the Cognito app client; a build may.
function cognitoClientId(cfg: AuthConfig | null): string {
  return cfg?.client_id || import.meta.env.VITE_COGNITO_USER_CLIENT_ID || "";
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [tokens, setTokens] = useState<AuthTokens | null>(() => {
    try {
      const stored = sessionStorage.getItem("loom_auth_tokens");
      if (stored) {
        const parsed = JSON.parse(stored) as AuthTokens;
        // Check if the access token is expired before restoring
        try {
          const claims = JSON.parse(atob(parsed.accessToken.split(".")[1] ?? ""));
          if (claims.exp && claims.exp < Date.now() / 1000) {
            sessionStorage.removeItem("loom_auth_tokens");
            sessionStorage.removeItem("loom_auth_user");
            return null;
          }
        } catch { /* if we can't decode, let validation handle it */ }
        setAuthToken(parsed.accessToken);
        return parsed;
      }
      return null;
    } catch { return null; }
  });
  const [user, setUser] = useState<CognitoUser | null>(() => {
    try {
      const stored = sessionStorage.getItem("loom_auth_user");
      return stored ? JSON.parse(stored) as CognitoUser : null;
    } catch { return null; }
  });
  const [config, setConfig] = useState<AuthConfig | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  // Persist tokens and user to sessionStorage
  useEffect(() => {
    if (tokens) {
      sessionStorage.setItem("loom_auth_tokens", JSON.stringify(tokens));
      setAuthToken(tokens.accessToken);
    } else {
      sessionStorage.removeItem("loom_auth_tokens");
    }
  }, [tokens]);

  useEffect(() => {
    if (user) {
      sessionStorage.setItem("loom_auth_user", JSON.stringify(user));
    } else {
      sessionStorage.removeItem("loom_auth_user");
    }
  }, [user]);
  const [browserSessionId, setBrowserSessionId] = useState<string | null>(null);
  const refreshTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const tokensRef = useRef<AuthTokens | null>(null);
  tokensRef.current = tokens;
  const configRef = useRef<AuthConfig | null>(null);
  configRef.current = config;
  // Modified by cloudsnacks (FORK_PATCHES.md): true while this tab is on its way to the provider
  // without a press, so the login page is not shown in between.
  const autoSignInRef = useRef(false);
  // Modified by cloudsnacks (FORK_PATCHES.md): to the provider with `prompt=none`, once, unless
  // the person signed out. Whether the tab is on its way.
  const signInByItself = useCallback((cfg: AuthConfig, signedIn: boolean): boolean => {
    if (!shouldAutoSignIn({
      signedIn,
      attempted: sessionStorage.getItem(AUTO_SIGN_IN_KEY) !== null,
      signedOut: localStorage.getItem("oidc_force_prompt") !== null,
      pathname: window.location.pathname,
      search: window.location.search,
    })) return false;
    autoSignInRef.current = true;
    sessionStorage.setItem(AUTO_SIGN_IN_KEY, "1");
    startOIDCLogin(cfg, { prompt: "none" }).catch((e: unknown) => {
      console.error("Automatic sign-in failed:", e);
      autoSignInRef.current = false;
      setIsLoading(false);
    });
    return true;
  }, []);

  // Process OIDC callback code
  const handleOIDCCallback = useCallback(async (code: string, state: string | null, cfg: AuthConfig) => {
    try {
      const tokenResponse = await exchangeOIDCCode(code, state, cfg);
      const newTokens: AuthTokens = {
        idToken: tokenResponse.id_token,
        accessToken: tokenResponse.access_token,
        refreshToken: tokenResponse.refresh_token || "",
      };
      setTokens(newTokens);
      setAuthToken(newTokens.accessToken);
      // Modified by cloudsnacks (FORK_PATCHES.md): the tab may try again by itself next time.
      sessionStorage.removeItem(AUTO_SIGN_IN_KEY);

      // Decode id_token for user info
      try {
        const claims = decodeJwtPayload(newTokens.idToken);
        const claimPath = cfg.group_claim_path ?? "groups";
        const rawGroups = (claims[claimPath] as string[] | undefined)
          ?? (claims.groups as string[] | undefined)
          ?? (claims.roles as string[] | undefined)
          ?? (claims["cognito:groups"] as string[] | undefined)
          ?? [];
        const mappings = cfg.group_mappings;
        const hasMappings = mappings && Object.keys(mappings).length > 0;
        const groups = hasMappings
          ? rawGroups.flatMap((g) => mappings[g] ?? [])
          : rawGroups;
        const oidcUsername =
            (claims.preferred_username as string)
            || (claims.email as string)
            || (claims.name as string)
            || (claims.sub as string);
        setUser({
          sub: claims.sub as string,
          email: (claims.email as string | undefined) ?? (claims.preferred_username as string | undefined),
          username: oidcUsername,
          groups,
        });
        try {
          localStorage.setItem("loom_last_oidc_user", oidcUsername);
          localStorage.setItem("loom_last_oidc_provider", cfg.provider_type ?? "");
        } catch { /* ignore */ }
      } catch {
        setUser({ sub: "unknown" });
      }

      const sessionId = crypto.randomUUID();
      setBrowserSessionId(sessionId);
      try {
        const claims = decodeJwtPayload(newTokens.idToken);
        const username = (claims.preferred_username as string) || (claims.email as string) || (claims.sub as string);
        recordLogin(username, sessionId).catch(() => {});
      } catch { /* ignore */ }

      // Clean up URL — if we're on /oauth/callback, navigate to the saved return path
      if (window.location.pathname === "/oauth/callback") {
        // Modified by cloudsnacks (FORK_PATCHES.md): only a path on this site.
        const returnPath = sameOriginPath(sessionStorage.getItem("loom_link_return_url"), window.location.origin) || "/";
        window.location.replace(returnPath);
        return;
      }
      window.history.replaceState({}, "", window.location.pathname);
    } catch (e) {
      console.error("OIDC callback failed:", e);
      // Drop the unredeemed code and state from the URL; the existing session is left untouched.
      window.history.replaceState({}, "", window.location.pathname);
    }
  }, []);

  // Fetch auth config on mount
  useEffect(() => {
    fetchAuthConfig()
      .then((cfg) => {
        setConfig(cfg);

        // Invalidate cached tokens if the IdP changed (e.g., switched from Okta to Entra).
        // Use the id_token's aud claim which always matches the client_id, unlike access
        // tokens which may have a different audience (e.g., Entra ID API resource URIs).
        if (isExternalOIDC(cfg) && tokensRef.current?.idToken) {
          try {
            const claims = decodeJwtPayload(tokensRef.current.idToken);
            const tokenAud = (claims.aud as string) || "";
            const configClientId = cfg.client_id || "";
            if (configClientId && tokenAud && tokenAud !== configClientId) {
              setTokens(null);
              setUser(null);
              setAuthToken(null);
            }
          } catch { /* ignore decode errors */ }
        }

        // Check for OIDC callback code in URL (skip link-callback — that's handled separately)
        const params = new URLSearchParams(window.location.search);
        const code = params.get("code");
        if (code && isExternalOIDC(cfg) && window.location.pathname !== "/oauth/link-callback") {
          void handleOIDCCallback(code, params.get("state"), cfg).finally(() => setIsLoading(false));
          return;
        }

        // Modified by cloudsnacks (FORK_PATCHES.md): the provider's answer to a sign-in this tab
        // started that did not succeed (`login_required` after an automatic attempt, say): forget
        // the pending sign-in and show the login page where the person was. Kanidm leaves `state`
        // out of this redirect, so only the pending sign-in itself is checked.
        if (isExternalOIDC(cfg) && params.has("error") && window.location.pathname !== "/oauth/link-callback"
            && sessionStorage.getItem("oidc_state")) {
          forgetPendingOIDCLogin();
          console.warn(`Sign-in at the provider did not complete: ${params.get("error")}`);
          window.history.replaceState({}, "",
            sameOriginPath(sessionStorage.getItem("loom_link_return_url"), window.location.origin) || "/");
        }

        // Modified by cloudsnacks (FORK_PATCHES.md): a tab without a session goes to the provider
        // by itself, once, with `prompt=none`: while the provider still has the person's session
        // it sends them straight back signed in. Not after a sign-out, when the provider must ask.
        if (isExternalOIDC(cfg) && signInByItself(cfg, tokensRef.current !== null)) return;

        // If no Cognito pool and no external IdP, skip auth
        if (!isExternalOIDC(cfg) && (!cfg.user_pool_id || !cognitoClientId(cfg))) {
          setIsLoading(false);
        }
      })
      .catch(() => {
        setIsLoading(false);
      });
  }, [handleOIDCCallback, signInByItself]);

  // Mark loading done once config is loaded (if pool is configured, user must log in)
  useEffect(() => {
    if (config) {
      if (isExternalOIDC(config)) {
        // Modified by cloudsnacks (FORK_PATCHES.md): not while the tab is on its way to the provider.
        if (autoSignInRef.current) return;
        // For external IdP, loading is done after callback handling or immediately if no code
        const params = new URLSearchParams(window.location.search);
        if (!params.get("code") || window.location.pathname === "/oauth/link-callback") {
          setIsLoading(false);
        }
      } else if (config.user_pool_id && cognitoClientId(config)) {
        setIsLoading(false);
      }
    }
  }, [config]);

  // Modified by cloudsnacks (FORK_PATCHES.md): the one refresh at a generic OIDC provider, for the
  // timer and for every request that got a 401. The new access token, or null when the session is
  // over; then the tab goes to the provider, which may still know the person.
  const renewRef = useRef<(() => Promise<string | null>) | null>(null);
  renewRef.current ??= onceAtATime(async () => {
    const current = tokensRef.current;
    const cfg = configRef.current;
    if (!current || !cfg) return null;
    const refreshed = await refreshExternalTokens(current, cfg);
    // Signed out, or signed in anew, while the provider was asked.
    if (tokensRef.current !== current) return tokensRef.current?.accessToken ?? null;
    // At once and not with the next render: the old refresh token must not be sent again.
    tokensRef.current = refreshed;
    setTokens(refreshed);
    setAuthToken(refreshed?.accessToken ?? null);
    if (refreshed) return refreshed.accessToken;
    setUser(null);
    if (signInByItself(cfg, false)) setIsLoading(true);
    return null;
  });

  const scheduleRefresh = useCallback(
    (accessToken: string, refreshToken: string) => {
      if (refreshTimerRef.current) {
        clearTimeout(refreshTimerRef.current);
      }

      try {
        const claims = decodeJwtPayload(accessToken);
        const exp = claims.exp as number;
        const refreshIn = Math.max((exp - Date.now() / 1000 - 60) * 1000, 0);

        const refresh = async () => {
          // Modified by cloudsnacks (FORK_PATCHES.md): the current config, not the one from when
          // the timer was set (null for a session restored on page load), and a refresh at the
          // provider before giving up.
          const config = configRef.current;
          if (!config) return;
          if (isExternalOIDC(config)) {
            try {
              const renewed = await renewRef.current!();
              if (renewed) scheduleRefresh(renewed, tokensRef.current?.refreshToken ?? "");
            } catch {
              if (refreshTimerRef.current) clearTimeout(refreshTimerRef.current);
              refreshTimerRef.current = setTimeout(refresh, REFRESH_AGAIN_MS);
            }
            return;
          }
          try {
            const result = await refreshTokens(
              refreshToken,
              cognitoClientId(config),
              config.region,
            );
            if (result.AuthenticationResult) {
              const newTokens: AuthTokens = {
                idToken: result.AuthenticationResult.IdToken,
                accessToken: result.AuthenticationResult.AccessToken,
                refreshToken: refreshToken,
              };
              setTokens(newTokens);
              setAuthToken(newTokens.accessToken);
              scheduleRefresh(newTokens.accessToken, newTokens.refreshToken);
            }
          } catch {
            setTokens(null);
            setUser(null);
            setAuthToken(null);
          }
        };
        refreshTimerRef.current = setTimeout(refresh, refreshIn);
      } catch {
        // Cannot decode token
      }
    },
    [],
  );

  // Register 401 interceptor
  useEffect(() => {
    setOnUnauthorized(async () => {
      const currentTokens = tokensRef.current;
      const currentConfig = configRef.current;
      if (!currentTokens?.refreshToken || !currentConfig) return null;
      if (isExternalOIDC(currentConfig)) {
        // Only clear session if the token is actually expired — a 401 on a
        // scope-restricted endpoint shouldn't nuke the entire session.
        try {
          const payload = currentTokens.accessToken.split(".")[1] ?? "";
          const claims = JSON.parse(atob(payload));
          // Modified by cloudsnacks (FORK_PATCHES.md): the request may have left with the token
          // before this one, so it is sent once more.
          if (claims.exp && claims.exp > Date.now() / 1000) {
            return currentTokens.accessToken;
          }
        } catch { /* can't verify — clear to be safe */ }
        // Modified by cloudsnacks (FORK_PATCHES.md): try a refresh at the provider first.
        try {
          const renewed = await renewRef.current!();
          if (renewed) scheduleRefresh(renewed, tokensRef.current?.refreshToken ?? "");
          return renewed;
        } catch {
          return null;
        }
      }
      try {
        const result = await refreshTokens(
          currentTokens.refreshToken,
          cognitoClientId(currentConfig),
          currentConfig.region,
        );
        if (result.AuthenticationResult) {
          const newTokens: AuthTokens = {
            idToken: result.AuthenticationResult.IdToken,
            accessToken: result.AuthenticationResult.AccessToken,
            refreshToken: currentTokens.refreshToken,
          };
          setTokens(newTokens);
          setAuthToken(newTokens.accessToken);
          scheduleRefresh(newTokens.accessToken, newTokens.refreshToken);
          return newTokens.accessToken;
        }
      } catch {
        setTokens(null);
        setUser(null);
        setAuthToken(null);
      }
      return null;
    });
    return () => setOnUnauthorized(null);
  }, [scheduleRefresh]);

  // Schedule refresh for restored session tokens
  useEffect(() => {
    if (tokens?.refreshToken && tokens?.accessToken && !refreshTimerRef.current) {
      scheduleRefresh(tokens.accessToken, tokens.refreshToken);
    }
  }, [tokens, scheduleRefresh]);

  const processAuthResult = useCallback(
    (result: CognitoAuthResult) => {
      if (result.AuthenticationResult) {
        const newTokens: AuthTokens = {
          idToken: result.AuthenticationResult.IdToken,
          accessToken: result.AuthenticationResult.AccessToken,
          refreshToken: result.AuthenticationResult.RefreshToken,
        };
        setTokens(newTokens);
        setAuthToken(newTokens.accessToken);

        try {
          const claims = decodeJwtPayload(newTokens.idToken);
          const groups = (claims["cognito:groups"] as string[] | undefined) ?? [];
          setUser({
            sub: claims.sub as string,
            email: claims.email as string | undefined,
            username:
              (claims["cognito:username"] as string) || (claims.sub as string),
            groups,
          });
        } catch {
          setUser({ sub: "unknown" });
        }

        const sessionId = crypto.randomUUID();
        setBrowserSessionId(sessionId);
        try {
          const claims = decodeJwtPayload(newTokens.idToken);
          const username = (claims["cognito:username"] as string) || (claims.sub as string);
          recordLogin(username, sessionId).catch(() => {});
        } catch { /* ignore */ }

        scheduleRefresh(newTokens.accessToken, newTokens.refreshToken);
      }
    },
    [scheduleRefresh],
  );

  const login = useCallback(
    async (username: string, password: string): Promise<CognitoAuthResult> => {
      if (!config) throw new Error("Auth not configured");
      const result = await initiateAuth(
        username,
        password,
        cognitoClientId(config),
        config.region,
      );
      processAuthResult(result);
      return result;
    },
    [config, processAuthResult],
  );

  const loginWithOIDC = useCallback(async () => {
    if (!config) throw new Error("Auth not configured");
    await startOIDCLogin(config);
  }, [config]);

  const completeNewPassword = useCallback(
    async (session: string, username: string, newPassword: string) => {
      if (!config) throw new Error("Auth not configured");
      const result = await respondToNewPasswordChallenge(
        session,
        username,
        newPassword,
        cognitoClientId(config),
        config.region,
      );
      processAuthResult(result);
    },
    [config, processAuthResult],
  );

  const logout = useCallback(() => {
    // Modified by cloudsnacks (FORK_PATCHES.md): extensions end what they keep for the user.
    notifySignOut();
    setTokens(null);
    setUser(null);
    setAuthToken(null);
    setBrowserSessionId(null);
    sessionStorage.removeItem("loom_auth_tokens");
    sessionStorage.removeItem("loom_auth_user");
    if (refreshTimerRef.current) {
      clearTimeout(refreshTimerRef.current);
    }
    Object.keys(sessionStorage)
      .filter((k) => k.startsWith("loom:invokePrompt:"))
      .forEach((k) => sessionStorage.removeItem(k));
    setIsLoading(true);
    fetchAuthConfig().then((cfg) => {
      setConfig(cfg);
      setIsLoading(false);
    }).catch(() => { setIsLoading(false); });
  }, []);

  const logoutIdP = useCallback(() => {
    const currentConfig = configRef.current;
    const idToken = tokens?.idToken;
    logout();
    // Mark that next login should force a fresh prompt
    // Modified by cloudsnacks (FORK_PATCHES.md): in localStorage, so a new tab asks too.
    localStorage.setItem("oidc_force_prompt", "login");
    // Modified by cloudsnacks (FORK_PATCHES.md): a provider other than Okta and Entra ID that
    // names an end_session_endpoint ends its session there. From the login page Loom's own
    // session is usually gone already, so the ID token is a hint only when there still is
    // one, and it goes only to the host that issued it.
    const endSession = currentConfig?.end_session_endpoint;
    if (endSession && isExternalOIDC(currentConfig) && !["okta", "entra_id"].includes(currentConfig!.provider_type!)) {
      const hint = idToken && issuedBySameHost(idToken, endSession) ? idToken : null;
      navigateToExternal(
        endSessionUrl(endSession, currentConfig!.client_id || "", window.location.origin, hint),
        "sign-out URL",
      );
      return;
    }
    if (currentConfig && isExternalOIDC(currentConfig) && currentConfig.issuer_url && idToken) {
      // Only redirect to IdP logout if we have a valid id_token_hint — otherwise the
      // IdP may reject the request (e.g. after authorization server change).
      // issuer_url is server-supplied and becomes a navigation target below.
      const issuer = assertHttpsUrl(currentConfig.issuer_url, "sign-out URL").replace(/\/+$/, "");
      const returnUrl = window.location.origin;
      if (currentConfig.provider_type === "okta") {
        const params = new URLSearchParams({ post_logout_redirect_uri: returnUrl });
        // id_token_hint is the only place a token ever enters a URL, so it
        // goes in the query string of a top-level navigation and lands in
        // browser history and the receiving host's access logs. The host here
        // comes from issuer_url, which security:write controls — so send the
        // hint only to the host that actually issued the token, read from its
        // own iss claim. Allowlisting issuer_url against the deployment's
        // trusted hosts would be circular: that set is built from issuer_url.
        // Without a match we still sign out, just without the hint, which is
        // what the Entra branch below already does.
        if (issuedBySameHost(idToken, issuer)) {
          params.set("id_token_hint", idToken);
        }
        navigateToExternal(`${issuer}/v1/logout?${params.toString()}`, "sign-out URL");
      } else if (currentConfig.provider_type === "entra_id") {
        const params = new URLSearchParams({ post_logout_redirect_uri: returnUrl });
        const authority = issuer.replace(/\/v2\.0$/i, "");
        navigateToExternal(`${authority}/oauth2/v2.0/logout?${params.toString()}`, "sign-out URL");
      }
    }
  }, [tokens, logout]);


  useEffect(() => {
    return () => {
      if (refreshTimerRef.current) {
        clearTimeout(refreshTimerRef.current);
        // Modified by cloudsnacks (FORK_PATCHES.md): forget the cleared timer. React's
        // StrictMode runs this cleanup once after the first mount in development, and a
        // timer left in the ref stopped the refresh from being scheduled again.
        refreshTimerRef.current = null;
      }
    };
  }, []);

  const isCognitoConfigured = Boolean(
    config?.user_pool_id && cognitoClientId(config),
  );
  const isExternalConfigured = isExternalOIDC(config);
  const isConfigured = isCognitoConfigured || isExternalConfigured;

  const scopes = !isConfigured
    ? ALL_SCOPES
    : user?.groups
      ? deriveScopes(user.groups)
      : EMPTY_SCOPES;

  const hasScope = useCallback(
    (scope: Scope) => scopes.has(scope),
    [scopes],
  );

  return (
    <AuthContext.Provider
      value={{
        isAuthenticated: isLoading ? false : isConfigured ? tokens !== null : true,
        isLoading,
        // Modified by cloudsnacks (FORK_PATCHES.md): with no identity provider the backend treats the
        // caller as a super-admin, so the user carries those groups instead of none.
        user: isConfigured ? user : LOCAL_DEV_USER,
        accessToken: tokens?.accessToken ?? null,
        scopes,
        hasScope,
        authConfig: config,
        login,
        loginWithOIDC,
        completeNewPassword,
        logout,
        logoutIdP,
        browserSessionId,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}
