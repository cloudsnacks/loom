/**
 * What a build that has a shell of its own around Loom's pages tells them: the
 * product's name and logo, and what to do when the user signs out. It calls
 * registerExtension before it renders.
 */
export interface Branding {
  name: string;
  logoLight: string;
  logoDark: string;
}

export interface Extension {
  id: string;
  branding?: Partial<Branding>;
  /**
   * Called when the user signs out, also when their session had ended before. Signing out does
   * not wait for it, and may leave the page at once: a request needs `keepalive`.
   */
  onSignOut?: () => void | Promise<void>;
}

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
