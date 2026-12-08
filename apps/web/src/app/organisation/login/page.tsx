import PlatformSignIn from "@/components/platform/PlatformSignIn";

/** Organisation Admins only: the same platform session, scoped by the API to
 * the Owner's organisation. Platform administrators use /platform/login. */
export default function OrganisationLoginPage() {
  return <PlatformSignIn portal="organisation" />;
}
