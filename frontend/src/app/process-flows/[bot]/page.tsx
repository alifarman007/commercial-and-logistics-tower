import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { bots } from "@/data/bots";
import { BotDetail } from "@/features/process-flows/bot-detail";

type Props = PageProps<"/process-flows/[bot]">;

const findBot = (id: string) => bots.find((bot) => bot.id === id);

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  return { title: findBot((await params).bot)?.name ?? "Process flows" };
}

export default async function BotPage({ params }: Props) {
  const bot = findBot((await params).bot);
  if (!bot) notFound();
  await connection(); // the chosen step is in the address, so the page is made per request
  return <BotDetail key={bot.id} botId={bot.id} />;
}
