// Bundle the Electron main process and the (sandboxed) preload script.
import { build } from "esbuild";

const common = { bundle: true, platform: "node", target: "node20", format: "cjs", external: ["electron"], sourcemap: true, logLevel: "info" };
await build({ ...common, entryPoints: ["electron/main.ts"], outfile: "dist/electron/main.js" });
await build({ ...common, entryPoints: ["preload/index.ts"], outfile: "dist/preload/index.js" });
