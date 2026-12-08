"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { RefreshCw, Satellite } from "lucide-react";

import { api } from "@/lib/api/client";
import { HEADCOUNT_SYNC_ENDPOINT } from "@/lib/api/endpoints";
import {
  HEADCOUNT_REFRESH_MS, SOURCE_LABELS, SOURCE_TONES, erpCampusOf, runNoteOf, syncAge, syncProblem,
  type HeadcountOverview,
} from "@/lib/headcountSync";
import { errorMessage, formatDateTime, formatDay } from "@/lib/payments";
import Alert from "@/components/ui/Alert";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Skeleton } from "@/components/ui/States";

const fmt = (v: number | null) => (v === null ? "—" : v.toLocaleString("en-IN"));

/**
 * Today's headcount per session from the campus headcount API. Syncs when
 * the page opens and every five minutes while the tab is visible (the API
 * throttles to once a minute per campus and never overwrites a person's
 * counts). `onSynced` lets the page reload its table after new data.
 */
export default function HeadcountSyncPanel({ onSynced }: { onSynced?: () => void }) {
  const [data, setData] = useState<HeadcountOverview | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [, setTick] = useState(0);                   // re-renders "4 min ago"
  const running = useRef(false);
  const onSyncedRef = useRef(onSynced);
  useEffect(() => { onSyncedRef.current = onSynced; }, [onSynced]);

  const sync = useCallback(async () => {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    try {
      const body = await api.post<HeadcountOverview>(HEADCOUNT_SYNC_ENDPOINT);
      setData(body);
      setError("");
      if (body.synced && (body.last_run?.applied ?? 0) > 0) onSyncedRef.current?.();
    } catch (err: unknown) {
      setError(errorMessage(err, "Unable to reach the headcount service."));
    } finally {
      running.current = false;
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    const first = window.setTimeout(() => void sync(), 0);      // today's data as the page opens
    const refresh = window.setInterval(() => {
      if (document.visibilityState === "visible") void sync();
    }, HEADCOUNT_REFRESH_MS);
    const clock = window.setInterval(() => setTick((t) => t + 1), 30_000);
    // Coming back to the tab after a while catches up at once.
    const onVisible = () => {
      if (document.visibilityState === "visible") void sync();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearTimeout(first);
      window.clearInterval(refresh);
      window.clearInterval(clock);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [sync]);

  const state = data?.integration.state;
  const lastSync = data?.integration.last_sync_at ?? null;
  const problem = syncProblem(data);
  const erpCampus = erpCampusOf(data?.last_run ?? null);
  const note = data?.last_run?.status === "SUCCEEDED" ? runNoteOf(data.last_run) : null;

  return (
    <Card className="overflow-hidden" data-headcount-sync>
      <CardHeader icon={Satellite} iconTone="brand" title="Today from the headcount API"
        subtitle={data ? (
          <span>
            {formatDay(data.meal_date)} · {data.campus.name} ({data.campus.code})
            {erpCampus && <> · ERP campus {erpCampus}</>}
          </span>
        ) : "Loading today's headcount…"}
        action={(
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-xs text-slate-500" aria-live="polite" data-last-sync>
              {busy ? "Syncing…" : lastSync
                ? <span title={formatDateTime(lastSync)}>Last sync {syncAge(lastSync)} ({formatDateTime(lastSync)})</span>
                : state === "READY" ? "Not synced yet" : null}
            </span>
            {state === "READY" && (
              <Button size="sm" variant="secondary" loading={busy} icon={<RefreshCw size={14} aria-hidden />}
                onClick={() => void sync()}>Sync now</Button>
            )}
          </div>
        )} />

      <div className="space-y-4 p-5 sm:p-6">
        {error && (
          <Alert tone="error" title="Headcount sync failed">
            {error} Counts already saved are unchanged; it will try again in five minutes.
          </Alert>
        )}
        {state === "NOT_CONFIGURED" && (
          <Alert tone="info" title="Headcount API not connected">
            Headcounts for this campus are entered by hand. A Super Admin can connect the campus headcount API in
            Platform → Integrations.
          </Alert>
        )}
        {state === "DISABLED" && (
          <Alert tone="info" title="Headcount API switched off">
            The headcount API is configured for this campus but switched off, so nothing is fetched.
          </Alert>
        )}
        {problem && (
          <Alert tone="warning" title="The last sync did not complete">
            {problem} Counts already saved are unchanged.
          </Alert>
        )}

        {!data && !error ? (
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4" aria-busy>
            {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-28 rounded-2xl" />)}
          </div>
        ) : data ? (
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {data.sessions.map((s) => (
              <div key={s.session} className="rounded-2xl border border-slate-200 bg-white p-4" data-session={s.session}>
                <div className="flex items-start justify-between gap-2">
                  <p className="font-semibold text-slate-900">{s.label}</p>
                  {s.source && <Badge tone={SOURCE_TONES[s.source]} dot>{SOURCE_LABELS[s.source]}</Badge>}
                </div>
                <p className="mt-2 text-3xl font-semibold tabular-nums text-slate-900">{fmt(s.expected_students)}</p>
                <p className="text-xs text-slate-500">
                  {s.record_id === null ? "No headcount yet" : "Expected students"}
                  {s.expected_total !== null && s.expected_total !== s.expected_students && <> · {fmt(s.expected_total)} with staff and guests</>}
                </p>
                <p className="mt-2 text-xs text-slate-500">
                  {formatDay(s.meal_date)}
                  {s.actual_total !== null && <> · {fmt(s.actual_total)} served</>}
                  {s.record_id !== null && (
                    <> · <Link href={`/dashboard/meals/${s.record_id}`} className="font-medium text-brand-700 hover:underline">Open meal</Link></>
                  )}
                </p>
              </div>
            ))}
          </div>
        ) : null}

        {note && <p className="text-xs text-slate-500">Last sync: {note}</p>}
      </div>
    </Card>
  );
}
