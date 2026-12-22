// Run: npx tsx scripts/chat-format.test.ts   (the advisor chat's day chips, message grouping and answer formatting)
import { buildThread, clockTime, dayKey, dayLabel, parseBlocks, parseInline, toolsLabel, type ChatMessage } from "../src/lib/chat-format";
let pass = 0, fail = 0;
const ok = (c: boolean, m: string) => { c ? pass++ : (fail++, console.log("FAIL:", m)); };
const eq = (a: unknown, b: unknown, m: string) => ok(JSON.stringify(a) === JSON.stringify(b), `${m}\n   got ${JSON.stringify(a)}\n   want ${JSON.stringify(b)}`);

// ---- days (built from local dates so the test holds in any time zone)
const now = new Date(2026, 11, 20, 15, 30);                                   // Sun 20 Dec 2026, local
const at = (y: number, mo: number, d: number, h = 12, mi = 0) => new Date(y, mo, d, h, mi).toISOString();
eq(dayLabel(at(2026, 11, 20, 0, 5), now), "Today", "just after midnight is still today");
eq(dayLabel(at(2026, 11, 19, 23, 59), now), "Yesterday", "late yesterday");
const midweek = dayLabel(at(2026, 11, 16), now);
ok(midweek.length > 0 && midweek !== "Today" && midweek !== "Yesterday" && !/2026/.test(midweek), "within a week shows just the weekday name (no date)");
ok(/2026/.test(dayLabel(at(2026, 10, 1), now)) && /Nov/.test(dayLabel(at(2026, 10, 1), now)), "older shows the full date");
eq(dayLabel("not a date", now), "", "a bad date gives no label rather than 'Invalid Date'");
eq(dayKey(new Date(2026, 0, 5)), "2026-01-05", "day key is zero-padded and local");
ok(/\d/.test(clockTime(at(2026, 11, 20, 14, 5))) && clockTime("nope") === "", "clock time, and blank for a bad value");

// ---- thread
const msg = (seq: number, role: "user" | "assistant", iso: string): ChatMessage => ({ id: String(seq), seq, role, text: `m${seq}`, tools_used: [], created_at: iso });
const thread = buildThread([
  msg(1, "user", at(2026, 11, 19, 9)), msg(2, "assistant", at(2026, 11, 19, 9, 1)), msg(3, "assistant", at(2026, 11, 19, 9, 2)),
  msg(4, "user", at(2026, 11, 20, 8)), msg(5, "assistant", at(2026, 11, 20, 8, 1)),
], now);
eq(thread.map((t) => (t.kind === "day" ? `day:${t.label}` : `m${t.message.seq}${t.startsRun ? "*" : ""}`)),
   ["day:Yesterday", "m1*", "m2*", "m3", "day:Today", "m4*", "m5*"], "day chips appear once per day; the first bubble of each run is marked");
eq(buildThread([], now), [], "an empty chat has no items");
const sameRoleAcrossMidnight = buildThread([msg(1, "user", at(2026, 11, 19, 23, 59)), msg(2, "user", at(2026, 11, 20, 0, 1))], now);
ok(sameRoleAcrossMidnight.filter((t) => t.kind === "message" && t.startsRun).length === 2, "a new day starts a new run even for the same sender");

eq(toolsLabel(["get_batch_performance", "get_insights", "get_insights"]), "batch performance, insights", "tools are named plainly with repeats removed");
eq(toolsLabel([]), "", "no tools, no label");

// ---- answer formatting
eq(parseBlocks("Hello\nworld\n\nSecond paragraph"), [{ type: "p", text: "Hello\nworld" }, { type: "p", text: "Second paragraph" }], "paragraphs split on blank lines");
eq(parseBlocks("Intro:\n- one\n- two\n* three\nAfter"), [{ type: "p", text: "Intro:" }, { type: "ul", items: ["one", "two", "three"] }, { type: "p", text: "After" }], "bullet lists");
eq(parseBlocks("1. first\n2) second"), [{ type: "ol", items: ["first", "second"] }], "numbered lists");
eq(parseBlocks("| Animal | Gain |\n|---|---:|\n| 101 | 0.4 |\n| 102 | 0.6 |\nDone"),
   [{ type: "table", header: ["Animal", "Gain"], rows: [["101", "0.4"], ["102", "0.6"]] }, { type: "p", text: "Done" }], "pipe tables");
eq(parseBlocks("a | b but not a table"), [{ type: "p", text: "a | b but not a table" }], "a lone pipe stays text");
eq(parseBlocks("## Summary\nok"), [{ type: "p", text: "**Summary**" }, { type: "p", text: "ok" }], "headings become bold lines");
eq(parseBlocks(""), [], "empty text has no blocks");
eq(parseBlocks("x\r\ny"), [{ type: "p", text: "x\ny" }], "windows line endings are handled");

eq(parseInline("Total **KES 4,500** for `feed`."), [{ type: "text", text: "Total " }, { type: "bold", text: "KES 4,500" }, { type: "text", text: " for " }, { type: "code", text: "feed" }, { type: "text", text: "." }], "bold and code");
eq(parseInline("2 * 3 = 6 and **unclosed"), [{ type: "text", text: "2 * 3 = 6 and **unclosed" }], "stray asterisks are left alone");
const hostile = parseInline("<img src=x onerror=alert(1)> **<b>x</b>**");
ok(hostile.every((p) => typeof p.text === "string") && hostile.some((p) => p.type === "text" && p.text.includes("<img")), "markup is carried as plain text only (React escapes it when rendering)");

console.log(`chat-format tests: ${pass} passed, ${fail} failed`); process.exit(fail ? 1 : 0);
