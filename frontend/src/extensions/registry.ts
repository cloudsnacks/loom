/**
 * The frontend extension registry.
 *
 * A build that adds to Loom (pages, navigation, branding) does it by
 * registering an extension instead of editing Loom's components. The app
 * shell reads the registry where it renders the sidebar, the page area and
 * the logo, and named slots let a component accept contributions at a point
 * it chooses (see ExtensionSlot).
 *
 * Extensions are registered from `src/extensions/installed.ts`, which a build
 * replaces with its own module (see vite.config.ts).
 */
import type { ComponentType } from "react";

export type NavSection = "home" | "build" | "operate" | "system";

export interface NavItemExtension {
  /** Unique within its extension. */
  id: string;
  section: NavSection;
  label: string;
  icon: ComponentType<{ className?: string }>;
  /** Shown when the user has any of these scopes; always shown when omitted. */
  scopes?: string[];
  page: ComponentType;
  /**
   * The app opens on this page instead of Loom's own choice, for a user who may see it. In the
   * home section the item then comes before Loom's own. With several, the first one registered.
   */
  home?: boolean;
  /** The page gets the whole main area, without the shell's padding and width limit. */
  fill?: boolean;
  /**
   * Whether this installation has what the page needs; an item that says no, or fails, is left
   * out. The app renders once every item has answered, so the answer must come quickly.
   */
  available?: () => Promise<boolean>;
}

export interface Branding {
  name: string;
  logoLight: string;
  logoDark: string;
  /** Replaces the page's icon when set. */
  favicon?: string;
}

// Slot components take whatever props the host component passes at that slot.
export type SlotComponent = ComponentType<any>;

export interface Extension {
  id: string;
  navItems?: NavItemExtension[];
  slots?: Record<string, SlotComponent>;
  branding?: Partial<Branding>;
  /**
   * Called when the user signs out, also when their session had ended before. Signing out does
   * not wait for it, and may leave the page at once: a request needs `keepalive`.
   */
  onSignOut?: () => void | Promise<void>;
}

/** A registered navigation item, with the key the app shell selects it by. */
export interface RegisteredNavItem extends NavItemExtension {
  key: ExtensionPageKey;
}

export type ExtensionPageKey = `ext:${string}`;

export const DEFAULT_BRANDING: Branding = {
  name: "Loom",
  logoLight: "/assets/loom_light_alt.png",
  logoDark: "/assets/loom_dark_alt.png",
};

const extensions: Extension[] = [];
const unavailable = new Set<ExtensionPageKey>();

export function registerExtension(extension: Extension): void {
  if (extensions.some((e) => e.id === extension.id)) {
    throw new Error(`An extension with id "${extension.id}" is already registered`);
  }
  extensions.push(extension);
}

/** Remove every extension; for tests. */
export function resetExtensions(): void {
  extensions.length = 0;
  unavailable.clear();
}

/** Asks the items that have a condition whether they are available. Call before rendering. */
export async function resolveAvailability(): Promise<void> {
  await Promise.all(
    getNavItems().map(async (item) => {
      if (!item.available) return;
      try {
        if (await item.available()) return;
      } catch {
        // Not available either.
      }
      unavailable.add(item.key);
    }),
  );
}

export function getNavItems(section?: NavSection): RegisteredNavItem[] {
  return extensions
    .flatMap((ext) =>
      (ext.navItems ?? []).map((item) => ({ ...item, key: `ext:${ext.id}:${item.id}` as ExtensionPageKey })),
    )
    .filter((item) => (!section || item.section === section) && !unavailable.has(item.key));
}

/** The items a user with these scopes sees. */
export function getVisibleNavItems(hasScope: (scope: string) => boolean, section?: NavSection): RegisteredNavItem[] {
  return getNavItems(section).filter((item) => !item.scopes || item.scopes.some(hasScope));
}

/** The page the app opens on for this user, or null for Loom's own choice. */
export function getHomePage(hasScope: (scope: string) => boolean): ExtensionPageKey | null {
  return getVisibleNavItems(hasScope).find((item) => item.home)?.key ?? null;
}

export function isExtensionPageKey(value: string): value is ExtensionPageKey {
  return value.startsWith("ext:");
}

export function getNavItem(key: string): RegisteredNavItem | null {
  return getNavItems().find((item) => item.key === key) ?? null;
}

/** Tells every extension that the user signs out. One that throws or hangs does not stop it. */
export function notifySignOut(): void {
  for (const ext of extensions) {
    void (async () => ext.onSignOut?.())().catch((e) => console.error(`Extension "${ext.id}" failed on sign-out:`, e));
  }
}

/** Loom's branding with every extension's overrides applied in registration order. */
export function getBranding(): Branding {
  return extensions.reduce<Branding>((acc, ext) => ({ ...acc, ...ext.branding }), DEFAULT_BRANDING);
}

/** The components registered for a slot, in registration order. */
export function getSlotComponents(name: string): SlotComponent[] {
  return extensions.flatMap((ext) => (ext.slots?.[name] ? [ext.slots[name]] : []));
}
