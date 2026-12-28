// The accepted look: look.json holds the SHA-256 of every picture, by its place in shots/. `node e2e/look.mjs`
// compares all of them after a full run and names each that differs, is missing or is new; `--write` takes them over.
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import process from "node:process";

const taken = Object.fromEntries(
  readdirSync("shots", { recursive: true })
    .map((name) => name.replaceAll("\\", "/"))
    .filter((name) => name.endsWith(".png"))
    .sort()
    .map((name) => [name, createHash("sha256").update(readFileSync(`shots/${name}`)).digest("hex")]),
);
if (process.argv.includes("--write")) {
  writeFileSync("look.json", `${JSON.stringify(taken, null, 1)}\n`);
} else {
  const { widths, screens } = JSON.parse(readFileSync("design.json", "utf8"));
  const states = Object.entries(screens).flatMap(([screen, spec]) => Object.entries(spec.states).filter(([, text]) => !text.startsWith("none:")).map(([state]) => `${screen}/${state}.png`));
  const wanted = Object.keys(widths).flatMap((width) => states.map((state) => `${width}/${state}`));
  const look = JSON.parse(readFileSync("look.json", "utf8"));
  const wrong = [
    ...wanted.filter((name) => !(name in look)).map((name) => `${name}: look.json has no line for it`),
    ...Object.keys(look).filter((name) => !wanted.includes(name)).map((name) => `${name}: look.json has a line, design.json no such state`),
    ...wanted.filter((name) => !(name in taken)).map((name) => `${name}: no picture was taken`),
    ...Object.keys(taken).filter((name) => name in look && taken[name] !== look[name]).map((name) => `${name}: another picture than the accepted one`),
  ];
  process.stdout.write(wrong.length > 0 ? `${wrong.sort().join("\n")}\n${wrong.length} differences from the accepted look\n` : `${wanted.length} pictures are the accepted ones\n`);
  process.exitCode = wrong.length > 0 ? 1 : 0;
}
