import PlatformSignIn from "@/components/platform/PlatformSignIn";

/** Platform administrators only (all organisations). Organisation Admins
 * use /organisation/login; campus users use /login. */
export default function PlatformLoginPage() {
  return <PlatformSignIn portal="platform" />;
}
