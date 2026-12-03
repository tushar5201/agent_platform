import { useChat } from "../store/context";
import { Plus, Sparkle, Trash } from "./Icons";

export function Sidebar({ open, onClose }: { open: boolean; onClose: () => void }) {
  const conversations = useChat((s) => s.conversations);
  const activeId = useChat((s) => s.activeId);
  const streaming = useChat((s) => s.streaming);
  const newChat = useChat((s) => s.newChat);
  const selectChat = useChat((s) => s.selectChat);
  const deleteChat = useChat((s) => s.deleteChat);
  const dismiss = () => {
    if (window.innerWidth < 768) onClose();
  };

  if (!open) return null;
  return (
    <>
      <div className="fixed inset-0 z-20 bg-black/30 backdrop-blur-sm md:hidden" onClick={onClose} aria-hidden />
      <aside
        aria-label="Conversations"
        className="glass fixed inset-y-3 left-3 z-30 flex w-[18.5rem] flex-col rounded-3xl p-3 md:static md:inset-auto md:z-auto"
      >
        <div className="flex items-center gap-2.5 px-2 pb-4 pt-1">
          <span className="grad-bg grid size-9 place-items-center rounded-xl text-white shadow-md shadow-violet-500/30">
            <Sparkle width={18} height={18} />
          </span>
          <span className="font-serif text-2xl leading-none">Agent Platform</span>
        </div>
        <button
          onClick={() => {
            newChat();
            dismiss();
          }}
          disabled={streaming}
          className="grad-bg mb-4 flex items-center justify-center gap-2 rounded-2xl px-4 py-2.5 font-medium text-white shadow-lg shadow-violet-500/25 transition hover:brightness-110 disabled:opacity-50"
        >
          <Plus width={18} height={18} /> New chat
        </button>
        <p className="px-3 pb-1 text-xs font-medium uppercase tracking-wider text-[color:var(--muted)]">Recent</p>
        <nav className="-mx-1 flex-1 space-y-0.5 overflow-y-auto px-1">
          {conversations.map((c) => (
            <div
              key={c.id}
              className={`group flex items-center rounded-xl transition ${
                c.id === activeId ? "bg-[color:var(--glass-strong)] shadow-sm" : "hover:bg-[color:var(--hair)]"
              }`}
            >
              <button
                onClick={() => {
                  void selectChat(c.id);
                  dismiss();
                }}
                className="min-w-0 flex-1 truncate px-3 py-2 text-left text-sm"
              >
                {c.title}
              </button>
              <button
                aria-label={`Delete ${c.title}`}
                onClick={() => deleteChat(c.id)}
                className="mr-1 rounded-lg p-1.5 text-[color:var(--muted)] opacity-0 transition hover:text-red-500 focus:opacity-100 group-hover:opacity-100"
              >
                <Trash width={15} height={15} />
              </button>
            </div>
          ))}
          {conversations.length === 0 && (
            <p className="px-3 py-2 text-sm text-[color:var(--muted)]">No chats yet</p>
          )}
        </nav>
        <p className="px-3 pt-3 text-xs text-[color:var(--muted)]">LangGraph · MCP · Streaming</p>
      </aside>
    </>
  );
}
