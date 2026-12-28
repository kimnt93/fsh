import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import type { Plugin } from "vite";

// Everything of somebody else that the built page holds. A new package in it stops the build until its licence stands here.
const HELD = ["react", "react-dom", "scheduler", "@fontsource-variable/source-code-pro", "@fontsource-variable/source-sans-3", "@fontsource-variable/source-serif-4"];

const read = (name: string, file: string) => readFileSync(fileURLToPath(new URL(`../node_modules/${name}/${file}`, import.meta.url)), "utf8");

/** Writes their licence texts beside the page. */
export function licenses(): Plugin {
  return {
    name: "licenses",
    generateBundle() {
      const used = new Set([...this.getModuleIds()].flatMap((id) => /\/node_modules\/((?:@[^/]+\/)?[^/]+)\//.exec(id)?.[1] ?? []));
      const unknown = [...used].filter((name) => !HELD.includes(name));
      if (unknown.length > 0) {
        this.error(`build/licenses.ts does not name ${unknown.join(", ")}`);
      }
      const texts = HELD.map((name) => {
        const { version, license } = JSON.parse(read(name, "package.json")) as { version: string; license: string };
        return `${name} ${version} (${license})\n\n${read(name, "LICENSE").trim()}\n`;
      });
      this.emitFile({ type: "asset", fileName: "licenses.txt", source: `The page of fsh contains the software and the fonts below.\n\n${texts.join(`\n${"-".repeat(80)}\n\n`)}` });
    },
  };
}
