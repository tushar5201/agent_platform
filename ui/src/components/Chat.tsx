import { useEffect, useMemo, useRef, type ComponentType, type SVGProps } from "react";
import { useChat } from "../store/context";
import { Composer } from "./Composer";
import { MessageView } from "./MessageView";

export interface Suggestion {
  title: string;
  hint: string;
  prompt: string;
  icon: ComponentType<SVGProps<SVGSVGElement>>;
}

const greeting = () => {
  const h = new Date().getHours();
  return h < 12 ? "Good morning." : h < 18 ? "Good afternoon." : "Good evening.";
};

export function Chat({ suggestions = [] }: { suggestions?: Suggestion[] }) {
  const messages = useChat((s) => s.messages);
  const streaming = useChat((s) => s.streaming);
  const activeId = useChat((s) => s.activeId);
  const loading = useChat((s) => s.loading);
  const error = useChat((s) => s.error);
  const notice = useChat((s) => s.notice);
  const disclaimer = useChat((s) => s.disclaimer);
  const send = useChat((s) => s.send);
  const stop = useChat((s) => s.stop);
  const logRef = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const hello = useMemo(greeting, []);

  useEffect(() => {
    const el = logRef.current;
    if (el && messages.length > 0 && stick.current) el.scrollTo({ top: el.scrollHeight });
  }, [messages]);

  return (
    <div className="flex h-full min-h-0 min-w-0 flex-1 flex-col">
      <div
        ref={logRef}
        onScroll={(e) => {
          const el = e.currentTarget;
          stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
        }}
        role="log"
        aria-live="polite"
        aria-label="Conversation"
        className="flex-1 overflow-y-auto px-4 pb-4 pt-6 md:px-8"
      >
        <div className="mx-auto flex max-w-3xl flex-col gap-6">
          {messages.length === 0 && !activeId && (
            <div className="rise pt-[4vh] text-center md:pt-[8vh]">
              <h1 className="font-serif text-4xl leading-tight tracking-tight sm:text-5xl md:text-6xl">
                {hello}
                <br />
                <em className="grad-text pr-1">What shall we explore?</em>
              </h1>
              <p className="mx-auto mt-4 max-w-md text-[color:var(--muted)]">
                Ask anything the connected tools can reach. Answers stream live, and every tool call is shown.
              </p>
              <div className="mx-auto mt-8 grid max-w-2xl grid-cols-2 gap-3 md:mt-10">
                {suggestions.map((s) => (
                  <button
                    key={s.title}
                    onClick={() => send(s.prompt)}
                    className="glass group flex flex-col items-start justify-start rounded-2xl p-3 text-left transition sm:p-4 hover:-translate-y-0.5 hover:bg-[color:var(--glass-strong)]"
                  >
                    <span className="grad-bg mb-2 grid size-9 sm:mb-3 place-items-center rounded-xl text-white shadow-md shadow-violet-500/25">
                      <s.icon width={18} height={18} />
                    </span>
                    <span className="block font-medium">{s.title}</span>
                    <span className="mt-0.5 block text-xs text-[color:var(--muted)] sm:text-sm">{s.hint}</span>
                  </button>
                ))}
              </div>
            </div>
          )}
          {loading && (
            <p role="status" className="pt-10 text-center text-[color:var(--muted)]">
              Loading conversation…
            </p>
          )}
          {messages.map((m) => (
            <MessageView key={m.id} message={m} />
          ))}
          {notice && (
            <p className="glass rounded-2xl px-4 py-2 text-sm text-amber-600 dark:text-amber-300">{notice}</p>
          )}
          {error && (
            <p role="alert" className="glass rounded-2xl border-red-400/40 px-4 py-2 text-sm text-red-600 dark:text-red-300">
              {error}
            </p>
          )}
        </div>
      </div>
      <div className="px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-1 md:px-8">
        <div className="mx-auto max-w-3xl">
          <Composer streaming={streaming} onSend={send} onStop={stop} />
          <p className="mt-2 text-center text-xs text-[color:var(--muted)]">
            {disclaimer ?? "Enter to send, Shift+Enter for a new line"}
          </p>
        </div>
      </div>
    </div>
  );
}
