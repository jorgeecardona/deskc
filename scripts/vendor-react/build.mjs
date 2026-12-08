// Builds the one file that deskc serves to a page with a ```react block, and its licences.
// Node is needed only here. People who install deskc get the built file.
import { build } from "esbuild";
import { existsSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const out = new URL("../../src/deskc/static/vendor/", import.meta.url).pathname;
const version = (name) => JSON.parse(readFileSync(`node_modules/${name}/package.json`)).version;

// React's development build: its error messages are words that an agent can act on.
const result = await build({
  entryPoints: ["entry.js"],
  bundle: true,
  minify: true,
  format: "iife",
  define: { "process.env.NODE_ENV": '"development"' },
  legalComments: "none",
  metafile: true,
  outfile: join(out, `react-${version("react")}-visx-${version("@visx/shape")}.min.js`),
});

const packages = new Set();
for (const input of Object.keys(result.metafile.inputs)) {
  const found = input.match(/^(.*node_modules\/(?:@[^/]+\/)?[^/]+)\//);
  if (found) packages.add(found[1]);
}
const parts = [...packages].sort().map((dir) => {
  const meta = JSON.parse(readFileSync(join(dir, "package.json")));
  const file = existsSync(dir) && readdirSync(dir).find((f) => /^(licen[cs]e|copying)/i.test(f));
  const words = file ? readFileSync(join(dir, file), "utf8").trim() : `Licence: ${meta.license}`;
  return `${meta.name} ${meta.version} (${meta.license})\n\n${words}`;
});
writeFileSync(join(out, "react-LICENSE.txt"), parts.join("\n\n----\n\n") + "\n");
console.log(`${packages.size} packages`);
