import Link from "next/link";
import { agents } from "@/data/agents";
import { botsByTask } from "@/data/bots";
import type { Task, TaskStatus, TaskWithContext } from "@/data/tasks";

const today: Record<TaskStatus, string> = {
  manual: "By hand",
  partly: "Partly automated",
  automated: "Already automated",
  outsourced: "By an outside team",
};

const automatedBy: Record<string, string> = {
  RPA: "A bot does it on the website",
  EPICOMS: "EPICOMS does it by itself",
  "Supplier portal": "It happens in the supplier portal",
  "EPICOMS and supplier portal": "EPICOMS and the supplier portal do it",
  Excel: "An Excel tool prepares it",
  "C&F agent": "The C&F agent enters it",
  "C&F portal": "It goes through the C&F portal",
  "Insurance system": "The insurance system handles it",
  "EPICOMS and RPA": "EPICOMS and a bot do it together",
  "RPA and EPICOMS": "EPICOMS and a bot do it together",
};

function whatChanges(task: Task) {
  switch (task.kind) {
    case "automated":
      return "Nothing. It already runs by itself";
    case "people":
      return "A person keeps doing it";
    case "ending":
      return task.note ?? "This task ends";
    case "planned":
      return automatedBy[task.automatedBy ?? ""] ?? "It will be automated";
  }
}

function timeSpent(fte: number | null) {
  if (fte === null) return "Time not measured";
  if (fte === 0) return "Takes almost no time";
  if (fte < 1) return `Takes ${Math.round(fte * 100)}% of one person’s time`;
  return `Takes ${fte} people, full time`;
}

const link =
  "inline-flex min-h-8 items-center underline decoration-edge underline-offset-[0.3em] transition-colors hover:decoration-cyan";

/** Opens under a flow: how the task is done today, what changes, and who looks after it. */
export function TaskInfo({ task }: { task: TaskWithContext }) {
  const agent = agents.find((item) => item.id === task.agent);
  const bot = botsByTask.get(task.id);

  return (
    <div className="col-span-full grid grid-rows-[1fr] transition-[grid-template-rows,opacity] duration-500 ease-swiss starting:grid-rows-[0fr] starting:opacity-0">
      <div className="overflow-hidden">
        <div className="grid gap-x-8 gap-y-5 rounded-xl bg-panel px-5 py-5.5 min-[480px]:grid-cols-2 md:grid-cols-[minmax(0,1.3fr)_repeat(3,minmax(0,1fr))] md:px-7 md:py-6.5">
          <div className="min-[480px]:col-span-full md:col-span-1">
            <h3 className="heading text-[1.5rem]">{task.name}</h3>
            <p className="mt-2.5 text-small text-dim">In the deck: {task.deckName}</p>
          </div>
          <Fact label="Today" value={today[task.status]}>
            {timeSpent(task.fte)}
          </Fact>
          <Fact label="What changes" value={whatChanges(task)}>
            {task.kind !== "ending" && task.note}
            {bot && (
              <Link href={`/process-flows/${bot.id}`} className={link}>
                See the bot
              </Link>
            )}
          </Fact>
          {agent && (
            <Fact
              label="Looked after by"
              value={
                <Link href={`/virtual-staff?agent=${agent.id}`} className={link}>
                  {agent.shortName} agent
                </Link>
              }
            />
          )}
        </div>
      </div>
    </div>
  );
}

function Fact({
  label,
  value,
  children,
}: {
  label: string;
  value: React.ReactNode;
  children?: React.ReactNode;
}) {
  return (
    <dl>
      <dt className="mb-1 text-small text-dim">{label}</dt>
      <dd className="text-[1.0625rem] leading-[1.4] font-[550]">{value}</dd>
      {children && (
        <dd className="mt-1 flex flex-col items-start text-small text-soft">{children}</dd>
      )}
    </dl>
  );
}
