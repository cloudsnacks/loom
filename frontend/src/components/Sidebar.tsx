/**
 * The app shell's sidebar. On a wide screen it stands beside the page and can be collapsed; on a
 * narrow one it opens over the page and closes when an item in its <nav> is chosen. While it is
 * closed, a strip with the menu button takes its place: along the top on a narrow screen, down the
 * side on a wide one.
 */
import { useEffect, useRef, useState, type MouseEvent, type ReactNode } from "react";
import { Menu, PanelLeftClose } from "lucide-react";
import { Dialog } from "radix-ui";
import { useTranslation } from "react-i18next";

import { buttonVariants } from "@/components/ui/button";
import {
  initialSidebar,
  isSidebarOpen,
  rememberSidebar,
  setSidebarOpen,
  setWideScreen,
  WIDE_SCREEN,
} from "@/lib/sidebar";
import { cn } from "@/lib/utils";

export function Sidebar({ logo, children }: { logo: ReactNode; children: ReactNode }) {
  const { t } = useTranslation();
  const [state, setState] = useState(() => initialSidebar(window.matchMedia(WIDE_SCREEN).matches, localStorage));
  const open = isSidebarOpen(state);
  const menuButton = useRef<HTMLButtonElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const moveFocus = useRef(false);

  useEffect(() => {
    const query = window.matchMedia(WIDE_SCREEN);
    const update = () => setState((s) => setWideScreen(s, query.matches));
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    if (!moveFocus.current) return;
    moveFocus.current = false;
    (open ? closeButton : menuButton).current?.focus();
  }, [open]);

  const change = (next: boolean) => {
    const changed = setSidebarOpen(state, next);
    rememberSidebar(changed, localStorage);
    // On a narrow screen the dialog moves the focus.
    moveFocus.current = state.wide;
    setState(changed);
  };

  const content = (
    <>
      <div className="flex items-center justify-between gap-1 border-b py-4 pl-4 pr-1">
        <div className="min-w-0 [&_img]:object-contain [&_img]:object-left">{logo}</div>
        <button
          ref={closeButton}
          type="button"
          className={buttonVariants({ variant: "ghost", size: "icon", className: "text-muted-foreground" })}
          aria-label={t("nav.closeSidebar")}
          title={t("nav.closeSidebar")}
          aria-expanded
          onClick={() => change(false)}
        >
          <PanelLeftClose />
        </button>
      </div>
      {children}
    </>
  );

  const strip = (
    <div className="flex shrink-0 items-center gap-1 border-b bg-card px-1 md:flex-col md:border-r md:border-b-0 md:px-0.5 md:py-2">
      <button
        ref={menuButton}
        type="button"
        className={cn(buttonVariants({ variant: "ghost", size: "icon" }), "size-11 md:size-9")}
        aria-label={t("nav.openSidebar")}
        title={t("nav.openSidebar")}
        aria-expanded={open}
        onClick={() => change(true)}
      >
        <Menu className="size-5" />
      </button>
      <div className="md:hidden [&_img]:h-8">{logo}</div>
    </div>
  );

  if (state.wide) {
    if (!open) return strip;
    return <aside className="flex h-full w-56 shrink-0 flex-col overflow-y-auto border-r bg-card">{content}</aside>;
  }

  const closeOnChoice = (event: MouseEvent) => {
    if ((event.target as Element).closest("nav button")) change(false);
  };

  return (
    <Dialog.Root open={open} onOpenChange={change}>
      {strip}
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/50 motion-safe:data-[state=closed]:animate-out motion-safe:data-[state=closed]:fade-out-0 motion-safe:data-[state=open]:animate-in motion-safe:data-[state=open]:fade-in-0" />
        <Dialog.Content
          aria-describedby={undefined}
          className="fixed inset-y-0 left-0 z-50 flex w-64 max-w-[85vw] flex-col overflow-y-auto border-r bg-card outline-none motion-safe:data-[state=closed]:animate-out motion-safe:data-[state=closed]:slide-out-to-left motion-safe:data-[state=open]:animate-in motion-safe:data-[state=open]:slide-in-from-left"
          onClick={closeOnChoice}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            menuButton.current?.focus();
          }}
        >
          <Dialog.Title className="sr-only">{t("nav.sidebar")}</Dialog.Title>
          {content}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
