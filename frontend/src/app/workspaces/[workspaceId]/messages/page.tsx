import { Messages } from "@/components/chat/messages";

export default async function MessagesPage({
  searchParams,
}: {
  searchParams: Promise<{ channel?: string; thread?: string; message?: string }>;
}) {
  const query = await searchParams;
  return (
    <Messages
      channelId={typeof query.channel === "string" ? query.channel : undefined}
      root={typeof query.thread === "string" ? query.thread : undefined}
      focus={typeof query.message === "string" ? query.message : undefined}
    />
  );
}
