import { files, stages, type OrderFile } from "@/data/files";
import { useRuns } from "./engine";

/** The sample files. When someone fixes the bot of a stopped file, the file moves on as well. */
export function useFiles(): OrderFile[] {
  const runs = useRuns();
  return files.map((file) => {
    const run = file.state === "stopped" && runs.find(({ bot }) => bot.id === file.bot);
    if (!run || run.state === "stopped") return file;
    const rest = { ...file, todo: undefined };
    if (run.state !== "done") return { ...rest, state: "running", now: "Fixed. The bot is on it" };
    const next = stages[file.at + 1];
    return {
      ...rest,
      at: file.at + 1,
      state: "waiting",
      now: `${stages[file.at]?.name} is done. Next: ${next?.name}`,
      done: [...file.done, "Today"],
    };
  });
}
