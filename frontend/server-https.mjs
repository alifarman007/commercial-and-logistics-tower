import fs from "node:fs";
import https from "node:https";
import next from "next";

const app = next({ dev: false, hostname: "0.0.0.0", port: 443 });
const handle = app.getRequestHandler();

await app.prepare();
https
  .createServer(
    {
      pfx: fs.readFileSync(process.env.TLS_PFX || "./certs/portal.pfx"),
      passphrase: process.env.TLS_PFX_PASSWORD || "portal-local",
    },
    (request, response) => handle(request, response),
  )
  .listen(443, "0.0.0.0", () => console.log("Portal listening on https://0.0.0.0:443"));
