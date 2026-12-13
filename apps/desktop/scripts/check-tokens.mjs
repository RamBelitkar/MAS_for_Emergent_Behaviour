// Design-system rule (README_DESIGN_SYSTEM §8): screens use tokens only - no raw colour values
// outside styles/tokens.css. Also: agent text is never rendered as HTML.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../renderer/src", import.meta.url));
const bad = [];
function walk(dir) {
  for (const f of readdirSync(dir)) {
    const p = join(dir, f);
    if (statSync(p).isDirectory()) { if (f !== "generated") walk(p); continue; }
    if (!/\.(tsx?|css)$/.test(f) || f === "tokens.css") continue;
    // the pixel-art palette is an illustration, not data colour (README_DESIGN_SYSTEM §9)
    const exempt = p.endsWith(join("pixel", "palette.ts"));
    const text = readFileSync(p, "utf8");
    text.split("\n").forEach((line, i) => {
      if (!exempt && /#[0-9a-fA-F]{3,8}\b(?![\w-])/.test(line) && !/^\s*(\/\/|\*)/.test(line)) bad.push(`${p}:${i + 1}: raw colour: ${line.trim()}`);
      if (!exempt && /rgba?\(|hsla?\(/.test(line)) bad.push(`${p}:${i + 1}: raw colour function: ${line.trim()}`);
      if (/dangerouslySetInnerHTML|innerHTML\s*=/.test(line)) bad.push(`${p}:${i + 1}: HTML injection: ${line.trim()}`);
    });
  }
}
walk(root);
if (bad.length) { console.error(bad.join("\n")); process.exit(1); }
console.log("tokens check: ok");
