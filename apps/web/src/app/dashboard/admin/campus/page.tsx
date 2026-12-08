"use client";

import { useEffect, useState } from "react";
import { Building2 } from "lucide-react";

import { api } from "@/lib/api/client";
import { useCampusMedia } from "@/lib/campusMedia";
import { formatRole } from "@/lib/navigation";
import { errorMessage, formatDay } from "@/lib/payments";
import InfoList from "@/components/admin/InfoList";
import Badge from "@/components/ui/Badge";
import { Card, CardHeader } from "@/components/ui/Card";
import PageHeader from "@/components/ui/PageHeader";
import { ErrorState, Skeleton } from "@/components/ui/States";

type Campus = { name: string; code: string; is_active: boolean; active_users: Record<string, number>; timezone: string; today: string };

/** Administration: the campus record (read-only; set up by the platform administrator). */
export default function CampusSettingsPage() {
  const [data, setData] = useState<Campus | null>(null);
  const [error, setError] = useState("");
  const { logo, photo } = useCampusMedia();
  useEffect(() => {
    api.get<Campus>("/api/operations/admin/campus").then(setData).catch((err: unknown) => setError(errorMessage(err, "Unable to load the campus.")));
  }, []);
  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Administration" icon={Building2} title="Campus Settings"
        description="Your campus as set up by the platform administrator. Name, code, logo and photo are changed on the platform console." />
      {error ? <ErrorState message={error} /> : !data ? <Skeleton className="h-64 rounded-2xl" /> : (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
          <Card>
            <CardHeader icon={Building2} title={data.name} subtitle={`Campus code ${data.code}`} />
            <InfoList rows={[
              ["Status", <Badge key="s" tone={data.is_active ? "success" : "neutral"} dot>{data.is_active ? "Active" : "Inactive"}</Badge>],
              ["Calendar", data.timezone],
              ["Today", formatDay(data.today)],
              ...Object.entries(data.active_users).map(([role, n]) => [`Active ${formatRole(role)} accounts`, String(n)] as [string, string]),
            ]} />
          </Card>
          <Card>
            <CardHeader icon={Building2} title="Logo and photo" />
            <div className="grid grid-cols-2 gap-3 border-t border-slate-100 p-4">
              {[["Logo", logo], ["Photo", photo]].map(([label, src]) => (
                <figure key={label} className="space-y-1.5">
                  <div className="flex aspect-square items-center justify-center overflow-hidden rounded-xl border border-slate-200 bg-slate-50">
                    {/* eslint-disable-next-line @next/next/no-img-element -- authenticated API image */}
                    {src ? <img src={src} alt={`Campus ${label?.toLowerCase()}`} className="h-full w-full object-contain p-2" /> : <span className="text-xs text-slate-400">Not set</span>}
                  </div>
                  <figcaption className="text-xs text-slate-500">{label}</figcaption>
                </figure>
              ))}
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}
