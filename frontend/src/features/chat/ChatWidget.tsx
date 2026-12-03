import { useEffect, useId, useRef, useState } from "react";
import { streamChat } from "../../api/chat";
import { ApiError } from "../../api/http";
import type { ChatStreamEvent, SystemStatus } from "../../api/types";
import { FeatureGate } from "../../components/FeatureGate";
import { buildChatHistory, chatInputProblem, type ChatMessage } from "../../lib/chat";
import { useChatControl } from "../../state/chat";
import { useSystemStatus } from "../../state/status";
import { useActiveUser } from "../../state/user";
import { ChatComposer } from "./ChatComposer";
import { ChatMessages } from "./ChatMessages";

function nextId(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

function ChatLocked({ status }: { status: SystemStatus | null }) {
  const progress = status?.curation.progress ?? null;
  const failed = status?.curation.status === "failed";
  const loadingModel = status?.phase === "INDEXING" && status.recommender.status === "ready";
  return (
    <div className="space-y-3 border-l-2 border-tungsten pl-4 text-sm">
      <p>
        {loadingModel
          ? "El chat cinéfilo se habilita apenas termine de cargarse el recomendador."
          : status?.phase === "INDEXING"
            ? "El chat cinéfilo se habilita apenas termine de entrenarse el recomendador."
            : "El chat cinéfilo se habilita cuando terminan la curación del catálogo y el modelo."}
      </p>
      {progress !== null && (
        <div className={failed ? undefined : "progress-live"}>
          <progress value={progress} max={1} aria-label="Avance de la curación" />
        </div>
      )}
      <p className="text-xs text-fog">Se activa solo, no hace falta recargar.</p>
    </div>
  );
}

/** Widget flotante de chat cinéfilo RAG (PLAN.md §8 y §9). Montado en Layout para conservar
 * la conversación al abrir tarjetas de películas citadas. */
export function ChatWidget() {
  const { user } = useActiveUser();
  const { status } = useSystemStatus();
  const { registerAskHandler } = useChatControl();
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);
  const [streaming, setStreaming] = useState(false);

  const panelId = useId();
  const toggleRef = useRef<HTMLButtonElement>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (!open) return;
    endRef.current?.scrollIntoView({ block: "end" });
  }, [open, messages]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        toggleRef.current?.focus();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open]);

  const stopStream = () => {
    abortRef.current?.abort();
    abortRef.current = null;
  };

  const resetChat = () => {
    stopStream();
    setMessages([]);
    setDraft("");
    setValidationError(null);
    setStreaming(false);
  };

  const sendPrompt = async (rawText: string, baseMessages: ChatMessage[] = messages) => {
    const problem = chatInputProblem(rawText);
    if (problem) {
      setValidationError(problem);
      return;
    }

    stopStream();
    const text = rawText.trim();
    const history = buildChatHistory(baseMessages);
    const userMsg: ChatMessage = { id: nextId("u"), role: "user", content: text };
    const assistantId = nextId("a");
    const placeholder: ChatMessage = {
      id: assistantId,
      role: "assistant",
      content: "",
      stage: "analyzing",
      streaming: true,
    };

    setValidationError(null);
    setDraft("");
    setMessages([...baseMessages, userMsg, placeholder]);
    setStreaming(true);

    const controller = new AbortController();
    abortRef.current = controller;
    let receivedTerminal = false;

    const patchAssistant = (updater: (current: ChatMessage) => ChatMessage) => {
      setMessages((prev) => prev.map((msg) => (msg.id === assistantId ? updater(msg) : msg)));
    };

    const handleEvent = (event: ChatStreamEvent) => {
      if (event.type === "status") {
        patchAssistant((msg) => ({ ...msg, stage: event.stage }));
      } else if (event.type === "token") {
        patchAssistant((msg) => ({
          ...msg,
          stage: null,
          content: msg.content + event.text,
        }));
      } else if (event.type === "done") {
        receivedTerminal = true;
        patchAssistant((msg) => ({
          ...msg,
          stage: null,
          streaming: false,
          movies: event.movies,
        }));
      } else if (event.type === "error") {
        receivedTerminal = true;
        patchAssistant((msg) => ({
          ...msg,
          stage: null,
          streaming: false,
          error: event.message,
        }));
      }
    };

    try {
      await streamChat(
        { message: text, history, user_id: user?.user_id ?? null },
        handleEvent,
        controller.signal,
      );
      if (!receivedTerminal && !controller.signal.aborted) {
        patchAssistant((msg) => ({
          ...msg,
          stage: null,
          streaming: false,
          error: msg.content ? null : "El asistente cerró la respuesta sin contenido.",
        }));
      }
    } catch (error) {
      if (controller.signal.aborted) {
        patchAssistant((msg) => ({ ...msg, stage: null, streaming: false }));
      } else {
        const message =
          error instanceof ApiError
            ? error.message
            : "No pudimos conectar con el asistente. Probá de nuevo.";
        patchAssistant((msg) => ({
          ...msg,
          stage: null,
          streaming: false,
          error: message,
        }));
      }
    } finally {
      if (abortRef.current === controller) {
        abortRef.current = null;
        setStreaming(false);
      }
    }
  };

  const handleRetry = (assistantId: string) => {
    const index = messages.findIndex((msg) => msg.id === assistantId);
    if (index <= 0) return;
    const promptMsg = messages[index - 1];
    if (promptMsg.role !== "user") return;
    void sendPrompt(promptMsg.content, messages.slice(0, index - 1));
  };

  const chatEnabled = Boolean(status?.features.chat);
  const sendPromptRef = useRef(sendPrompt);
  const chatEnabledRef = useRef(chatEnabled);

  useEffect(() => {
    sendPromptRef.current = sendPrompt;
    chatEnabledRef.current = chatEnabled;
  });

  useEffect(() => {
    registerAskHandler((prompt: string) => {
      setOpen(true);
      if (chatEnabledRef.current) {
        void sendPromptRef.current(prompt);
      }
    });
    return () => registerAskHandler(null);
  }, [registerAskHandler]);

  return (
    <div className="fixed bottom-5 right-5 z-40 flex flex-col items-end gap-3">
      {open && (
        <section
          id={panelId}
          aria-label="Chat cinéfilo"
          className="animate-panel-in flex h-[36rem] max-h-[calc(100vh-6rem)] w-[26rem] max-w-[calc(100vw-2rem)] flex-col overflow-hidden rounded-sm border border-edge border-t-tungsten/50 bg-panel shadow-2xl shadow-black/70"
        >
          <header className="flex items-start justify-between gap-3 border-b border-edge bg-ink/90 px-4 py-3 backdrop-blur-sm">
            <div className="min-w-0">
              <h2 className="display text-2xl">Chat cinéfilo</h2>
              <p className="mt-0.5 truncate text-xs text-fog">
                {user ? `Perfil activo: ${user.user_name}` : "Sin perfil activo"}
              </p>
            </div>
            <div className="flex shrink-0 items-center gap-2">
              {messages.length > 0 && (
                <button
                  type="button"
                  onClick={resetChat}
                  className="rounded-sm border border-edge px-2 py-1 text-xs text-fog transition-colors hover:border-fog hover:text-bone"
                >
                  Nueva charla
                </button>
              )}
              <button
                type="button"
                aria-label="Cerrar chat"
                onClick={() => {
                  setOpen(false);
                  toggleRef.current?.focus();
                }}
                className="rounded-sm border border-edge px-2 py-1 text-xs text-fog transition-colors hover:border-fog hover:text-bone"
              >
                ✕
              </button>
            </div>
          </header>

          <div className="flex-1 overflow-y-auto px-4 py-3">
            <FeatureGate feature="chat" fallback={(current) => <ChatLocked status={current} />}>
              {status?.phase === "DEGRADED" && (
                <p className="mb-3 rounded-sm border border-edge bg-ink px-3 py-2 text-xs text-fog">
                  El recomendador no responde: las sugerencias usan búsqueda directa en el catálogo.
                </p>
              )}
              <ChatMessages
                messages={messages}
                onRetry={handleRetry}
                onSelectSuggestion={(prompt) => void sendPrompt(prompt)}
              />
              <div ref={endRef} />
            </FeatureGate>
          </div>

          {chatEnabled && (
            <ChatComposer
              value={draft}
              onChange={(next) => {
                setDraft(next);
                if (validationError) setValidationError(null);
              }}
              onSubmit={() => void sendPrompt(draft)}
              onStop={stopStream}
              streaming={streaming}
              errorText={validationError}
            />
          )}
        </section>
      )}

      <button
        ref={toggleRef}
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((current) => !current)}
        className="flex items-center gap-2 rounded-sm border border-tungsten/70 bg-panel/95 px-4 py-2.5 text-sm font-semibold text-bone shadow-lg shadow-black/50 backdrop-blur-sm transition-all duration-150 hover:-translate-y-0.5 hover:bg-tungsten hover:text-ink hover:shadow-xl motion-reduce:transform-none motion-reduce:transition-none"
      >
        <svg
          aria-hidden="true"
          viewBox="0 0 20 20"
          fill="currentColor"
          className="h-4 w-4 shrink-0"
        >
          <path d="M3.5 4A1.5 1.5 0 0 0 2 5.5v7A1.5 1.5 0 0 0 3.5 14H6v2.75a.5.5 0 0 0 .82.38L10.6 14h5.9a1.5 1.5 0 0 0 1.5-1.5v-7A1.5 1.5 0 0 0 16.5 4h-13Z" />
        </svg>
        <span>{open ? "Ocultar chat" : "Chat cinéfilo"}</span>
        {chatEnabled && !open && (
          <span aria-hidden="true" className="h-2 w-2 rounded-full bg-signal" />
        )}
      </button>
    </div>
  );
}
