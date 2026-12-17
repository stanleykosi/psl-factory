import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';

import { describe, expect, it } from 'vitest';

const SRC = join(__dirname, '..', 'src');
const COMPONENTS = join(SRC, 'components');
// A browser date, month or date-time input: type="date", type='month', type={"datetime-local"}.
const NATIVE = /\btype\s*=\s*\{?\s*["'`](date|month|datetime-local)["'`]/;

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return path === COMPONENTS ? [] : files(path);
    return /\.(tsx?|jsx?)$/.test(name) ? [path] : [];
  });
}

describe('date and month pickers', () => {
  it('are the design system\'s (DateField, DateRangeField, MonthField), never a browser input, outside the components folder', () => {
    const found = files(SRC).flatMap((path) =>
      readFileSync(path, 'utf8')
        .split('\n')
        .flatMap((line, at) => (NATIVE.test(line) ? [`${relative(SRC, path)}:${at + 1}`] : [])),
    );
    expect(found).toEqual([]);
  });

  it('the guard sees the forms it exists for', () => {
    for (const bad of ['<input type="date" />', "<TextField type='month' />", '<input type={"datetime-local"} />', '<input type = "date"']) expect(NATIVE.test(bad)).toBe(true);
    for (const good of ['<input type="text" />', 'field.type === "date"', '<DateField time />']) expect(NATIVE.test(good)).toBe(false);
  });
});
