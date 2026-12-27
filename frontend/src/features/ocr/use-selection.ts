import { useEffect, useRef, useState } from "react";
import { dhakaTime } from "@/lib/clock";
import { sendFields, unsentNote } from "./api";
import type { DocumentDetail, DocumentField, PageLayout } from "./types";
import { toOcrError } from "./use-ocr";
import { tellUnsent } from "./use-uploads";

/** A ticked field. Its id is only unique on its page. */
export type Selected = { page: number; field: DocumentField };

type Delivery = {
  state: "sending" | "sent" | "failed";
  /** What was ticked at that moment. */
  fields: Selected[];
  /** When it arrived, or why it did not. */
  note: string;
};

export type Selection = ReturnType<typeof useSelection>;

const same = (one: DocumentField, other: DocumentField) =>
  one.id === other.id &&
  one.key === other.key &&
  one.label === other.label &&
  one.value === other.value;

/** Without the fields that are gone, because their page was read again. */
function stillThere(
  selected: Selected[],
  document: DocumentDetail | null,
  layout: PageLayout | null,
) {
  const kept = selected.filter(({ page, field }) => {
    const summary = document?.pages.find(({ page_number }) => page_number === page);
    if (document && summary?.status !== "completed") return false;
    return layout?.page_number !== page || layout.fields.some((shown) => same(shown, field));
  });
  return kept.length < selected.length ? kept : selected;
}

/** The ticked fields of a document, from all of its pages, and what became of sending them. */
export function useSelection(
  id: string,
  document: DocumentDetail | null,
  /** The open page. */
  layout: PageLayout | null,
  onFailed: () => void,
) {
  const [selected, setSelected] = useState<Selected[]>([]);
  const [delivery, setDelivery] = useState<Delivery | null>(null);

  const open = useRef(false);
  useEffect(() => {
    open.current = true;
    return () => {
      open.current = false;
    };
  }, []);

  const kept = stillThere(selected, document, layout);
  if (kept !== selected) setSelected(kept);

  return {
    selected,
    delivery,
    /** Ticks fields of the open page, or takes their ticks away. */
    select(fields: DocumentField[], on: boolean) {
      if (!layout) return;
      const page = layout.page_number;
      const changed = new Set(fields.map((field) => field.id));
      setSelected((old) => {
        const before = new Set(old.flatMap((item) => (item.page === page ? item.field.id : [])));
        const here = layout.fields
          .filter((field) => (changed.has(field.id) ? on : before.has(field.id)))
          .map((field) => ({ page, field }));
        const others = old.filter((item) => item.page !== page);
        return [...others, ...here].sort((one, other) => one.page - other.page);
      });
      setDelivery(null);
    },
    clear() {
      setSelected([]);
      setDelivery(null);
    },
    /** Call it with the document as it is after a new reading has begun. */
    keepRead(now: DocumentDetail) {
      setSelected((old) => stillThere(old, now, null));
    },
    async send() {
      if (!selected.length || delivery?.state === "sending") return;
      const fields = selected;
      setDelivery({ state: "sending", fields, note: "" });
      try {
        const { sent_at } = await sendFields(id, fields);
        setDelivery({ state: "sent", fields, note: dhakaTime(new Date(sent_at)).minute });
      } catch (reason) {
        const note = unsentNote(toOcrError(reason));
        // Nobody would hear of it when another document has been opened in the meantime.
        if (!open.current) return tellUnsent(`${document?.filename}: ${note}`);
        setDelivery({ state: "failed", fields, note });
        onFailed();
      }
    },
  };
}
