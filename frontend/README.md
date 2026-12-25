# Frontend

The web app of C & L Tower. Next.js, React, TypeScript and Tailwind CSS. All data is sample data for now, so it runs without a backend.

## Run it

Needs Node.js 20.9 or newer.

```bash
npm install
npm run dev        # http://localhost:3000
```

| Command                          | What it does                                         |
| -------------------------------- | ---------------------------------------------------- |
| `npm run dev`                    | Development server                                   |
| `npm run build` then `npm start` | Production build and server                          |
| `npm run lint`                   | ESLint                                               |
| `npm run typecheck`              | TypeScript                                           |
| `npm run format`                 | Prettier, also sorts the Tailwind classes            |
| `npm run check`                  | Lint, types and build together. Run it before a push |

No environment variables are needed yet.

## Stack

|           |                                                                                                                                                      |
| --------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| Framework | Next.js 16.5.3 (App Router), React 19.3.1                                                                                                            |
| Language  | TypeScript, strict                                                                                                                                   |
| Styling   | Tailwind CSS 4. The theme is in `src/app/globals.css`, there is no config file                                                                       |
| Icons     | lucide-react                                                                                                                                         |
| Fonts     | Martian Grotesk (headings), Geist (text and numbers), Geist Mono (small labels and log times). All three are in the repo, nothing loads from outside |

## Where things are

```text
src/
├── app/                    one folder per page, plus the layout and globals.css
├── components/
│   ├── shell/              sidebar, line under the logo, profile, blueprint, plus the top bar and dock of phones and tablets
│   └── ui/                 small shared parts: page title, coming soon page, status badge, button, container icon, live dot
├── features/               the content of each page
│   ├── home/               the crane drawing and the time
│   ├── ocr/                the document scan
│   ├── exceptions/         the line with the stopped container
│   ├── work-items/
│   ├── virtual-staff/
│   └── process-flows/      bot list, ring, step details, and engine.ts that plays the sample runs
├── data/                   everything shown on screen: menu, tasks, agents, bots, blueprint, sample documents
├── lib/                    clock, live or paused, animation loop
└── fonts/
```

## Common changes

| To change                         | Go to                                |
| --------------------------------- | ------------------------------------ |
| Size of the whole interface       | One line in `globals.css`, see below |
| Colours                           | `@theme` in `globals.css`            |
| Menu items and badges             | `src/data/navigation.ts`             |
| A task, flow or its wording       | `src/data/tasks.ts`                  |
| What an agent does                | `src/data/agents.ts`                 |
| Bots, their steps and sample runs | `src/data/bots.ts`                   |
| Text of a coming soon page        | the page in `src/app/`               |

### Size

Everything is sized in `rem`, so one line in `globals.css` sets the scale from 1040px wide and up:

```css
html {
  font-size: clamp(12px, 0.98vw, 16px);
}
```

The layout is drawn for a screen 1633px wide at 16px. Smaller laptops get the same picture, only smaller: a 1920 x 1080 laptop at 150% Windows scaling gets about 12px. To make everything bigger, raise the `12px` and `0.98vw`. Use Tailwind sizes or `rem` in new code, not `px`, or that part will not scale.

### Colours

| Name                   | Value                             | Used for                    |
| ---------------------- | --------------------------------- | --------------------------- |
| `page`                 | `#050E19`                         | Background                  |
| `nav`                  | `#07101B`                         | Sidebar                     |
| `panel` / `raised`     | `#0A1421` / `#0F1E2E`             | Cards, menus                |
| `ink` / `soft` / `dim` | `#ECF3F8` / `#BECCD8` / `#8FA2B3` | Text, from strong to quiet  |
| `cyan`                 | `#23DAFC`                         | The only accent             |
| `ok` / `stop`          | `#5FCE8F` / `#F47C6F`             | Only for the state of a bot |

## How it behaves

- **Motion is kept calm.** Pages open with one short entrance. After that only live things move: the container under the logo, the bots, the crane, the scan and the Exceptions line. The timings are in the Motion part of `globals.css`.
- **Live monitoring** pauses everything that moves by itself. A bot that someone has just fixed still runs to the end.
- **The address keeps the choice**, so a link opens the same thing: `/work-items?task=export-9`, `/virtual-staff?agent=exp08`, `/process-flows/booking?step=3`.
- **Reduced motion** on the device switches the animations off.
- Below 1040px the sidebar becomes a dock at the bottom, and Live monitoring moves into the profile menu.
- **Notifications** are built but not shown for now. The part is `src/components/shell/notifications.tsx`.

## Connecting real bots

The pages only use the functions that `src/features/process-flows/engine.ts` exports (`useRuns`, `useRun`, `motionOf`, `fixRun`, `replayFailure`, `stopFollowing`, `playRuns`). When the backend is ready, replace the inside of that file. It has to send, for every bot: its steps, the current step, the state (`waiting`, `running`, `stopped` or `done`), the log, and what can fix it when it stops. The sample data in `src/data/bots.ts` shows the shape.
