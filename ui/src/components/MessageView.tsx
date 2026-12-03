import { useRef, useState, type ReactNode } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Message, ToolCall } from "../store/chat";
import { Check, Copy, Sparkle } from "./Icons";

const label = (name: string) => name.replace(/^[a-z0-9]+_/, "");

function useCopy() {
  const [done, setDone] = useState(false);
  const copy = (text: string) => {
    void navigator.clipboard?.writeText(text);
    setDone(true);
    setTimeout(() => setDone(false), 1400);
  };
  return { done, copy };
}

function ToolChip({ tool }: { tool: ToolCall }) {
  const dot = {
    running: "bg-amber-400 pulse-dot",
    ok: "bg-emerald-400",
    failed: "bg-red-400",
  }[tool.status];
  return (
    <span
      title={tool.args}
      data-testid="tool-chip"
      className="glass inline-flex items-center gap-2 rounded-full px-3 py-1 font-mono text-xs"
    >
      <span aria-hidden className={`size-1.5 rounded-full ${dot}`} />
      {label(tool.name)}
      <span className="sr-only">{tool.status}</span>
    </span>
  );
}

function Pre({ children }: { children?: ReactNode }) {
  const ref = useRef<HTMLPreElement>(null);
  const { done, copy } = useCopy();
  return (
    <div className="group/code relative my-3">
      <button
        aria-label="Copy code"
        onClick={() => copy(ref.current?.textContent ?? "")}
        className="glass absolute right-2 top-2 rounded-lg p-1.5 opacity-0 transition group-hover/code:opacity-100 focus:opacity-100"
      >
        {done ? <Check width={15} height={15} /> : <Copy width={15} height={15} />}
      </button>
      <pre ref={ref}>{children}</pre>
    </div>
  );
}

export function MessageView({ message }: { message: Message }) {
  const { done, copy } = useCopy();

  if (message.role === "user") {
    return (
      <div className="rise flex justify-end">
        <div className="grad-bg max-w-[85%] whitespace-pre-wrap rounded-3xl rounded-br-lg px-4 py-2.5 text-[15.5px] leading-relaxed text-white shadow-lg shadow-violet-500/20">
          {message.text}
        </div>
      </div>
    );
  }

  const thinking = message.pending && !message.text && message.tools.length === 0;
  return (
    <div className="rise group flex items-start gap-3">
      <div className="grad-bg mt-0.5 grid size-8 shrink-0 place-items-center rounded-full text-white shadow-md shadow-violet-500/30">
        <Sparkle width={16} height={16} />
      </div>
      <div className="min-w-0 flex-1">
        {message.tools.length > 0 && (
          <div className="mb-2 flex flex-wrap gap-1.5">
            {message.tools.map((t, i) => (
              <ToolChip key={i} tool={t} />
            ))}
          </div>
        )}
        {thinking && (
          <div className="dots pt-2.5" role="status" aria-label="Thinking">
            <i /><i /><i />
          </div>
        )}
        {message.text && (
          <div className="md">
            <Markdown remarkPlugins={[remarkGfm]} components={{ pre: Pre }}>{message.text}</Markdown>
          </div>
        )}
        {!message.pending && message.text && (
          <button
            aria-label="Copy message"
            onClick={() => copy(message.text)}
            className="mt-1 rounded-lg p-1.5 text-[color:var(--muted)] opacity-0 transition hover:bg-[color:var(--hair)] group-hover:opacity-100 focus:opacity-100"
          >
            {done ? <Check width={15} height={15} /> : <Copy width={15} height={15} />}
          </button>
        )}
      </div>
    </div>
  );
}
