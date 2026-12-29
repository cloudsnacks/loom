import { useEffect, useState } from "react";
import { usageInUse } from "@/api/backends";

/** False until the backend has said that an agent here reports its usage. */
export function useUsageInUse(): boolean {
  const [inUse, setInUse] = useState(false);
  useEffect(() => { usageInUse().then(setInUse).catch(() => setInUse(false)); }, []);
  return inUse;
}
