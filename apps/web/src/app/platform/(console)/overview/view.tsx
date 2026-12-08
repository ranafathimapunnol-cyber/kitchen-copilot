"use client";

import { useState } from "react";

import { PLATFORM_API, monthToDate, query, type OrganizationDetail, type Period } from "@/lib/platform";
import { ErrorState, TableSkeleton } from "@/components/ui/States";
import { OrganizationActivity, OrganizationHero } from "@/components/platform/OrganizationSummary";
import { usePlatformUser } from "@/components/platform/PlatformShell";
import { usePlatformGet } from "@/components/platform/parts";

/** Overview (Organisation Admin, 7 Dec 2026): their own organisation only,
 * with its branding and how its campuses are operating. The API scopes the
 * request to the admin's organisation and sends no campus financial figure. */
export default function OverviewPage() {
  const user = usePlatformUser();
  const [period, setPeriod] = useState<Period>(monthToDate());
  const path = user.organization_id ? `${PLATFORM_API}/organizations/${user.organization_id}${query({ ...period })}` : null;
  const { data: org, error, reload } = usePlatformGet<OrganizationDetail>(path);

  if (!user.organization_id) return <ErrorState message="This page is for Organisation Admins." />;
  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!org) return <TableSkeleton rows={6} />;

  return (
    <div className="space-y-6">
      <OrganizationHero org={org} eyebrow="Your organisation" />
      <OrganizationActivity org={org} period={period} onPeriod={setPeriod} campusesHref="/platform/campuses" />
    </div>
  );
}
