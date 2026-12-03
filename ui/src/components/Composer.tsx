import { useRef, useState, type KeyboardEvent } from "react";
import { ArrowUp, Stop } from "./Icons";

interface Props {
  streaming: boolean;
  onSend: (text: string) => void;
  onStop: () => void;
  maxLength?: number;
}

export function Composer({ streaming, onSend, onStop, maxLength = 2000 }: Props) {
  const [text, setText] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);

  const submit = () => {
    if (!text.trim() || streaming) return;
    onSend(text);
    setText("");
    if (ref.current) ref.current.style.height = "auto";
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  };

  return (
    <div className="glass-strong flex items-end gap-2 rounded-[28px] p-2 pl-5 transition focus-within:ring-2 focus-within:ring-violet-400/50">
      <textarea
        ref={ref}
        aria-label="Message"
        rows={1}
        value={text}
        maxLength={maxLength}
        placeholder="Message Agent Platform…"
        onChange={(e) => {
          setText(e.target.value);
          e.target.style.height = "auto";
          e.target.style.height = `${Math.min(e.target.scrollHeight, 160)}px`;
        }}
        onKeyDown={onKey}
        className="max-h-40 min-h-10 flex-1 resize-none bg-transparent py-2 text-[15.5px] outline-none placeholder:text-[color:var(--muted)]"
      />
      {streaming ? (
        <button
          aria-label="Stop"
          onClick={onStop}
          className="grid size-10 shrink-0 place-items-center rounded-full bg-[color:var(--ink)] text-[color:var(--bg)] transition hover:scale-105"
        >
          <Stop width={16} height={16} />
        </button>
      ) : (
        <button
          aria-label="Send"
          onClick={submit}
          disabled={!text.trim()}
          className="grad-bg grid size-10 shrink-0 place-items-center rounded-full text-white shadow-lg shadow-violet-500/30 transition hover:scale-105 disabled:scale-100 disabled:opacity-35 disabled:shadow-none"
        >
          <ArrowUp width={19} height={19} />
        </button>
      )}
    </div>
  );
}
