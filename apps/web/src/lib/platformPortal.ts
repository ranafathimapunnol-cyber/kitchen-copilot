/** Sign-in entry pages (7 Dec 2026): Platform Super Admins, Organisation
 * Admins and campus users each have their own. Both platform pages use the
 * same platform session; only the page differs. No path aliases, so the unit
 * tests can import this. */

export type Portal = "platform" | "organisation";

export const PORTAL_LOGIN: Record<Portal, string> = {
  platform: "/platform/login",
  organisation: "/organisation/login",
};

/** Where each account lands after sign-in (7 Dec 2026): Platform Super
 * Admins on Organisations, Organisation Admins on their Overview. */
export const CONSOLE_HOME: Record<Portal, string> = {
  platform: "/platform/organizations",
  organisation: "/platform/overview",
};

/** The console sections each account may open. Anything else sends them to
 * their home page. The API enforces access; this only keeps the screens tidy. */
const SECTIONS: Record<Portal, string[]> = {
  platform: ["/platform/organizations", "/platform/campuses", "/platform/health", "/platform/settings"],
  organisation: ["/platform/overview", "/platform/campuses", "/platform/settings"],
};

export function allowedPath(portal: Portal, pathname: string): boolean {
  return SECTIONS[portal].some((p) => pathname === p || pathname.startsWith(`${p}/`));
}

/** The only pages a password link may send someone to afterwards. */
export const SIGN_IN_PAGES = ["/login", PORTAL_LOGIN.platform, PORTAL_LOGIN.organisation] as const;

/** Remembered in this browser so an expired session returns to the right
 * page. Not a secret and never trusted for access: the API decides that. */
export const PORTAL_HINT_KEY = "kc.platform.portal";

export function portalOf(user: { organization_id: number | null }): Portal {
  return user.organization_id ? "organisation" : "platform";
}

/** The sign-in page for a remembered portal; the platform page by default. */
export function loginPathFor(hint: string | null | undefined): string {
  return hint === "organisation" ? PORTAL_LOGIN.organisation : PORTAL_LOGIN.platform;
}

/** A sign-in page named by the API, or the campus page when it is not one of
 * the known pages (never an arbitrary redirect). */
export function safeSignInPath(path: unknown): string {
  return typeof path === "string" && (SIGN_IN_PAGES as readonly string[]).includes(path) ? path : "/login";
}

export function readPortalHint(): string | null {
  try {
    return window.localStorage.getItem(PORTAL_HINT_KEY);
  } catch {
    return null;
  }
}

export function rememberPortal(portal: Portal): void {
  try {
    window.localStorage.setItem(PORTAL_HINT_KEY, portal);
  } catch {
    // Private windows may refuse storage; the default page is then used.
  }
}
