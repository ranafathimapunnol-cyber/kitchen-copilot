import { redirect } from "next/navigation";

/** /organisation has one page: its sign-in. */
export default function OrganisationHome() {
  redirect("/organisation/login");
}
