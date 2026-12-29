import type { Route } from "next";
import { agents, type AgentId } from "@/data/agents";
import { stages, type OrderFile } from "@/data/files";
import { areas, tasks, type TaskWithContext } from "@/data/tasks";
import type { Run } from "@/features/process-flows/engine";
import { withParents } from "./graph";

// Answers a question from what is on the page. When the search service is ready, it takes the place
// of `ask`, and the page stays the same.

export type Tone = "stop" | "live" | "ok" | "plan" | "quiet";
export type AnswerItem = {
  id: string;
  title: string;
  note: string;
  tone: Tone;
  /** A page to go to ... */
  link?: { href: Route; label: string };
  /** ... or an agent to open here. */
  agent?: AgentId;
};
export type Answer = { title: string; items: AnswerItem[]; lit: Set<string> };
export type Known = { runs: readonly Run[]; files: OrderFile[] };

export const suggestions = [
  "What needs a person?",
  "Where is file 24018?",
  "Who looks after the LC?",
];

const agentOf = (id: AgentId) => agents.find((agent) => agent.id === id)!;
const taskOf = (id: string) => tasks.find((task) => task.id === id)!;
const flowOf = (task: TaskWithContext) =>
  areas.find((area) => area.id === task.area)!.flows[task.flowIndex]!;
const lower = (text: string) => text.charAt(0).toLowerCase() + text.slice(1);

const stepNames = { stopped: "stop", running: "live", done: "ok", waiting: "quiet" } as const;

function botItem({ bot, state, current }: Run): AnswerItem {
  const step = bot.steps[current];
  const note = {
    stopped: bot.sample.state === "stopped" ? bot.sample.failure.reason : "",
    running: step ? `Step ${current + 1} of ${bot.steps.length}: ${lower(step)}` : "Finishing",
    done: `Done, ${bot.reference}`,
    waiting: "Waits for its next start",
  }[state];
  return {
    id: bot.id,
    title: bot.name,
    note,
    tone: stepNames[state],
    link: {
      href: `/process-flows/${bot.id}${state === "stopped" ? `?step=${current + 1}` : ""}` as Route,
      label: state === "stopped" ? "Fix it" : "Open",
    },
  };
}

const plans = {
  automated: "Runs by itself",
  planned: "To automate",
  people: "Stays with people",
  ending: "Moves or ends",
} as const;
export const planOf = (task: TaskWithContext) =>
  task.kind === "planned" && task.automatedBy
    ? `To automate, with ${task.automatedBy}`
    : plans[task.kind];

const taskItem = (task: TaskWithContext): AnswerItem => ({
  id: task.id,
  title: task.name,
  note: `${planOf(task)}. Looked after by ${agentOf(task.agent).shortName}.`,
  tone: task.kind === "automated" ? "live" : task.kind === "planned" ? "plan" : "quiet",
  agent: task.agent,
});

function fileItem(file: OrderFile): AnswerItem {
  const stage = stages[file.at];
  return {
    id: `file-${file.id}`,
    title: `File ${file.id}${stage ? `, ${stage.name}` : ", closed"}`,
    note: stage ? `${file.now}. Due ${lower(file.due)}.` : file.now,
    tone: stepNames[file.state],
    link: { href: `/process-flows/files/${file.id}` as Route, label: "Open" },
  };
}

export function botsAnswer({ runs, files }: Known, state: "stopped" | "running"): Answer {
  const chosen = runs.filter((run) => run.state === state);
  const count = chosen.length;
  const title =
    state === "running"
      ? `${count} ${count === 1 ? "bot is" : "bots are"} running`
      : count
        ? "What to fix"
        : "Nothing needs a person right now";
  const lit = withParents(chosen.map((run) => run.bot.task));
  for (const file of files) {
    if (chosen.some((run) => run.bot.id === file.bot)) lit.add(`file-${file.id}`);
  }
  return { title, items: chosen.map(botItem), lit };
}

export function plansAnswer(kind: "planned" | "people" | "automated"): Answer {
  const chosen = tasks.filter((task) => task.kind === kind);
  const title = {
    planned: `${chosen.length} tasks can still be automated`,
    people: `${chosen.length} tasks stay with people`,
    automated: `${chosen.length} of ${tasks.length} tasks already run by themselves`,
  }[kind];
  return {
    title,
    items: kind === "automated" ? chosen.map(taskItem) : [],
    lit: withParents(chosen.map((task) => task.id)),
  };
}

function fileAnswer(file: OrderFile): Answer {
  const passed = stages.slice(0, file.at + 1).map((stage) => stage.agent as string);
  const task = `File ${file.id}`;
  const stage = stages[file.at];
  return {
    title: stage ? `${task} is at ${stage.name}` : `${task} is closed`,
    items: [
      {
        ...fileItem(file),
        title: file.now,
        note: [file.todo, stage && `Due ${lower(file.due)}.`].filter(Boolean).join(" "),
      },
    ],
    lit: withParents([`file-${file.id}`, ...(passed.length ? [passed.at(-1)!] : [])]),
  };
}

const fileOrder = ["stopped", "running", "waiting", "done"];

/** All files that are in one stage now, those that have stopped first. */
export function stageAnswer(at: number, { files }: Known): Answer {
  const stage = stages[at]!;
  const here = files
    .filter((file) => file.at === at)
    .sort((a, b) => fileOrder.indexOf(a.state) - fileOrder.indexOf(b.state));
  const items = here.slice(0, here.length > 3 ? 2 : 3).map((file) => ({
    ...fileItem(file),
    title: `File ${file.id}, ${file.buyer}`,
  }));
  if (here.length > 3) {
    items.push({
      id: `stage-${at}`,
      title: `All ${here.length} files at ${stage.name}`,
      note: countStates(here),
      tone: "quiet",
      link: { href: `/process-flows/files?stage=${at + 1}` as Route, label: "See all" },
    });
  }
  return {
    title: `${here.length || "No"} ${here.length === 1 ? "file" : "files"} at ${stage.name}`,
    items,
    lit: withParents([stage.agent, `stage-${at}`, ...here.map((file) => `file-${file.id}`)]),
  };
}

function countStates(files: OrderFile[]) {
  const words = { stopped: "stopped", running: "running", waiting: "waiting" };
  return Object.entries(words)
    .map(([state, word]) => [files.filter((file) => file.state === state).length, word] as const)
    .filter(([count]) => count)
    .map(([count, word]) => `${count} ${word}`)
    .join(", ");
}

const small = new Set(
  "a an the is are was who what where which when how do does of for to in on at with my our me and after look looks looked takes take care handle handles about show find file task tasks bot bots agent".split(
    " ",
  ),
);
const same: Record<string, string> = {
  letter: "lc",
  credit: "lc",
  bank: "lc",
  invoice: "pi",
  lading: "bl",
  ship: "shipment",
  vessel: "tracking",
  truck: "delivery",
  licence: "license",
};

/** null when nothing fits. */
export function ask(question: string, known: Known): Answer | null {
  const text = question.toLowerCase().trim();
  if (text.length < 2) return null;

  const number = /\d{4,}/.exec(text)?.[0];
  if (number) {
    const file = known.files.find((item) => item.id === number || item.order.includes(number));
    if (file) return fileAnswer(file);
  }
  if (/\bfiles\b/.test(text)) {
    const at = stages.findIndex((stage) => text.includes(stage.name.toLowerCase()));
    if (at >= 0) return stageAnswer(at, known);
  }
  if (/person|stopp|stuck|fail|problem|wrong|error|need/.test(text))
    return botsAnswer(known, "stopped");
  if (/running|right now|live/.test(text)) return botsAnswer(known, "running");
  if (/itself|themsel|automated|already/.test(text)) return plansAnswer("automated");
  if (/to automate|not automated|planned/.test(text)) return plansAnswer("planned");
  if (/by hand|manual|people/.test(text)) return plansAnswer("people");

  const words = text
    .split(/[^a-z0-9]+/)
    .filter((word) => word && !small.has(word))
    .map((word) => same[word] ?? word);
  if (!words.length) return null;
  const asksWho = /\bwho\b|look(s|ed)? after|responsible/.test(text);
  // Long words also fit in the middle of a word, short ones such as "LC" only as a whole.
  const score = (source: string, weight: number) => {
    const parts = source.toLowerCase().split(/[^a-z0-9]+/);
    return words.reduce((sum, word) => {
      if (parts.includes(word)) return sum + weight * 1.5;
      return sum + (word.length > 2 && parts.some((part) => part.startsWith(word)) ? weight : 0);
    }, 0);
  };

  const found: { score: number; item: AnswerItem; lights: string[] }[] = [];
  for (const agent of agents) {
    const points = score(agent.shortName, 3) + score(agent.name, 1.5) + score(agent.job, 1.5);
    if (!points || agent.id === "ctl00") continue;
    const own = tasks.filter((task) => task.agent === agent.id);
    found.push({
      score: points * (asksWho ? 3 : 1) + 0.5,
      item: {
        id: agent.id,
        title: agent.name,
        note: agent.job,
        tone: "quiet",
        agent: agent.id,
      },
      lights: own.map((task) => task.id),
    });
  }
  for (const run of known.runs) {
    const points = score(run.bot.name, 3) + score(run.bot.where, 1.5);
    if (points) found.push({ score: points + 0.4, item: botItem(run), lights: [run.bot.task] });
  }
  for (const task of tasks) {
    if (
      known.runs.some(
        (run) => run.bot.task === task.id && found.some(({ item }) => item.id === run.bot.id),
      )
    )
      continue;
    const points =
      score(task.name, 2.4) + score(task.deckName, 0.8) + score(flowOf(task).name, 0.7);
    if (points) found.push({ score: points, item: taskItem(task), lights: [task.id] });
  }
  if (!found.length) return null;
  found.sort((a, b) => b.score - a.score);
  const first = found[0]!;
  const who = agents.find((agent) => agent.id === first.item.id);
  if (asksWho && who) {
    return {
      title: `${who.shortName} looks after this`,
      items: [first.item],
      lit: withParents(first.lights),
    };
  }
  const best = found.filter((entry) => entry.score >= found[0]!.score * 0.45).slice(0, 3);
  return {
    title: best.length === 1 ? "This fits best" : `The ${best.length} best matches`,
    items: best.map(({ item }) => item),
    lit: withParents(best.flatMap(({ lights }) => lights)),
  };
}

/** The line that shows next to a point under the mouse. */
export function describe(id: string, known: Known): AnswerItem | null {
  if (id.startsWith("file-")) {
    const file = known.files.find((item) => `file-${item.id}` === id);
    return file ? fileItem(file) : null;
  }
  if (id.startsWith("stage-")) {
    const at = Number(id.slice(6));
    const here = known.files.filter((file) => file.at === at);
    const tone = here.some((file) => file.state === "stopped") ? "stop" : "live";
    return {
      id,
      title: `${here.length} files at ${stages[at]!.name}`,
      note: countStates(here),
      tone,
    };
  }
  const run = known.runs.find((item) => item.bot.task === id);
  if (run) return { ...botItem(run), agent: taskOf(id).agent };
  const task = tasks.find((item) => item.id === id);
  if (task) return { ...taskItem(task), note: planOf(task) };
  const [agent, rest] = id.split(":") as [AgentId, string | undefined];
  const cut = rest?.lastIndexOf("-") ?? -1;
  const flow = areas.find((area) => area.id === rest?.slice(0, cut))?.flows[
    Number(rest?.slice(cut + 1))
  ];
  return flow ? { id, title: flow.name, note: flow.summary, tone: "quiet", agent } : null;
}
