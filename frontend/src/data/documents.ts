// Document types the OCR AI Agent will read. Every value is a made-up sample.

export type DocumentLayout = "certificate" | "table" | "bill" | "letter";

export type SampleDocument = {
  id: string;
  name: string;
  title: string;
  layout: DocumentLayout;
  fields: { label: string; value: string }[];
};

export const sampleDocuments: SampleDocument[] = [
  {
    id: "gsp",
    name: "GSP / SAFTA",
    title: "Certificate of Origin",
    layout: "certificate",
    fields: [
      { label: "Certificate no.", value: "GSP-2026-0417" },
      { label: "Date", value: "12 Dec 2026" },
      { label: "Exporter", value: "Sample Exporter Ltd" },
      { label: "Consignee", value: "Sample Buyer Inc" },
      { label: "Goods and HS code", value: "Men’s cotton trousers, 6203.42" },
      { label: "Origin criterion", value: "W" },
    ],
  },
  {
    id: "foc",
    name: "FOC shipment",
    title: "FOC Invoice",
    layout: "table",
    fields: [
      { label: "Reference", value: "FOC-1182" },
      { label: "Supplier", value: "Sample Mills Co" },
      { label: "Item", value: "Denim fabric, 11 oz" },
      { label: "Courier no.", value: "7741 2290 15" },
      { label: "Quantity", value: "24 yards" },
      { label: "Declared value", value: "USD 96.00" },
    ],
  },
  {
    id: "invoice",
    name: "Commercial invoice",
    title: "Commercial Invoice",
    layout: "table",
    fields: [
      { label: "Invoice no.", value: "INV-30418" },
      { label: "Buyer", value: "Sample Buyer Inc" },
      { label: "PO no.", value: "PO-55281" },
      { label: "Date", value: "12 Dec 2026" },
      { label: "Quantity", value: "18,400 pcs" },
      { label: "Total", value: "USD 126,960.00" },
    ],
  },
  {
    id: "packing",
    name: "Packing list",
    title: "Packing List",
    layout: "table",
    fields: [
      { label: "Packing list no.", value: "PL-30418" },
      { label: "PO no.", value: "PO-55281" },
      { label: "Cartons", value: "460" },
      { label: "Net weight", value: "7,820 kg" },
      { label: "Gross weight", value: "8,510 kg" },
      { label: "Volume", value: "31.4 CBM" },
    ],
  },
  {
    id: "bl",
    name: "BL / AWB",
    title: "Bill of Lading",
    layout: "bill",
    fields: [
      { label: "BL no.", value: "SMPL-882041" },
      { label: "Shipper", value: "Sample Exporter Ltd" },
      { label: "Vessel", value: "MV Sample 214W" },
      { label: "Port of loading", value: "Chattogram" },
      { label: "Port of discharge", value: "New York" },
      { label: "Packages", value: "460 cartons" },
    ],
  },
  {
    id: "boe",
    name: "Bill of Entry",
    title: "Bill of Entry",
    layout: "bill",
    fields: [
      { label: "BoE no.", value: "C-118204" },
      { label: "Importer", value: "Sample Importer Ltd" },
      { label: "Date", value: "09 Dec 2026" },
      { label: "HS code", value: "5209.42" },
      { label: "Assessed value", value: "BDT 14,820,000" },
      { label: "C&F agent", value: "Sample C&F" },
    ],
  },
  {
    id: "lc",
    name: "Letter of credit",
    title: "Letter of Credit",
    layout: "letter",
    fields: [
      { label: "LC no.", value: "LC-009184" },
      { label: "Issuing bank", value: "Sample Bank PLC" },
      { label: "Amount", value: "USD 248,500.00" },
      { label: "Latest shipment", value: "20 Jan 2027" },
      { label: "Expiry date", value: "10 Feb 2027" },
    ],
  },
  {
    id: "pi",
    name: "Proforma invoice",
    title: "Proforma Invoice",
    layout: "letter",
    fields: [
      { label: "PI no.", value: "PI-24018" },
      { label: "Supplier", value: "Sample Mills Co" },
      { label: "Fabric", value: "Twill 98/2, 57 in" },
      { label: "Quantity", value: "42,000 yards" },
      { label: "Price", value: "USD 2.85 per yard" },
    ],
  },
];
