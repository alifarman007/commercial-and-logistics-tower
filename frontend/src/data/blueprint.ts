import type { AreaId } from "./tasks";

// A short, plain version of virtual-workforce-blueprint.md.

export const processes: { area: AreaId; name: string }[] = [
  { area: "import", name: "Import, from order to delivery" },
  { area: "export", name: "Export, from shipment to payment" },
  { area: "customs", name: "Customs compliance" },
];

/** Autonomy levels A0 to A3, then the work that stays with a person (level 0 here). */
export const controls: { level: 0 | 1 | 2 | 3 | 4; name: string; detail: string }[] = [
  { level: 1, name: "Looks", detail: "Reads and calculates only." },
  { level: 2, name: "Suggests", detail: "Writes a draft. A person carries it out." },
  {
    level: 3,
    name: "Does it, and can undo it",
    detail: "Works within set limits and checks the result.",
  },
  {
    level: 4,
    name: "Does it after approval",
    detail: "Bank requests, official submissions and payments wait for a yes.",
  },
  {
    level: 0,
    name: "A person does it",
    detail: "Signing, sealing, original papers and physical checks.",
  },
];

/** Weeks are the blueprint's first estimate. `to: null` means open ended. */
export const rollout: { name: string; from: number; to: number | null; detail: string }[] = [
  { name: "Prepare", from: 0, to: 6, detail: "Confirm task counts, systems and approvals." },
  {
    name: "First agents help",
    from: 6,
    to: 14,
    detail:
      "Orchestrator, order intake, import documents and clearance. A person approves every change at first.",
  },
  {
    name: "Import and finance",
    from: 14,
    to: 24,
    detail: "PI and planning, trade finance, insurance and freight audit.",
  },
  {
    name: "Export and customs",
    from: 24,
    to: 36,
    detail: "The last six agents, one portal at a time.",
  },
  {
    name: "More freedom, step by step",
    from: 36,
    to: null,
    detail: "An agent earns it only after enough good results.",
  },
];
