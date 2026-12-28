import ts from "typescript";

// The types of contract/fsh.ts as data, read from the file itself with the TypeScript compiler, so that
// an answer can be compared with them. A list of fields typed by hand would compare the page with itself.
// For tests only.

export type Shape =
  | { kind: "text" | "number" | "null" }
  | { kind: "literal"; value: string | number | boolean }
  | { kind: "one-of"; of: Shape[] }
  | { kind: "list"; of: Shape }
  | { kind: "record"; of: Shape }
  | { kind: "object"; fields: Record<string, { shape: Shape; optional: boolean }> };

/** What each call of `FshApi` answers in `data`. */
export function answers(file: string): Record<string, Shape> {
  const options: ts.CompilerOptions = { strict: true, noEmit: true, target: ts.ScriptTarget.ES2023, lib: ["lib.es2024.d.ts", "lib.dom.d.ts"], exactOptionalPropertyTypes: true, types: [] };
  const program = ts.createProgram([file], options);
  const checker = program.getTypeChecker();
  const source = program.getSourceFile(file);
  const module = source && checker.getSymbolAtLocation(source);
  const api = module && checker.getExportsOfModule(module).find((symbol) => symbol.name === "FshApi");
  if (!source || !api) {
    throw new Error(`${file} exports no FshApi`);
  }

  const property = (type: ts.Type, name: string): ts.Type => {
    const found = type.getProperty(name);
    if (!found) {
      throw new Error(`no ${name}`);
    }
    return checker.getTypeOfSymbolAtLocation(found, source);
  };

  function shapeOf(type: ts.Type, path: string): Shape {
    if (type.isUnion()) {
      const [first, ...others] = type.types.filter((one) => !(one.flags & ts.TypeFlags.Undefined)).map((one) => shapeOf(one, path)); // `optional` says it
      return first && others.length === 0 ? first : { kind: "one-of", of: first ? [first, ...others] : [] };
    }
    if (type.isStringLiteral() || type.isNumberLiteral()) {
      return { kind: "literal", value: type.value };
    }
    if (type.flags & ts.TypeFlags.BooleanLiteral) {
      return { kind: "literal", value: checker.typeToString(type) === "true" };
    }
    if (type.flags & ts.TypeFlags.String) {
      return { kind: "text" };
    }
    if (type.flags & ts.TypeFlags.Number) {
      return { kind: "number" };
    }
    if (type.flags & ts.TypeFlags.Null) {
      return { kind: "null" };
    }
    if (checker.isArrayType(type)) {
      return { kind: "list", of: shapeOf(checker.getTypeArguments(type as ts.TypeReference)[0] ?? type, `${path}[]`) };
    }
    const index = type.getStringIndexType();
    if (index) {
      return { kind: "record", of: shapeOf(index, `${path}.*`) };
    }
    if (type.flags & ts.TypeFlags.Object && path.split(".").length < 12) {
      const fields = type.getProperties().map((field) => {
        const own = checker.getTypeOfSymbolAtLocation(field, source as ts.SourceFile);
        return [field.name, { shape: shapeOf(own, `${path}.${field.name}`), optional: (field.flags & ts.SymbolFlags.Optional) !== 0 }] as const;
      });
      return { kind: "object", fields: Object.fromEntries(fields) };
    }
    throw new Error(`${path}: ${checker.typeToString(type)} is no type of an answer`);
  }

  const calls = checker.getDeclaredTypeOfSymbol(api).getProperties();
  return Object.fromEntries(
    calls.map((call) => {
      const signature = checker.getTypeOfSymbolAtLocation(call, source).getCallSignatures()[0];
      const promised = signature && checker.getAwaitedType(signature.getReturnType());
      if (!promised) {
        throw new Error(`${call.name} answers nothing`);
      }
      return [call.name, shapeOf(property(promised, "data"), call.name)] as const;
    }),
  );
}

/** Compares answers with their shapes, and remembers which fields it has seen. */
export class Walk {
  readonly wrong: string[] = [];
  private readonly seen = new Set<string>();
  private readonly shapes: Record<string, Shape>;

  constructor(shapes: Record<string, Shape>) {
    this.shapes = shapes;
  }

  look(call: string, data: unknown): void {
    const shape = this.shapes[call];
    if (!shape) {
      throw new Error(`the contract has no call ${call}`);
    }
    const wrong = this.compare(shape, data, call);
    this.wrong.push(...wrong);
  }

  /** Every field that never had a value; nothing is known about these. */
  unseen(): string[] {
    const all: string[] = [];
    const add = (shape: Shape, path: string) => {
      if (shape.kind === "one-of") {
        shape.of.forEach((one) => add(one, path));
      } else if (shape.kind === "list" || shape.kind === "record") {
        add(shape.of, path + (shape.kind === "list" ? "[]" : ".*"));
      } else if (shape.kind === "object") {
        Object.entries(shape.fields).forEach(([name, field]) => add(field.shape, `${path}.${name}`));
      } else if (shape.kind !== "null") {
        all.push(path);
      }
    };
    Object.entries(this.shapes).forEach(([call, shape]) => add(shape, call));
    return [...new Set(all)].filter((path) => !this.seen.has(path));
  }

  private compare(shape: Shape, value: unknown, path: string): string[] {
    const is = value === null ? "null" : Array.isArray(value) ? "a list" : typeof value;
    switch (shape.kind) {
      case "one-of": {
        const tries = shape.of.map((one) => ({ one, wrong: this.compare(one, value, path) }));
        if (tries.some(({ wrong }) => wrong.length === 0)) {
          return [];
        }
        // Say it of the form that is nearest: an object of another field, not "a string is no null".
        const near = tries.filter(({ one }) => one.kind === (is === "object" ? "object" : is === "a list" ? "list" : "none")).sort((a, b) => a.wrong.length - b.wrong.length)[0];
        return near ? near.wrong : [`${path}: ${is === "string" ? JSON.stringify(value) : is} is none of its forms`];
      }
      case "null":
        return value === null ? [] : [`${path}: ${is}, not null`];
      case "literal":
        return value === shape.value ? this.note(path) : [`${path}: ${JSON.stringify(value)}, not ${JSON.stringify(shape.value)}`];
      case "text":
        return typeof value === "string" ? this.note(path) : [`${path}: ${is}, not a text`];
      case "number":
        return typeof value === "number" ? this.note(path) : [`${path}: ${is}, not a number`];
      case "list":
        return Array.isArray(value) ? value.flatMap((one) => this.compare(shape.of, one, `${path}[]`)) : [`${path}: ${is}, not a list`];
      case "record":
        return is === "object" ? Object.values(value as object).flatMap((one) => this.compare(shape.of, one, `${path}.*`)) : [`${path}: ${is}, not an object`];
      case "object": {
        if (is !== "object") {
          return [`${path}: ${is}, not an object`];
        }
        const own = value as Record<string, unknown>;
        return Object.entries(shape.fields).flatMap(([name, field]) =>
          own[name] === undefined ? (field.optional ? [] : [`${path}.${name}: missing`]) : this.compare(field.shape, own[name], `${path}.${name}`),
        );
      }
    }
  }

  private note(path: string): [] {
    this.seen.add(path);
    return [];
  }
}

/** The same data with another value for every free text; what a union names stays, so each screen still draws it. */
export function mapTexts(shape: Shape, value: unknown, change: (text: string) => string): unknown {
  if (value === null || value === undefined) {
    return value;
  }
  switch (shape.kind) {
    case "text":
      return typeof value === "string" ? change(value) : value;
    case "one-of": {
      if (typeof value === "string") {
        return shape.of.some((one) => one.kind === "literal" && one.value === value) ? value : change(value);
      }
      const form = shape.of.find((one) => (Array.isArray(value) ? one.kind === "list" : one.kind === "object" || one.kind === "record"));
      return form ? mapTexts(form, value, change) : value;
    }
    case "list":
      return (value as unknown[]).map((one) => mapTexts(shape.of, one, change));
    case "record":
      return Object.fromEntries(Object.entries(value as object).map(([name, one]) => [name, mapTexts(shape.of, one, change)]));
    case "object":
      return Object.fromEntries(Object.entries(value as object).map(([name, one]) => [name, shape.fields[name] ? mapTexts(shape.fields[name].shape, one, change) : (one as unknown)]));
    default:
      return value;
  }
}

