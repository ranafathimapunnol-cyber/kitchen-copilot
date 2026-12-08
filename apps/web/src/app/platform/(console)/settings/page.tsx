import PlatformSettingsPage from "./view";

/** Console pages render only after PlatformShell has confirmed the platform
 * session and that this page belongs to the signed-in account's portal, so
 * there is no instant (pre-session) shell to validate, by design. */
export const instant = false;

export default PlatformSettingsPage;
