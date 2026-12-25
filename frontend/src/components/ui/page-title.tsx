import { cx } from "@/lib/cx";

const sizes = {
  page: "text-[clamp(2.375rem,5.8vw,3.75rem)] desk:text-[5rem]",
  soon: "text-[clamp(2.375rem,5.8vw,3.75rem)] whitespace-nowrap desk:text-[4.25rem]",
  detail: "text-[clamp(1.875rem,4.6vw,2.75rem)] desk:text-[3.375rem]",
};

/** Page heading. The letters open from narrow to wide, using the width axis of Martian Grotesk. */
export function PageTitle({ text, size = "page" }: { text: string; size?: keyof typeof sizes }) {
  const words = text.split(" ");
  return (
    <h1
      aria-label={text}
      className={cx("heading leading-[0.98]! tracking-[-0.034em]!", sizes[size])}
    >
      {words.map((word, wordIndex) => {
        const before = words.slice(0, wordIndex).join("").length;
        return (
          <span key={wordIndex} aria-hidden>
            {wordIndex > 0 && " "}
            <span className="inline-block whitespace-pre">
              {[...word].map((letter, index) => (
                <span
                  key={index}
                  className="animate-letter"
                  style={{ animationDelay: `${40 + (before + index) * 26}ms` }}
                >
                  {letter}
                </span>
              ))}
            </span>
          </span>
        );
      })}
    </h1>
  );
}
