/** Tailwind's `md` breakpoint: from here on the sidebar stands beside the page instead of over it. */
export const WIDE_SCREEN = "(min-width: 48rem)";

const COLLAPSED_KEY = "loom:sidebarCollapsed";

export interface SidebarState {
  wide: boolean;
  /** The choice on a wide screen, remembered across reloads. */
  collapsed: boolean;
  /** Whether the sidebar is open over the page on a narrow screen. */
  drawer: boolean;
}

export function initialSidebar(wide: boolean, storage: Pick<Storage, "getItem">): SidebarState {
  return { wide, collapsed: storage.getItem(COLLAPSED_KEY) === "true", drawer: false };
}

export function isSidebarOpen(state: SidebarState): boolean {
  return state.wide ? !state.collapsed : state.drawer;
}

export function setSidebarOpen(state: SidebarState, open: boolean): SidebarState {
  return state.wide ? { ...state, collapsed: !open } : { ...state, drawer: open };
}

export function setWideScreen(state: SidebarState, wide: boolean): SidebarState {
  return { ...state, wide, drawer: false };
}

export function rememberSidebar(state: SidebarState, storage: Pick<Storage, "setItem">): void {
  storage.setItem(COLLAPSED_KEY, String(state.collapsed));
}
