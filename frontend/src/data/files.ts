import type { AgentId } from "./agents";

// Sample files. A file is one order from the first paper to the archive, with its file number (CBD).
// Real ones will come from EPICOMS, and every bot run has to save the file number it worked on.

export type StageGroup = "Import" | "Export" | "Closing";

export type Stage = { name: string; group: StageGroup; agent: AgentId; does: string };

export const stages: Stage[] = [
  {
    name: "Order file",
    group: "Import",
    agent: "imp01",
    does: "The file is opened in EPICOMS and checked against the FCBD.",
  },
  {
    name: "PI and LC",
    group: "Import",
    agent: "imp02",
    does: "PI, PO and LC agree, and the shipment is planned.",
  },
  {
    name: "Import papers",
    group: "Import",
    agent: "imp04",
    does: "Invoice, packing list and BL are collected and checked.",
  },
  {
    name: "Clearance",
    group: "Import",
    agent: "imp05",
    does: "The goods arrive, clear customs and reach the factory.",
  },
  {
    name: "Booking",
    group: "Export",
    agent: "exp08",
    does: "Space is booked with the forwarder before the cutoff.",
  },
  {
    name: "Export papers",
    group: "Export",
    agent: "exp09",
    does: "The export papers are made and uploaded for the buyer.",
  },
  {
    name: "BL",
    group: "Export",
    agent: "exp10",
    does: "FCR and BL are requested, checked and collected.",
  },
  {
    name: "Payment",
    group: "Closing",
    agent: "imp03",
    does: "The payment arrives and the cash incentive is claimed.",
  },
  {
    name: "Archive",
    group: "Closing",
    agent: "cus13",
    does: "Every paper is in place and the file is closed.",
  },
];

export type FileState = "stopped" | "running" | "waiting" | "done";

export type OrderFile = {
  id: string;
  buyer: string;
  order: string;
  route: string;
  /** The stage the file is in, from 0. `stages.length` when it is closed. */
  at: number;
  state: FileState;
  /** What is going on, in one line. */
  now: string;
  /** What a person has to do. Only when it has stopped. */
  todo?: string;
  due: string;
  /** The bot that works on it at the moment, by its id in bots.ts. */
  bot?: string;
  /** When each finished stage was done. */
  done: string[];
};

export const files: OrderFile[] = [
  {
    id: "24018",
    buyer: "WM",
    order: "PO-55281",
    route: "Dhaka, Chattogram, New York",
    at: 4,
    state: "stopped",
    now: "The booking has no PO number",
    todo: "Add the PO number, and the bot sends the booking again.",
    due: "Today, 13:45",
    bot: "booking",
    done: ["3 Nov", "9 Nov", "24 Nov", "8 Dec"],
  },
  {
    id: "24021",
    buyer: "AMZ",
    order: "PO-7019",
    route: "Dhaka, Chattogram, Los Angeles",
    at: 5,
    state: "stopped",
    now: "The Maersk sign-in page has changed",
    todo: "Check the sign-in page and run the step again.",
    due: "Today, 17:15",
    bot: "documents",
    done: ["29 Oct", "6 Nov", "19 Nov", "2 Dec", "10 Dec"],
  },
  {
    id: "24022",
    buyer: "KB",
    order: "PO-88390",
    route: "Hong Kong, Chattogram, Dhaka",
    at: 3,
    state: "running",
    now: "Checking the vessel and the new ETA",
    due: "Today, 18:00",
    bot: "tracking",
    done: ["12 Nov", "20 Nov", "7 Dec"],
  },
  {
    id: "24015",
    buyer: "ACM",
    order: "PO-4088",
    route: "Dhaka, Chattogram, Norfolk",
    at: 6,
    state: "running",
    now: "Sending the FCR",
    due: "Tomorrow, 16:00",
    bot: "fcr",
    done: ["21 Oct", "30 Oct", "11 Nov", "23 Nov", "3 Dec", "10 Dec"],
  },
  {
    id: "24027",
    buyer: "ACM",
    order: "PO-88460",
    route: "Qingdao, Chattogram",
    at: 2,
    state: "running",
    now: "Comparing invoice and packing list",
    due: "Tomorrow, 14:00",
    done: ["19 Nov", "1 Dec"],
  },
  {
    id: "24031",
    buyer: "WM",
    order: "PO-88421",
    route: "Ningbo, Chattogram, Dhaka",
    at: 0,
    state: "running",
    now: "Checking the order against the FCBD",
    due: "Tomorrow, 12:00",
    done: [],
  },
  {
    id: "24019",
    buyer: "KB",
    order: "PO-92014",
    route: "Dhaka, Chattogram, Hamburg",
    at: 6,
    state: "waiting",
    now: "The carrier has to send the BL draft",
    due: "15 Dec",
    done: ["24 Oct", "4 Nov", "15 Nov", "27 Nov", "5 Dec", "12 Dec"],
  },
  {
    id: "24025",
    buyer: "UQ",
    order: "PO-31402",
    route: "Shanghai, Chattogram, Dhaka",
    at: 1,
    state: "waiting",
    now: "The bank has to confirm the LC",
    due: "16 Dec",
    done: ["2 Dec"],
  },
  {
    id: "24009",
    buyer: "UQ",
    order: "PO-31337",
    route: "Dhaka, Chattogram, Tokyo",
    at: 7,
    state: "waiting",
    now: "The incentive claim starts at 15:30",
    due: "18 Dec",
    bot: "incentive",
    done: ["6 Oct", "14 Oct", "25 Oct", "5 Nov", "16 Nov", "24 Nov", "1 Dec"],
  },
  {
    id: "23987",
    buyer: "AMZ",
    order: "PO-6874",
    route: "Dhaka, Chattogram, Los Angeles",
    at: 9,
    state: "done",
    now: "Closed on 9 December",
    due: "",
    done: ["9 Sep", "17 Sep", "29 Sep", "11 Oct", "20 Oct", "28 Oct", "4 Nov", "2 Dec", "9 Dec"],
  },
];
