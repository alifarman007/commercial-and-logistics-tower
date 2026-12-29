import { agents, type AgentId } from "@/data/agents";
import { bots } from "@/data/bots";
import { stages } from "@/data/files";
import { areas, tasks, type TaskKind } from "@/data/tasks";

// The network on Home: the tower, its agents, their flows, and every task as one point.

export type NetworkNode = {
  id: string;
  type: "tower" | "agent" | "flow" | "task";
  /** Place of the parent in `nodes`. A parent always comes before its children. */
  parent: number;
  agent?: AgentId;
  name: string;
  kind?: TaskKind;
  /** The bot that does this task. */
  bot?: string;
};

/** Clockwise. The first nine follow a file on its way, see `stages`. */
const circle: AgentId[] = [
  "imp01",
  "imp02",
  "imp04",
  "imp05",
  "exp08",
  "exp09",
  "exp10",
  "imp03",
  "cus13",
  "cus11",
  "cus12",
  "com07",
  "imp06",
];

export const flowId = (agent: AgentId, area: string, index: number) => `${agent}:${area}-${index}`;

function build() {
  const nodes: NetworkNode[] = [{ id: "ctl00", type: "tower", parent: -1, name: "C & L Tower" }];
  const agentNodes = circle.map((id) => {
    nodes.push({
      id,
      type: "agent",
      parent: 0,
      agent: id,
      name: agents.find((agent) => agent.id === id)!.shortName,
    });
    return nodes.length - 1;
  });
  for (const parent of agentNodes) {
    const agent = nodes[parent]!.agent!;
    for (const area of areas) {
      area.flows.forEach((flow, index) => {
        const own = tasks.filter(
          (task) => task.agent === agent && task.area === area.id && task.flowIndex === index,
        );
        if (!own.length) return;
        const place = nodes.push({
          id: flowId(agent, area.id, index),
          type: "flow",
          parent,
          agent,
          name: flow.name,
        });
        for (const task of own) {
          nodes.push({
            id: task.id,
            type: "task",
            parent: place - 1,
            agent,
            name: task.name,
            kind: task.kind,
            bot: bots.find((bot) => bot.task === task.id)?.id,
          });
        }
      });
    }
  }
  return nodes;
}

export const nodes = build();
export const indexOf = new Map(nodes.map((node, index) => [node.id, index]));
export const agentsInCircle = circle;

/** The way of a file from one agent to the next. */
export const route = stages.map(({ agent }) => indexOf.get(agent)!);

/** These nodes and everything between them and the tower. */
export function withParents(ids: Iterable<string>) {
  const lit = new Set<string>();
  for (const id of ids) {
    let node = nodes[indexOf.get(id) ?? -1];
    if (!node) lit.add(id); // a file
    while (node) {
      lit.add(node.id);
      node = nodes[node.parent];
    }
  }
  return lit;
}
