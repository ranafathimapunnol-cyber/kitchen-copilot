"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

import { CONSOLE_HOME, portalOf } from "@/lib/platformPortal";
import { usePlatformUser } from "@/components/platform/PlatformShell";

/** /platform opens each account's own home: Organisations for a Platform
 * Super Admin, Overview for an Organisation Admin. */
export default function PlatformHome() {
  const user = usePlatformUser();
  const router = useRouter();
  useEffect(() => { router.replace(CONSOLE_HOME[portalOf(user)]); }, [router, user]);
  return null;
}
