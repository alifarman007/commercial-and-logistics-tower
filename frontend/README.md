# Frontend

The web app of C & L Tower. Next.js, React, TypeScript and Tailwind CSS. The OCR AI Agent works with the backend in `../backend`. Everything else shows sample data for now and runs without it.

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

## OCR AI Agent

Start the backend first (see `../backend/README.md`), then this app:

```bash
cd ../backend
uv run python scripts/dev.py     # http://127.0.0.1:8000
```

With both on one computer nothing has to be set. Otherwise copy `.env.example` to `.env.local`:

| Variable            | What it is                                                                                                            |
| ------------------- | --------------------------------------------------------------------------------------------------------------------- |
| `OCR_API_URL`       | Address of the backend. Default: `http://127.0.0.1:8000`                                                              |
| `OCR_API_KEY`       | The same value as `API_KEY` in `backend/.env`. Needed only when the backend has one                                   |
| `OCR_ALLOWED_HOSTS` | Other names under which this app is opened, for example `tower.example.com,192.168.1.20`. Default: only this computer |

- The browser only talks to `/api/ocr/...` of this app. `src/app/api/ocr/[...path]/route.ts` passes the requests on and adds the key, so the key never reaches the browser.
- Under Fields, people tick one or many fields, also on several pages, and copy or send them together. Send passes them to the backend, which delivers them as JSON to `SEND_FIELDS_URL` (see "Sending fields" in `../backend/README.md`).
- This app has no login yet. Whoever can open it can read, upload and delete documents and send their fields, and every upload costs money at Azure. So the OCR AI Agent answers only when the app is opened as `localhost`. Other names have to be added to `OCR_ALLOWED_HOSTS`. That is no replacement for a login: `npm run dev` and `npm start` can be reached from the whole network, and a program can send any name. Put a login in front of the app before you use it in a network.
- `page-view.tsx` draws a page with the same rules as `backend/app/export/html.py`. Change both together.

## Stack

|           |                                                                                                                                        |
| --------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| Framework | Next.js 16.5.3 (App Router), React 19.3.1                                                                                              |
| Language  | TypeScript, strict                                                                                                                     |
| Styling   | Tailwind CSS 4. The theme is in `src/app/globals.css`, there is no config file                                                         |
| Icons     | Phosphor (`@phosphor-icons/react`), the same set as Scan to Drive                                                                      |
| Fonts     | Martian Grotesk (headings), Geist (text and numbers), Geist Mono (small labels). All three are in the repo, nothing loads from outside |

## Where things are

```text
src/
├── app/                    one folder per page, plus the layout, globals.css and the way to the OCR backend (api/ocr)
├── components/
│   ├── intro/              the opening: the name flies into the menu and a circle uncovers the page
│   ├── shell/              floating sidebar, profile, theme switch, blueprint, plus the top bar and dock of phones and tablets
│   └── ui/                 small shared parts: title, button, container icon, live dot
├── features/               the content of each page
│   ├── home/               the network: network-home.tsx is the page, network/ has the data, layout, drawing and answers
│   ├── ocr/                upload, the document beside its result, fields to copy and send, and the sample scan
│   ├── work-items/
│   ├── virtual-staff/
│   ├── exceptions/
│   └── process-flows/      by bot: list, ring, step details, engine.ts that plays the sample runs. By file: file list and file details
├── data/                   everything shown on screen: menu, tasks, agents, bots, files, blueprint, sample documents
├── lib/                    clock, theme, live or paused, animation loop
└── fonts/
```

## Common changes

| To change                         | Go to                                                                           |
| --------------------------------- | ------------------------------------------------------------------------------- |
| Size of the whole interface       | One line in `globals.css`, see below                                            |
| Colours                           | `globals.css`: `@theme` is the dark theme, `[data-theme="light"]` the light one |
| Theme that people see first       | `DEFAULT_THEME` in `src/lib/theme-key.ts`                                       |
| Stages and sample files           | `src/data/files.ts`                                                             |
| Menu items and badges             | `src/data/navigation.ts`                                                        |
| A task, flow or its wording       | `src/data/tasks.ts`                                                             |
| What an agent does                | `src/data/agents.ts`                                                            |
| Bots, their steps and sample runs | `src/data/bots.ts`                                                              |
| Text of a coming soon page        | the page in `src/app/`                                                          |

### Size

Everything is sized in `rem`, so one line in `globals.css` sets the scale from 1040px wide and up:

```css
html {
  font-size: clamp(12px, 0.98vw, 16px);
}
```

The layout is drawn for a screen 1633px wide at 16px. Smaller laptops get the same picture, only smaller: a 1920 x 1080 laptop at 150% Windows scaling gets about 12px. To make everything bigger, raise the `12px` and `0.98vw`. Use Tailwind sizes or `rem` in new code, not `px`, or that part will not scale.

### Colours

There are two themes, and people switch between them at the foot of the sidebar. The classes are the same in both, only the values change, so use the names below and never a fixed colour.

| Name                   | Dark                              | Light                             | Used for                                                                            |
| ---------------------- | --------------------------------- | --------------------------------- | ----------------------------------------------------------------------------------- |
| `page`                 | `#050E19`                         | `#FFFFFF`                         | Background                                                                          |
| `nav`                  | `#0A1523`                         | `#0B1A4A`                         | Sidebar, phone bar, dock                                                            |
| `panel` / `raised`     | `#0A1421` / `#0F1E2E`             | `#F5F7FC` / `#E8EEFC`             | Cards, chosen rows                                                                  |
| `ink` / `soft` / `dim` | `#ECF3F8` / `#BECCD8` / `#8FA2B3` | `#0A1230` / `#3A4666` / `#59647F` | Text, from strong to quiet                                                          |
| `cyan`                 | `#23DAFC`                         | `#155DFC`                         | The only accent. It keeps its name in the light theme, where it is Epic signal blue |
| `ok` / `stop`          | `#63E08F` / `#FF6F61`             | `#0B7A55` / `#C6263F`             | Only for the state of a bot or a file                                               |
| `bright`               | `#FFFFFF`                         | `#0B1A4A`                         | Text on hover and when chosen                                                       |

The accent of the light theme is Epic Group's signal blue. Scan to Drive uses it as well. The sidebar, the phone bar, the dock and the opening stay navy in the light theme: their class `on-nav` gives everything inside them light text.

The theme switch is a small key on a track, with a dotted moon for dark and a dotted sun for light. The dots are in `components/shell/theme-dots.ts`, its colours and movement are under "Theme switch" in `globals.css`.

## How it behaves

- **The opening** plays when the app is opened or reloaded, not when moving between pages. A click, a key or scrolling skips it. The times are at the top of `src/components/intro/play-intro.ts`. It flies to the parts marked `data-brand` in `brand.tsx`, so keep those marks when you change the logo or the name.
- **Live monitoring** pauses everything that moves by itself. A bot that someone has just fixed still runs to the end.
- **The address keeps the choice**, so a link opens the same thing: `/work-items?task=export-9`, `/virtual-staff?agent=exp08`, `/process-flows/booking?step=3`, `/process-flows/files/24018`, `/process-flows/files?stage=5`, `/ocr-ai-agent?doc=<id>&page=2`.
- **Reduced motion** on the device switches the animations and the opening off.
- Below 1040px the sidebar becomes a dock at the bottom, and Live monitoring and the theme switch move into the profile menu.
- **Notifications** are built but not shown for now. The part is `src/components/shell/notifications.tsx`.

## Home

One network with everything in it. The tower is in the middle, the agents stand around it, and every task from the work items is one point. It is drawn on a canvas, and the names are normal HTML, so they work with a keyboard and a screen reader.

| On screen              | What it means                                                                            |
| ---------------------- | ---------------------------------------------------------------------------------------- |
| Lit point              | The task runs by itself                                                                  |
| Filled point           | To automate                                                                              |
| Empty point            | Stays with people                                                                        |
| Point with a ring      | A bot: accent colour running, green done, red stopped, grey waiting                      |
| Bright beam            | This agent has bots                                                                      |
| Small container        | A file on its way. More than three files in one stage become one container with a number |
| Marks around the tower | One for every task, the lit ones run by themselves                                       |

- **It follows the data.** New tasks, flows, bots and files get their place without any drawing work. Only a new agent needs one line in `circle` in `network/graph.ts`.
- **The question bar** finds files, tasks, agents and bots by their words. This happens in `ask` in `network/ask.ts`. When the semantic search is ready, that function calls it and returns the same `Answer`.
- **The opening** of the network plays in full once. Coming back to Home plays it faster.
- The crane from before is still in `home-stage.tsx` and `crane-scene.ts`, but no page uses it. To remove it, delete both files and run `npm uninstall three @types/three`.

## Connecting real bots

The pages only use the functions that `src/features/process-flows/engine.ts` exports (`useRuns`, `useRun`, `motionOf`, `fixRun`, `replayFailure`, `stopFollowing`, `playRuns`). When the backend is ready, replace the inside of that file. It has to send, for every bot: its steps, the current step, the state (`waiting`, `running`, `stopped` or `done`), the log, and what can fix it when it stops. The sample data in `src/data/bots.ts` shows the shape.

The view by file (`/process-flows/files`) reads `src/data/files.ts` through `use-files.ts`. For real data every bot run has to save the file number it worked on, otherwise a run cannot be matched to a file.
