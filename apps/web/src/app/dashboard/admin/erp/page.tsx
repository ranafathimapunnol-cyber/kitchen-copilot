"use client";

import { useEffect, useState } from "react";
import { PlugZap } from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage, formatDateTime } from "@/lib/payments";
import InfoList from "@/components/admin/InfoList";
import Alert from "@/components/ui/Alert";
import Badge from "@/components/ui/Badge";
import { Card, CardHeader } from "@/components/ui/Card";
import PageHeader from "@/components/ui/PageHeader";
import { ErrorState, Skeleton } from "@/components/ui/States";

type Erp = {
  provider: string; connected: boolean; headcount_source: string; note: string;
  state?: string; last_sync_at?: string | null; last_sync_status?: string | null;
};

/** Administration: this campus's headcount API status (read-only; a Super Admin connects it). */
export default function ErpIntegrationPage() {
  const [data, setData] = useState<Erp | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api.get<Erp>("/api/operations/admin/erp").then(setData).catch((err: unknown) => setError(errorMessage(err, "Unable to load the ERP status.")));
  }, []);
  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Administration" icon={PlugZap} title="ERP Integration"
        description="Where headcounts come from. A Super Admin connects the campus headcount API in the platform console." />
      {error ? <ErrorState message={error} /> : !data ? <Skeleton className="h-48 rounded-2xl" /> : (
        <>
          <Alert tone={data.connected ? "success" : "warning"} title={data.connected ? "Headcount API connected" : "No headcount API is connected"}>{data.note}</Alert>
          <Card>
            <CardHeader icon={PlugZap} title="Connection" />
            <InfoList rows={[
              ["Status", <Badge key="c" tone={data.connected ? "success" : "warning"} dot>{data.connected ? "Connected" : "Not connected"}</Badge>],
              ["Provider", data.provider === "MOCK" ? "Mock data (demonstration only)" : data.provider === "HEADCOUNT_API" ? "Campus headcount API" : data.provider],
              ["Headcount source", data.headcount_source],
              ["Last sync", data.last_sync_at ? `${formatDateTime(data.last_sync_at)} · ${(data.last_sync_status ?? "").toLowerCase()}` : "Never"],
            ]} />
          </Card>
        </>
      )}
    </div>
  );
}
