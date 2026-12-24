/**
 * The automatic sign-in at an OIDC provider on a page load that has no session.
 *
 * A person who signed in before, and did not sign out, is sent to the provider with
 * `prompt=none`: it sends them straight back with a code while it still has their session, and
 * with an error otherwise, after which the login page is shown. Each browser tab tries once.
 *
 * Kept free of React and the API client so it runs under `npm test`.
 */

/** sessionStorage: this tab has made its automatic attempt. Cleared when a sign-in succeeds. */
export const AUTO_SIGN_IN_KEY = "oidc_auto_signin";

export interface SignInState {
  /** Tokens were restored in this tab. */
  signedIn: boolean;
  /** This tab already tried. */
  attempted: boolean;
  /** The person signed out, so the next sign-in is by hand and the provider asks again. */
  signedOut: boolean;
  pathname: string;
  search: string;
}

/** Whether to send the person to the provider now, without a press. */
export function shouldAutoSignIn(state: SignInState): boolean {
  if (state.signedIn || state.attempted || state.signedOut) return false;
  if (state.pathname === "/oauth/link-callback") return false;
  const params = new URLSearchParams(state.search);
  return !params.has("code") && !params.has("error");
}

/**
 * `path` as a path on `origin`, or null when it would lead anywhere else.
 *
 * The path is given to `location.replace`, which takes `//evil.example/x` (the pathname of
 * `https://kattle.example//evil.example/x`, which a server that serves the app for every path
 * accepts) and `https://evil.example` as other sites. Checked when the path is recorded and again
 * when it is read, since storage may hold an older value.
 */
export function sameOriginPath(path: string | null, origin: string): string | null {
  if (!path) return null;
  let url: URL;
  try {
    url = new URL(path, origin);
  } catch {
    return null;
  }
  if (url.origin !== origin) return null;
  // `/.//evil.example/x` is on this origin, but its pathname, `//evil.example/x`, is not.
  if (url.pathname.startsWith("//")) return null;
  return `${url.pathname}${url.search}${url.hash}`;
}

/**
 * Where to come back to after the round trip through the provider: the page the person was on,
 * with its query and fragment. Null on the provider's own callback paths, which would send the
 * browser round again, and for a location that would leave the site.
 */
export function returnPathFor(location: { origin: string; pathname: string; search: string; hash: string }): string | null {
  if (location.pathname.startsWith("/oauth/")) return null;
  return sameOriginPath(`${location.pathname}${location.search}${location.hash}`, location.origin);
}
