// Pure helpers for the advisor chat: day separators, grouping, and a small safe formatter for the advisor's answers.
// Nothing here touches the DOM or React, so it is covered by scripts/chat-format.test.ts.

export interface ChatMessage {
  id: string;
  seq: number;
  role: "user" | "assistant";
  text: string;
  tools_used: string[];
  created_at: string;
}

// ------------------------------------------------------------------------------------------------ time and days
export function clockTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

/** The calendar day in the viewer's own time zone (not UTC), so a message sent at 23:50 stays on the day it was sent. */
export function dayKey(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function dayLabel(iso: string, now: Date = new Date()): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const startOf = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const days = Math.round((startOf(now) - startOf(d)) / 86_400_000);
  if (days === 0) return "Today";
  if (days === 1) return "Yesterday";
  if (days > 1 && days < 7) return d.toLocaleDateString([], { weekday: "long" });
  return d.toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" });
}

// --------------------------------------------------------------------------------------------------- the thread
export type ThreadItem =
  | { kind: "day"; key: string; label: string }
  | { kind: "message"; message: ChatMessage; startsRun: boolean };

/** Messages (oldest first) with a day chip before each new day. `startsRun` marks the first bubble of a run from the same sender. */
export function buildThread(messages: ChatMessage[], now: Date = new Date()): ThreadItem[] {
  const items: ThreadItem[] = [];
  let lastDay = "";
  let lastRole = "";
  for (const m of messages) {
    const d = new Date(m.created_at);
    const key = Number.isNaN(d.getTime()) ? "" : dayKey(d);
    if (key && key !== lastDay) {
      items.push({ kind: "day", key, label: dayLabel(m.created_at, now) });
      lastDay = key;
      lastRole = "";                                    // a new day always starts a new run
    }
    items.push({ kind: "message", message: m, startsRun: m.role !== lastRole });
    lastRole = m.role;
  }
  return items;
}

/** "get_batch_performance" -> "batch performance"; repeats removed. */
export function toolsLabel(tools: string[]): string {
  return [...new Set(tools)].map((t) => t.replace(/_/g, " ").replace(/^get /, "")).join(", ");
}

// ------------------------------------------------------------------------------------- formatting an answer
export interface ListItem { text: string; sub?: ListBlock }
export interface ListBlock { type: "ul" | "ol"; items: ListItem[] }
export type Block =
  | { type: "p"; text: string }
  | ListBlock
  | { type: "table"; header: string[]; rows: string[][] };

export const isList = (b: Block): b is ListBlock => b.type === "ul" || b.type === "ol";

const LIST_LINE = /^(\s*)([-*•]|\d+[.)])\s+(.*)$/;
const TABLE_RULE = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;

const cells = (line: string) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
const indentOf = (spaces: string) => spaces.replace(/\t/g, "    ").length;
const kindOf = (marker: string): "ul" | "ol" => (/^\d/.test(marker) ? "ol" : "ul");

/**
 * Reads a list starting at lines[start], following the indentation: a more indented line becomes a sub-list of the item above it,
 * a less indented one closes it. Returns where the list ended. A change between bullets and numbers at the top level ends the list.
 */
function readList(lines: string[], start: number): { block: ListBlock; next: number } {
  const first = LIST_LINE.exec(lines[start])!;
  const root: ListBlock = { type: kindOf(first[2]), items: [] };
  const stack: { indent: number; list: ListBlock }[] = [{ indent: indentOf(first[1]), list: root }];
  let i = start;
  for (; i < lines.length; i++) {
    const m = LIST_LINE.exec(lines[i]);
    if (!m) break;
    const indent = indentOf(m[1]);
    const kind = kindOf(m[2]);
    while (stack.length > 1 && indent < stack[stack.length - 1].indent) stack.pop();          // a shallower line closes the deeper lists
    const top = stack[stack.length - 1];
    if (indent > top.indent && top.list.items.length > 0) {                                      // deeper than the current level: a sub-list
      const parent = top.list.items[top.list.items.length - 1];
      parent.sub = { type: kind, items: [{ text: m[3] }] };
      stack.push({ indent, list: parent.sub });
      continue;
    }
    if (stack.length === 1 && kind !== root.type) break;                                         // top level switched bullets <-> numbers
    top.list.items.push({ text: m[3] });
  }
  return { block: root, next: i };
}

/** Splits an answer into paragraphs, (nested) bullet and numbered lists, and tables. Anything it does not recognise stays a paragraph. */
export function parseBlocks(text: string): Block[] {
  const lines = text.replace(/\r\n?/g, "\n").split("\n");
  const blocks: Block[] = [];
  let para: string[] = [];
  const flush = () => { if (para.length) { blocks.push({ type: "p", text: para.join("\n") }); para = []; } };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (!line.trim()) { flush(); continue; }
    if (line.includes("|") && i + 1 < lines.length && TABLE_RULE.test(lines[i + 1]) && lines[i + 1].includes("-")) {
      flush();
      const header = cells(line);
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) { rows.push(cells(lines[i])); i++; }
      i--;
      blocks.push({ type: "table", header, rows });
      continue;
    }
    if (LIST_LINE.test(line)) {
      flush();
      const { block, next } = readList(lines, i);
      blocks.push(block);
      i = next - 1;
      continue;
    }
    const heading = /^\s*#{1,4}\s+(.*)$/.exec(line);
    if (heading) { flush(); blocks.push({ type: "p", text: `**${heading[1].replace(/\*\*/g, "")}**` }); continue; }
    para.push(line);
  }
  flush();
  return blocks;
}

export type Inline = { type: "text" | "bold" | "italic" | "code"; text: string };

const isWord = (ch: string | undefined) => ch !== undefined && /[\p{L}\p{N}_]/u.test(ch);

/**
 * **bold**, *italic* and `code` only. The result is plain data that React renders as text, so no markup in an answer can ever be
 * executed. A lone asterisk is only emphasis when it hugs the words (like *this*), never in "2 * 3 = 6" or "5*4".
 */
export function parseInline(text: string): Inline[] {
  const out: Inline[] = [];
  const re = /\*\*([^*\n]+?)\*\*|`([^`\n]+?)`|\*([^*\s][^*\n]*?)\*/g;
  let last = 0;
  for (let m = re.exec(text); m; m = re.exec(text)) {
    if (m[3] !== undefined) {
      const before = text[m.index - 1];
      const after = text[m.index + m[0].length];
      if (isWord(before) || before === "*" || isWord(after) || after === "*" || /\s$/.test(m[3])) { re.lastIndex = m.index + 1; continue; }
    }
    if (m.index > last) out.push({ type: "text", text: text.slice(last, m.index) });
    out.push(m[1] !== undefined ? { type: "bold", text: m[1] } : m[2] !== undefined ? { type: "code", text: m[2] } : { type: "italic", text: m[3] });
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push({ type: "text", text: text.slice(last) });
  return out;
}
