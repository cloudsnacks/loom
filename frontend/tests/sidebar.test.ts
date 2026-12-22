// Run with `npm test` (node:test + Node's built-in TypeScript type stripping).
import { test } from "node:test";
import assert from "node:assert/strict";

import {
  initialSidebar,
  isSidebarOpen,
  rememberSidebar,
  setSidebarOpen,
  setWideScreen,
} from "../src/lib/sidebar.ts";

function memoryStorage() {
  const kept = new Map<string, string>();
  return {
    getItem: (key: string) => kept.get(key) ?? null,
    setItem: (key: string, value: string) => void kept.set(key, value),
  };
}

test("by default the sidebar is open on a wide screen and closed on a narrow one", () => {
  assert.equal(isSidebarOpen(initialSidebar(true, memoryStorage())), true);
  assert.equal(isSidebarOpen(initialSidebar(false, memoryStorage())), false);
});

test("it opens and closes at either width", () => {
  for (const wide of [true, false]) {
    const start = initialSidebar(wide, memoryStorage());
    const closed = setSidebarOpen(start, false);
    assert.equal(isSidebarOpen(closed), false);
    assert.equal(isSidebarOpen(setSidebarOpen(closed, true)), true);
  }
});

test("the choice on a wide screen survives a reload, both ways", () => {
  const storage = memoryStorage();
  const collapsed = setSidebarOpen(initialSidebar(true, storage), false);
  rememberSidebar(collapsed, storage);
  assert.equal(isSidebarOpen(initialSidebar(true, storage)), false);

  rememberSidebar(setSidebarOpen(collapsed, true), storage);
  assert.equal(isSidebarOpen(initialSidebar(true, storage)), true);
});

test("opening and closing on a narrow screen leaves the wide choice alone", () => {
  const storage = memoryStorage();
  const opened = setSidebarOpen(initialSidebar(false, storage), true);
  rememberSidebar(setSidebarOpen(opened, false), storage);
  assert.equal(isSidebarOpen(initialSidebar(true, storage)), true);
});

test("a sidebar open over the page is closed after the screen was wide", () => {
  const opened = setSidebarOpen(initialSidebar(false, memoryStorage()), true);
  const wide = setWideScreen(opened, true);
  assert.equal(isSidebarOpen(wide), true);
  assert.equal(isSidebarOpen(setWideScreen(wide, false)), false);
});
