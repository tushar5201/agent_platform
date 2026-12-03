import { useMemo, useState } from "react";
import { Calc, Clock, Key, Menu, Moon, Note, Sun } from "./components/Icons";
import { Chat, type Suggestion } from "./components/Chat";
import { Sidebar } from "./components/Sidebar";
import { demoApi, type ChatApi } from "./lib/api";
import { useTheme } from "./lib/theme";
import { createChatStore } from "./store/chat";
import { ChatProvider } from "./store/context";

const SUGGESTIONS: Suggestion[] = [
    { title: "Check the time", hint: "Current time in Asia/Kolkata", prompt: "What time is it in Asia/Kolkata?", icon: Clock },
    { title: "Do some math", hint: "Safe calculator tool", prompt: "What is (12 + 8) * 3 ** 2?", icon: Calc },
    { title: "Read my notes", hint: "Includes a prompt-injection demo", prompt: "List my notes and read note 3", icon: Note },
    { title: "Run whoami", hint: "See how your token is passed", prompt: "Run whoami", icon: Key },
];

/** Pass a custom `api` (e.g. Authorization Bearer headers) to embed this UI in another app. */
export default function App({ api = demoApi }: { api?: ChatApi }) {
    const store = useMemo(() => createChatStore(api), [api]);
    const [open, setOpen] = useState(() => window.innerWidth >= 768);
    const { theme, toggle } = useTheme();
    return (
        <ChatProvider store={store}>
            <div className="relative h-full overflow-hidden">
                <div className="aurora" aria-hidden>
                    <span className="b1" /><span className="b2" /><span className="b3" />
                </div>
                <div className="relative z-10 flex h-full gap-3 p-3 pt-[max(0.75rem,env(safe-area-inset-top))] md:p-4">
                    <Sidebar open={open} onClose={() => setOpen(false)} />
                    <main className="glass flex min-w-0 flex-1 flex-col overflow-hidden rounded-3xl">
                        <header className="flex items-center gap-1 px-3 py-2.5">
                            <button
                                aria-label="Toggle sidebar"
                                onClick={() => setOpen((o) => !o)}
                                className="rounded-xl p-2 transition hover:bg-[color:var(--hair)]"
                            >
                                <Menu />
                            </button>
                            <span className="flex-1" />
                            <button
                                aria-label="Toggle theme"
                                onClick={toggle}
                                className="rounded-xl p-2 transition hover:bg-[color:var(--hair)]"
                            >
                                {theme === "dark" ? <Sun /> : <Moon />}
                            </button>
                        </header>
                        <Chat suggestions={SUGGESTIONS} />
                    </main>
                </div>
            </div>
        </ChatProvider>
    );
}
