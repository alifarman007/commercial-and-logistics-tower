"use client";

import { useEffect, useRef, useState } from "react";
import { sampleDocuments } from "@/data/documents";
import { useFrame } from "@/lib/frame";
import { useLive } from "@/lib/live";
import { useCalm } from "@/lib/media";
import { fieldSlots, SampleSheet } from "./sample-sheet";

// Seconds in the life of one sheet: it slides in, is read, stays a moment and leaves.
const READ_FROM = 0.9;
const READ_FOR = 3.6;
const LEAVE_AT = 6.1;
const LEAVE_FOR = 0.42;
const SHEET_HEIGHT = 297;

/** One sample after another passes under the light. */
export function DocumentScan() {
  const [index, setIndex] = useState(0);
  const document = sampleDocuments[index % sampleDocuments.length]!;
  const sheet = useRef<HTMLDivElement>(null);
  const beam = useRef<HTMLDivElement>(null);
  const time = useRef(0);
  const { live } = useLive();
  const calm = useCalm();

  const fields = () => sheet.current?.querySelectorAll("[data-field]") ?? [];

  // Without motion the sheet is simply shown as already read.
  useEffect(() => {
    if (calm) fields().forEach((field) => field.setAttribute("data-read", ""));
  }, [calm, index]);

  useFrame((_, delta) => {
    if (!sheet.current || !beam.current) return;
    time.current += delta;
    const done = Math.min(1, Math.max(0, (time.current - READ_FROM) / READ_FOR));
    const reading = done > 0 && done < 1;
    beam.current.style.opacity = reading ? String(Math.min(1, done * 14, (1 - done) * 14)) : "0";
    beam.current.style.transform = `translateY(${done * sheet.current.offsetHeight}px)`;
    fields().forEach((field, slot) => {
      const y = fieldSlots[document.layout][slot]?.[1] ?? 0;
      field.toggleAttribute("data-read", done * SHEET_HEIGHT > y + 6);
    });

    const leaving = Math.max(0, (time.current - LEAVE_AT) / LEAVE_FOR);
    if (leaving >= 1) {
      time.current = 0;
      sheet.current.style.cssText = "";
      setIndex((current) => current + 1);
    } else if (leaving > 0) {
      sheet.current.style.opacity = String(1 - leaving);
      sheet.current.style.transform = `translateX(${-4.5 * leaving ** 2}rem)`;
    }
  }, live && !calm);

  return (
    <div role="img" aria-label="Sample documents being scanned line by line" className="relative">
      <div key={index} ref={sheet} className="animate-doc-in">
        <SampleSheet document={document} />
      </div>
      <div
        ref={beam}
        className="absolute inset-x-[-7%] top-0 h-0.75 rounded-full bg-cyan opacity-0 shadow-[0_0_34px_8px_#23dafc66] before:absolute before:inset-x-[6%] before:bottom-full before:h-17.5 before:bg-linear-to-b before:from-transparent before:to-cyan/15"
      />
      <p className="mt-5 font-mono text-micro font-medium tracking-[0.06em] text-dim">
        {document.name}
      </p>
    </div>
  );
}
