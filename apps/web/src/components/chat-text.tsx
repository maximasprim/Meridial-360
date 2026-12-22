import { memo } from "react";
import { parseBlocks, parseInline } from "@/lib/chat-format";

function Inline({ text }: { text: string }) {
  return (
    <>
      {parseInline(text).map((p, i) =>
        p.type === "bold" ? <strong key={i} className="font-semibold">{p.text}</strong>
        : p.type === "code" ? <code key={i} className="rounded bg-black/5 px-1 text-[0.88em]">{p.text}</code>
        : <span key={i}>{p.text}</span>,
      )}
    </>
  );
}

/**
 * An answer from the advisor, laid out: paragraphs, bullet and numbered lists, and tables. Built only from React elements and plain
 * text (never raw HTML), so nothing in an answer can inject markup. Anything it does not recognise is shown as ordinary text.
 */
export const ChatText = memo(function ChatText({ text }: { text: string }) {
  return (
    <div className="space-y-1.5 break-words">
      {parseBlocks(text).map((b, i) => {
        if (b.type === "ul") return <ul key={i} className="list-disc space-y-0.5 pl-5">{b.items.map((it, j) => <li key={j}><Inline text={it} /></li>)}</ul>;
        if (b.type === "ol") return <ol key={i} className="list-decimal space-y-0.5 pl-5">{b.items.map((it, j) => <li key={j}><Inline text={it} /></li>)}</ol>;
        if (b.type === "table") {
          return (
            <div key={i} className="-mx-1 overflow-x-auto">
              <table className="min-w-full border-collapse text-[13px]">
                <thead><tr>{b.header.map((h, j) => <th key={j} className="border-b border-black/15 px-1.5 py-1 text-left font-semibold"><Inline text={h} /></th>)}</tr></thead>
                <tbody>{b.rows.map((r, j) => <tr key={j}>{r.map((c, k) => <td key={k} className="border-b border-black/5 px-1.5 py-1 align-top"><Inline text={c} /></td>)}</tr>)}</tbody>
              </table>
            </div>
          );
        }
        return <p key={i} className="whitespace-pre-line"><Inline text={b.text} /></p>;
      })}
    </div>
  );
});
