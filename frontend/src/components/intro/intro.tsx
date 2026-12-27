"use client";

import Image from "next/image";
import { useEffect, useRef, useState } from "react";
import logo from "../../../public/brand/epic-logo-light.png";
import { playIntro } from "./play-intro";

/**
 * The opening of the app: the Epic Group logo with "Commercial And Logistics Tower" in the middle.
 * The name closes to "C & L Tower" and flies to its place in the menu, where a circle opens and
 * shows the page. It plays when the app is opened or reloaded, not when moving between pages.
 */
export function Intro() {
  const root = useRef<HTMLDivElement>(null);
  const [over, setOver] = useState(false);

  useEffect(() => {
    if (!root.current) return;
    const stop = new AbortController();
    void playIntro(root.current, stop.signal).then((finished) => {
      if (finished) setOver(true);
    });
    return () => stop.abort();
  }, []);

  if (over) return null;
  return (
    <div ref={root} aria-hidden className="intro on-nav">
      <div data-intro-backdrop className="intro-backdrop" />
      <div className="intro-lockup">
        <Image data-intro-piece="logo" src={logo} alt="" priority className="intro-logo" />
        <span data-intro-piece="line" className="intro-line" />
        <span className="intro-name">
          <span className="intro-row">
            <Word first="C" rest="ommercial" order={0} />{" "}
            <span data-intro-piece="&" className="intro-word" style={{ animationDelay: "310ms" }}>
              <span data-intro-and>And</span>
              <span data-intro-letter="&" className="absolute left-0 opacity-0">
                &amp;
              </span>
            </span>
          </span>{" "}
          <span className="intro-row">
            <Word first="L" rest="ogistics" order={2} />{" "}
            <Word first="T" rest="ower" order={3} keep />
          </span>
        </span>
      </div>
    </div>
  );
}

function Word({
  first,
  rest,
  order,
  keep,
}: {
  first: string;
  rest: string;
  order: number;
  /** This word stays whole. */
  keep?: boolean;
}) {
  return (
    <span
      data-intro-piece={first}
      className="intro-word"
      style={{ animationDelay: `${250 + order * 60}ms` }}
    >
      <span data-intro-letter={first}>{first}</span>
      {keep ? (
        rest
      ) : (
        <span data-intro-rest className="inline-block overflow-x-clip">
          {rest}
        </span>
      )}
    </span>
  );
}
