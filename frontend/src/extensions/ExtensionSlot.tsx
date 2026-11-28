import { getSlotComponents } from "@/extensions/registry";

/** Renders every component extensions registered for `name`, passing `props` to each. */
export function ExtensionSlot({ name, props }: { name: string; props?: Record<string, unknown> }) {
  return (
    <>
      {getSlotComponents(name).map((Component, i) => (
        <Component key={i} {...props} />
      ))}
    </>
  );
}
