import type { TaskId } from "./tasks";

// The 11 tasks the deck marks "Automate (RPA)". The steps are ours, the runs are samples.
// Real runs will come from Power Automate through the backend.

export type LogLine = { time: string; text: string; problem?: boolean };

export type BotFix =
  | { type: "field"; label: string; value: string; missing: string; hint: string; done: string }
  | { type: "retry"; hint: string; done: string };

export type BotFailure = { reason: string; log: LogLine[]; fix: BotFix };

export type Bot = {
  id: string;
  task: TaskId;
  name: string;
  where: string;
  reference: string;
  steps: string[];
  /** The sample run this bot starts with. `at` is the step it is on, from 0. */
  sample:
    | { state: "stopped"; at: number; time: string; failure: BotFailure }
    | { state: "running"; at: number; time: string }
    | { state: "done"; time: string }
    | { state: "waiting"; time: string };
};

export const bots: Bot[] = [
  {
    id: "booking",
    task: "export-2",
    name: "Forwarder booking",
    where: "Forwarder portal",
    reference: "file 24018",
    steps: [
      "Read the shipment plan",
      "Sign in to the portal",
      "Fill in the booking",
      "Send it and save the reference",
    ],
    sample: {
      state: "stopped",
      at: 2,
      time: "11:52",
      failure: {
        reason:
          "The packing list has no PO number, and the portal will not accept a booking without one.",
        log: [
          { time: "11:52:04", text: "Opened the booking form" },
          { time: "11:52:06", text: "Filled in 14 of 15 fields" },
          { time: "11:52:08", text: "PO number is empty in the packing list", problem: true },
          { time: "11:52:08", text: "Stopped. Nothing was sent to the forwarder.", problem: true },
        ],
        fix: {
          type: "field",
          label: "PO number",
          value: "PO-WM-55281",
          missing: "Enter the PO number first.",
          hint: "Found on the shipment plan for the same order.",
          done: "PO number added",
        },
      },
    },
  },
  {
    id: "documents",
    task: "export-16",
    name: "Shipping document upload",
    where: "Maersk portal",
    reference: "file 24021",
    steps: [
      "Collect invoice, packing list and CO",
      "Sign in to the portal",
      "Find the shipment",
      "Upload the files",
      "Check they arrived",
    ],
    sample: {
      state: "stopped",
      at: 1,
      time: "11:38",
      failure: {
        reason: "The sign-in page looks different today, so the bot stopped instead of guessing.",
        log: [
          { time: "11:38:11", text: "Opened the Maersk sign-in page" },
          { time: "11:38:14", text: "Could not find the sign-in button", problem: true },
          { time: "11:38:14", text: "Saved a screenshot of the page" },
          { time: "11:38:15", text: "Stopped safely. Files are ready to upload.", problem: true },
        ],
        fix: {
          type: "retry",
          hint: "Often the page is only slow. If it stops again, the Data & AI team updates the bot.",
          done: "Tried again",
        },
      },
    },
  },
  {
    id: "tracking",
    task: "import-20",
    name: "Import shipment tracking",
    where: "Carrier websites",
    reference: "file 24022",
    steps: [
      "Open the carrier website",
      "Read the vessel position",
      "Compare with the last ETA",
      "Update EPICOMS",
    ],
    sample: { state: "running", at: 1, time: "12:14" },
  },
  {
    id: "fcr",
    task: "export-15",
    name: "FCR submission",
    where: "Maersk portal",
    reference: "file 24015",
    steps: [
      "Collect BL and invoice data",
      "Sign in to the portal",
      "Fill in the FCR",
      "Submit and save the receipt",
    ],
    sample: { state: "running", at: 2, time: "12:13" },
  },
  {
    id: "statement",
    task: "customs-8",
    name: "Import and export statement",
    where: "EPICOMS",
    reference: "November 2026",
    steps: [
      "Pull LC, UD, BoE and BL data",
      "Match the records",
      "List the differences",
      "Build the statement",
    ],
    sample: { state: "running", at: 0, time: "12:14" },
  },
  {
    id: "exp",
    task: "export-9",
    name: "EXP creation",
    where: "Bangladesh Bank portal",
    reference: "file 24019",
    steps: [
      "Check the invoice data",
      "Sign in to the portal",
      "Fill in the EXP form",
      "Submit and save the EXP number",
    ],
    sample: { state: "done", time: "11:47" },
  },
  {
    id: "ep",
    task: "export-10",
    name: "EP request",
    where: "BEPZA portal",
    reference: "file 24019",
    steps: [
      "Check the documents",
      "Sign in to the portal",
      "Fill in the EP request",
      "Submit and save the receipt",
    ],
    sample: { state: "done", time: "11:41" },
  },
  {
    id: "permit",
    task: "import-27",
    name: "Import permit",
    where: "Permit portal",
    reference: "file 24022",
    steps: [
      "Collect the documents",
      "Fill in the permit form",
      "Get approval",
      "Submit and save the receipt",
    ],
    sample: { state: "done", time: "10:26" },
  },
  {
    id: "bgmea",
    task: "customs-3",
    name: "BGMEA document upload",
    where: "BGMEA portal",
    reference: "file 24027",
    steps: [
      "Collect the signed papers",
      "Sign in to the portal",
      "Upload the files",
      "Save the receipt",
    ],
    sample: { state: "done", time: "10:05" },
  },
  {
    id: "ud",
    task: "customs-4",
    name: "UD and amendments",
    where: "BGMEA portal",
    reference: "file 24025",
    steps: [
      "Collect LC, PI and MSC",
      "Prepare the UD",
      "Get approval",
      "Submit to BGMEA",
      "Save the receipt",
    ],
    sample: { state: "waiting", time: "14:00" },
  },
  {
    id: "incentive",
    task: "customs-13",
    name: "Cash incentive claim",
    where: "Bank and BGMEA",
    reference: "file 24009",
    steps: [
      "Collect the certificates",
      "Check the values",
      "Get approval",
      "Submit the claim",
      "Track the payment",
    ],
    sample: { state: "waiting", time: "15:30" },
  },
];

export const botsByTask = new Map(bots.map((bot) => [bot.task, bot]));
