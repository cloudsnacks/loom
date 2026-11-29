import { useEffect, useState } from "react";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useTimezone } from "@/contexts/TimezoneContext";
import { formatTimestamp } from "@/lib/format";
import { listRegistryEvents } from "@/api/registryEvents";
import { actionLabel, actorLabel, eventTime, type RegistryEvent } from "@/lib/registryEvents";

interface RegistryHistoryProps {
  /** Only this record's events; every record's, deleted ones included, when omitted. */
  recordId?: string;
  /** Changes when something happened, so the list is read again. */
  refreshKey?: string | number;
}

/** Who did what to registry records. Renders nothing when the registry keeps no trail here. */
export function RegistryHistory({ recordId, refreshKey }: RegistryHistoryProps) {
  const { timezone } = useTimezone();
  const [events, setEvents] = useState<RegistryEvent[]>([]);

  useEffect(() => {
    let current = true;
    listRegistryEvents(recordId)
      .then((loaded) => { if (current) setEvents(loaded); })
      .catch(() => { if (current) setEvents([]); });
    return () => { current = false; };
  }, [recordId, refreshKey]);

  if (events.length === 0) return null;

  return (
    <div className="space-y-2">
      <div className="text-sm font-medium">Registry history</div>
      <div className="rounded border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="text-xs">When</TableHead>
              {!recordId && <TableHead className="text-xs">Record</TableHead>}
              <TableHead className="text-xs">What</TableHead>
              <TableHead className="text-xs">By</TableHead>
              <TableHead className="text-xs">Reason</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {events.map((event) => (
              <TableRow key={event.id}>
                <TableCell className="text-xs text-muted-foreground whitespace-nowrap">
                  {formatTimestamp(eventTime(event), timezone)}
                </TableCell>
                {!recordId && <TableCell className="text-xs">{event.record_name}</TableCell>}
                <TableCell className="text-xs">{actionLabel(event.action)}</TableCell>
                <TableCell className="text-xs">{actorLabel(event)}</TableCell>
                <TableCell className="text-xs text-muted-foreground">{event.reason ?? "—"}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}
