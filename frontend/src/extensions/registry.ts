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

export function registerExtension(extension: Extension): void {
  if (extensions.some((e) => e.id === extension.id)) {
    throw new Error(`An extension with id "${extension.id}" is already registered`);
  }
  extensions.push(extension);
}

/** Remove every extension; for tests. */
export function resetExtensions(): void {
  extensions.length = 0;
}

export function getNavItems(section?: NavSection): RegisteredNavItem[] {
  return extensions.flatMap((ext) =>
    (ext.navItems ?? [])
      .filter((item) => !section || item.section === section)
      .map((item) => ({ ...item, key: `ext:${ext.id}:${item.id}` as ExtensionPageKey })),
  );
}

export function isExtensionPageKey(value: string): value is ExtensionPageKey {
  return value.startsWith("ext:");
}

export function getPage(key: string): ComponentType | null {
  return getNavItems().find((item) => item.key === key)?.page ?? null;
}

/** Loom's branding with every extension's overrides applied in registration order. */
export function getBranding(): Branding {
  return extensions.reduce<Branding>((acc, ext) => ({ ...acc, ...ext.branding }), DEFAULT_BRANDING);
}

/** The components registered for a slot, in registration order. */
export function getSlotComponents(name: string): SlotComponent[] {
  return extensions.flatMap((ext) => (ext.slots?.[name] ? [ext.slots[name]] : []));
}
