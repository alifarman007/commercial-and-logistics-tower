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

|            |                                                                                                                                        |
| ---------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| Framework  | Next.js 16.5.3 (App Router), React 19.3.1                                                                                              |
| Language   | TypeScript, strict                                                                                                                     |
| Styling    | Tailwind CSS 4. The theme is in `src/app/globals.css`, there is no config file                                                         |
| Icons      | lucide-react                                                                                                                           |
| 3D on Home | three.js, loaded only on that page                                                                                                     |
| Fonts      | Martian Grotesk (headings), Geist (text and numbers), Geist Mono (small labels). All three are in the repo, nothing loads from outside |

## Where things are

```text
src/
├── app/                    one folder per page, plus the layout, globals.css and the way to the OCR backend (api/ocr)
├── components/
│   ├── shell/              sidebar, profile, clock, blueprint, plus the top bar and dock of phones and tablets
│   └── ui/                 small shared parts: title, button, container icon, live dot
├── features/               the content of each page
│   ├── home/               the crane
│   ├── ocr/                upload, the document beside its result, fields to copy and send, and the sample scan
│   ├── work-items/
│   ├── virtual-staff/
│   ├── exceptions/
│   └── process-flows/      bot list, ring, step details, and engine.ts that plays the sample runs
├── data/                   everything shown on screen: menu, tasks, agents, bots, blueprint, sample documents
├── lib/                    clock, live or paused, animation loop
└── fonts/
```

## Common changes

| To change                         | Go to                                                                  |
| --------------------------------- | ---------------------------------------------------------------------- |
| Size of the whole interface       | One line in `globals.css`, see below                                   |
| Colours                           | `@theme` in `globals.css`                                              |
| Menu items and badges             | `src/data/navigation.ts`                                               |
| A task, flow or its wording       | `src/data/tasks.ts`                                                    |
| What an agent does                | `src/data/agents.ts`                                                   |
| Bots, their steps and sample runs | `src/data/bots.ts`                                                     |
| Text of a coming soon page        | the page in `src/app/` (Home is in `src/features/home/home-stage.tsx`) |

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
| `ok` / `stop`          | `#63E08F` / `#FF6F61`             | Only for the state of a bot |

## How it behaves

- **Live monitoring** pauses everything that moves by itself. A bot that someone has just fixed still runs to the end.
- **The address keeps the choice**, so a link opens the same thing: `/work-items?task=export-9`, `/virtual-staff?agent=exp08`, `/process-flows/booking?step=3`, `/ocr-ai-agent?doc=<id>&page=2`.
- **Reduced motion** on the device switches the animations off.
- **No WebGL**: Home shows a flat drawing instead of the 3D crane.
- Below 1040px the sidebar becomes a dock at the bottom, and the clock and Live monitoring move into the profile menu.
- **Notifications** are built but not shown for now. The part is `src/components/shell/notifications.tsx`.

## Connecting real bots

The pages only use the functions that `src/features/process-flows/engine.ts` exports (`useRuns`, `useRun`, `motionOf`, `fixRun`, `replayFailure`, `stopFollowing`, `playRuns`). When the backend is ready, replace the inside of that file. It has to send, for every bot: its steps, the current step, the state (`waiting`, `running`, `stopped` or `done`), the log, and what can fix it when it stops. The sample data in `src/data/bots.ts` shows the shape.
