import { useSyncExternalStore } from "react";

export type DhakaTime = {
  /** 15:30 */ minute: string;
  /** 15:30:52 */ second: string;
  /** 25 Dec */ day: string;
  /** 2026 */ year: string;
};

const format = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Asia/Dhaka",
  hourCycle: "h23",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  day: "numeric",
  month: "short",
  year: "numeric",
});

export function dhakaTime(date = new Date()): DhakaTime {
  const part: Record<string, string> = {};
  for (const { type, value } of format.formatToParts(date)) part[type] = value;
  const minute = `${part.hour}:${part.minute}`;
  return {
    minute,
    second: `${minute}:${part.second}`,
    day: `${part.day} ${part.month}`,
    year: `${part.year}`,
  };
}

let now: DhakaTime | null = null;
let timer: ReturnType<typeof setTimeout> | undefined;
const listeners = new Set<() => void>();

function tick() {
  now = dhakaTime();
  listeners.forEach((notify) => notify());
  timer = setTimeout(tick, 1005 - (Date.now() % 1000)); // just after the next full second
}

function subscribe(notify: () => void) {
  listeners.add(notify);
  if (listeners.size === 1) tick();
  return () => {
    listeners.delete(notify);
    if (!listeners.size) clearTimeout(timer);
  };
}

/** Bangladesh time, once a second. null until the page runs in the browser. */
export function useDhakaTime() {
  return useSyncExternalStore(
    subscribe,
    () => now,
    () => null,
  );
}
