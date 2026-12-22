import { redirect } from "next/navigation";

// This tab was taken out of the menu (23 Dec 2026). Old links open the patient's overview instead of an empty page.
// The work behind it goes on: the Monitoring agent still runs in every assessment.
export default async function RemovedTab({ params }: { params: Promise<{ id: string }> }) {
  redirect(`/patient/${encodeURIComponent((await params).id)}`);
}
