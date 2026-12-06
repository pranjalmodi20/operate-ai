import { MeetingsLibrary } from "@/components/meetings/meetings-library";

export default async function MeetingsPage({
  searchParams,
}: {
  searchParams: Promise<{ meeting?: string }>;
}) {
  const { meeting } = await searchParams;
  const id = typeof meeting === "string" && /^[0-9a-f-]{36}$/i.test(meeting) ? meeting : undefined;
  return <MeetingsLibrary initialMeeting={id} key={id ?? "all"} />;
}
