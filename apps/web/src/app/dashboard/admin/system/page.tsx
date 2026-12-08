"use client";

import { useEffect, useState } from "react";
import { Settings } from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage } from "@/lib/payments";
import InfoList from "@/components/admin/InfoList";
import Badge from "@/components/ui/Badge";
import { Card, CardHeader } from "@/components/ui/Card";
import PageHeader from "@/components/ui/PageHeader";
import { ErrorState, Skeleton } from "@/components/ui/States";

type System = { app_version: string; database_revision: string | null; copilot_enabled: boolean; email_configured: boolean;
  attachment_storage: string; system_tasks_enabled: boolean; system_task_interval_minutes: number };

const onOff = (on: boolean, yes = "On", no = "Off") => <Badge tone={on ? "success" : "neutral"} dot>{on ? yes : no}</Badge>;

/** Administration: how this server is set up (read-only; changed in the server configuration). */
export default function SystemSettingsPage() {
  const [data, setData] = useState<System | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api.get<System>("/api/operations/admin/system").then(setData).catch((err: unknown) => setError(errorMessage(err, "Unable to load the settings.")));
  }, []);
  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Administration" icon={Settings} title="System Settings"
        description="How this server is set up. These are changed in the server configuration, not here." />
      {error ? <ErrorState message={error} /> : !data ? <Skeleton className="h-64 rounded-2xl" /> : (
        <Card>
          <CardHeader icon={Settings} title="Server" />
          <InfoList rows={[
            ["Kitchen Copilot (AI)", onOff(data.copilot_enabled, "Enabled", "Disabled")],
            ["Outgoing email", onOff(data.email_configured, "Configured", "Not configured")],
            ["System-generated tasks", <span key="t">{onOff(data.system_tasks_enabled)} <span className="ml-1 text-xs font-normal text-slate-500">rechecked every {data.system_task_interval_minutes} min</span></span>],
            ["Attachment storage", data.attachment_storage],
            ["Application version", data.app_version],
            ["Database revision", data.database_revision ?? "—"],
          ]} />
        </Card>
      )}
    </div>
  );
}
