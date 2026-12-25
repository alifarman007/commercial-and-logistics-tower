// The virtual staff, from the 14 agent playbooks, in plain words.

export type AgentId =
  | "ctl00"
  | "imp01"
  | "imp02"
  | "imp04"
  | "imp05"
  | "imp03"
  | "imp06"
  | "com07"
  | "exp08"
  | "exp09"
  | "exp10"
  | "cus11"
  | "cus12"
  | "cus13";

export type AgentGroup = "Lead" | "Import" | "Finance" | "Export" | "Customs";

export type Agent = {
  id: AgentId;
  /** Code in the playbook. */
  code: string;
  group: AgentGroup;
  shortName: string;
  name: string;
  job: string;
  steps: string[];
  /** Finishes the sentence "Asks a person ...". */
  asksAPerson: string;
  worksWith: string[];
};

export const agentGroups: AgentGroup[] = ["Lead", "Import", "Finance", "Export", "Customs"];

export const agents: Agent[] = [
  {
    id: "ctl00",
    code: "CTL-00",
    group: "Lead",
    shortName: "Orchestrator",
    name: "Control Tower Orchestrator",
    job: "Gives every new case an owner and a deadline.",
    steps: [
      "Reads each new event",
      "Links it to the right case",
      "Sets the priority and deadline",
      "Hands it to the right agent",
      "Follows up until it is closed",
    ],
    asksAPerson: "before it pauses an agent or changes a priority",
    worksWith: ["Case store", "SLA calendar", "Notifications"],
  },
  {
    id: "imp01",
    code: "IMP-01",
    group: "Import",
    shortName: "Order intake",
    name: "Order Intake & File Agent",
    job: "Opens a complete import file for every new order.",
    steps: [
      "Reads the FCBD and order details",
      "Looks for duplicates",
      "Checks the required fields",
      "Creates the file in EPICOMS",
      "Reads it back to be sure",
    ],
    asksAPerson: "when two files look like the same order",
    worksWith: ["SAP", "EPICOMS", "FCBD mailbox"],
  },
  {
    id: "imp02",
    code: "IMP-02",
    group: "Import",
    shortName: "PI and planning",
    name: "PI/PO & Shipment Planning Agent",
    job: "Keeps one agreed PI and a shipment plan that works.",
    steps: [
      "Collects every PI and PO version",
      "Compares price, quantity and terms",
      "Asks the merchant about differences",
      "Updates EPICOMS",
      "Builds the shipment plan",
    ],
    asksAPerson: "when the price, quantity or terms change",
    worksWith: ["EPICOMS", "Supplier portal", "Email"],
  },
  {
    id: "imp04",
    code: "IMP-04",
    group: "Import",
    shortName: "Import documents",
    name: "Import Documentation Agent",
    job: "Builds a complete, matching set of shipping documents.",
    steps: [
      "Requests the documents",
      "Reads them with OCR",
      "Compares every value",
      "Asks for corrections",
      "Uploads the final set",
    ],
    asksAPerson: "when the documents do not match",
    worksWith: ["Supplier portal", "OCR AI Agent", "EPICOMS"],
  },
  {
    id: "imp05",
    code: "IMP-05",
    group: "Import",
    shortName: "Clearance",
    name: "Import Shipment & Clearance Agent",
    job: "Follows each import from departure to the warehouse.",
    steps: [
      "Tracks the vessel and ETA",
      "Warns when a cutoff is at risk",
      "Prepares the clearance papers",
      "Plans trucks and delivery",
      "Checks the Bill of Entry",
    ],
    asksAPerson: "for customs, duty or any extra cost",
    worksWith: ["Carrier sites", "C&F agents", "EPICOMS"],
  },
  {
    id: "imp03",
    code: "IMP-03",
    group: "Finance",
    shortName: "Trade finance",
    name: "Trade Finance & SCF Agent",
    job: "Prepares LC, bank and payment requests for approval.",
    steps: [
      "Finds which bank action is due",
      "Checks amounts, dates and clauses",
      "Prepares the request",
      "Sends it after approval",
      "Tracks it until it is paid",
    ],
    asksAPerson: "before every bank action",
    worksWith: ["Bank portals", "EPICOMS"],
  },
  {
    id: "imp06",
    code: "IMP-06",
    group: "Finance",
    shortName: "Insurance",
    name: "Insurance & Claims Agent",
    job: "Makes sure cover is in place before goods move.",
    steps: [
      "Works out the cover needed",
      "Requests the policy",
      "Checks the certificate",
      "Opens a claim if needed",
      "Follows it to settlement",
    ],
    asksAPerson: "before a settlement is accepted",
    worksWith: ["Insurance portal", "Email", "EPICOMS"],
  },
  {
    id: "com07",
    code: "COM-07",
    group: "Finance",
    shortName: "Freight audit",
    name: "Freight Audit & Settlement Agent",
    job: "Catches wrong or duplicate freight bills before they are paid.",
    steps: [
      "Reads the invoice",
      "Looks for duplicates",
      "Compares it with the agreed rate",
      "Holds only the lines in dispute",
      "Posts it after approval",
    ],
    asksAPerson: "before every payment",
    worksWith: ["ERP", "EPICOMS", "Rate contracts"],
  },
  {
    id: "exp08",
    code: "EXP-08",
    group: "Export",
    shortName: "Booking",
    name: "Export Booking & Dispatch Agent",
    job: "Turns the shipment plan into confirmed space and trucks.",
    steps: [
      "Checks the goods are ready",
      "Books with the forwarder",
      "Checks the confirmation",
      "Changes the booking when plans change",
      "Arranges trucks and CFS",
    ],
    asksAPerson: "when a new option costs more",
    worksWith: ["Forwarder portals", "EPICOMS"],
  },
  {
    id: "exp09",
    code: "EXP-09",
    group: "Export",
    shortName: "Export documents",
    name: "Export Documentation & Customer Portal Agent",
    job: "Creates export documents and keeps customer portals up to date.",
    steps: [
      "Groups the POs",
      "Creates invoice and packing list",
      "Checks them against the PO",
      "Sends them to C&F and the forwarder",
      "Uploads to customer portals",
    ],
    asksAPerson: "when a document needs a signature or seal",
    worksWith: ["EPICOMS", "Customer portals"],
  },
  {
    id: "exp10",
    code: "EXP-10",
    group: "Export",
    shortName: "Portals and BL",
    name: "Trade Portal & BL Agent",
    job: "Files the EXP, EP and FCR, then follows the BL to the end.",
    steps: [
      "Checks what the portal needs",
      "Fills in the form",
      "Submits after approval",
      "Saves the receipt",
      "Collects and checks the BL",
    ],
    asksAPerson: "before every government submission",
    worksWith: ["Bangladesh Bank", "BEPZA", "Forwarder portals"],
  },
  {
    id: "cus11",
    code: "CUS-11",
    group: "Customs",
    shortName: "UD and bond",
    name: "UD, Bond & Consumption Agent",
    job: "Keeps UD, bond and fabric use records in balance.",
    steps: [
      "Collects LC, PI and BoE data",
      "Prepares the UD",
      "Submits after approval",
      "Calculates fabric use",
      "Compares it with the registers",
    ],
    asksAPerson: "before every UD submission",
    worksWith: ["BGMEA", "ASYCUDA", "EPICOMS"],
  },
  {
    id: "cus12",
    code: "CUS-12",
    group: "Customs",
    shortName: "Permissions",
    name: "Customs Permissions, Audit & License Agent",
    job: "Prepares permissions and audits, and stops licenses from expiring.",
    steps: [
      "Watches every expiry date",
      "Collects the evidence",
      "Compares the portals",
      "Prepares the application",
      "Follows up on questions",
    ],
    asksAPerson: "before every submission",
    worksWith: ["Bangladesh Bank", "BEPZA", "BGMEA", "ASYCUDA"],
  },
  {
    id: "cus13",
    code: "CUS-13",
    group: "Customs",
    shortName: "Incentive and files",
    name: "Incentive, Records & Closure Agent",
    job: "Prepares incentive claims and closes files with nothing missing.",
    steps: [
      "Checks if a claim is allowed",
      "Collects bank and BGMEA papers",
      "Checks the values",
      "Submits after approval",
      "Archives the closed file",
    ],
    asksAPerson: "before every claim",
    worksWith: ["BGMEA", "Bank", "Records archive"],
  },
];
