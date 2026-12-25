import type { Task, TaskKind, TaskStatus } from "@/data/tasks";

/** What will happen to a task. */
export const plans: Record<TaskKind, string> = {
  automated: "Automated",
  planned: "To automate",
  people: "Stays with people",
  ending: "Moves or ends",
};

export const today: Record<TaskStatus, string> = {
  manual: "Manual",
  partly: "Partly automated",
  automated: "Automated",
  outsourced: "Outsourced",
};

const automatedBy: Record<string, string> = {
  RPA: "A bot does it on the website.",
  EPICOMS: "EPICOMS does it by itself.",
  "Supplier portal": "It happens in the supplier portal.",
  "EPICOMS and supplier portal": "EPICOMS and the supplier portal do it.",
  Excel: "An Excel tool prepares it.",
  "C&F agent": "The C&F agent enters it.",
  "C&F portal": "It goes through the C&F portal.",
  "Insurance system": "The insurance system handles it.",
  "EPICOMS and RPA": "EPICOMS and a bot do it together.",
  "RPA and EPICOMS": "EPICOMS and a bot do it together.",
};

export function whatChanges({ kind, note, automatedBy: by }: Task) {
  switch (kind) {
    case "automated":
      return "Nothing. It already runs by itself.";
    case "people":
      return "A person keeps doing it.";
    case "ending":
      return note ?? "This task ends.";
    case "planned":
      return automatedBy[by ?? ""] ?? "It will be automated.";
  }
}
