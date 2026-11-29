import { MovieCard } from "../../components/MovieCard";
import { SUGGESTED_PROMPTS, stageLabel, type ChatMessage } from "../../lib/chat";

interface ChatMessagesProps {
  messages: readonly ChatMessage[];
  onRetry: (messageId: string) => void;
  onSelectSuggestion: (prompt: string) => void;
}

export function ChatMessages({ messages, onRetry, onSelectSuggestion }: ChatMessagesProps) {
  if (messages.length === 0) {
    return (
      <div className="space-y-4 py-2">
        <p className="text-sm leading-relaxed text-fog">
          Preguntame por géneros, décadas, directores o comparaciones entre películas del catálogo.
          Solo te voy a recomendar títulos que existan en DCIC-Flix26.
        </p>
        <div className="space-y-2">
          <p className="text-xs font-semibold uppercase tracking-wider text-fog">
            Podés probar con
          </p>
          {SUGGESTED_PROMPTS.map((prompt) => (
            <button
              key={prompt}
              type="button"
              onClick={() => onSelectSuggestion(prompt)}
              className="group flex w-full items-center justify-between gap-2 rounded-sm border border-edge bg-ink px-3 py-2 text-left text-sm text-bone transition-colors hover:border-tungsten hover:bg-ink/80"
            >
              <span>{prompt}</span>
              <span
                aria-hidden="true"
                className="shrink-0 text-fog transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-tungsten motion-reduce:transform-none motion-reduce:transition-none"
              >
                →
              </span>
            </button>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div role="log" aria-live="polite" aria-relevant="additions text" className="space-y-4">
      {messages.map((message) =>
        message.role === "user" ? (
          <div key={message.id} className="animate-fade-up flex justify-end">
            <p className="max-w-[85%] whitespace-pre-wrap rounded-sm bg-edge px-3 py-2 text-sm leading-relaxed text-bone">
              {message.content}
            </p>
          </div>
        ) : (
          <div key={message.id} className="animate-fade-up space-y-2.5">
            {message.streaming && !message.content && (
              <div className="flex items-center gap-2 rounded-sm border border-edge bg-ink px-3 py-2 text-xs text-fog">
                <span aria-hidden="true" className="inline-flex items-center gap-1">
                  <span className="typing-dot h-1.5 w-1.5 rounded-full bg-tungsten" />
                  <span
                    className="typing-dot h-1.5 w-1.5 rounded-full bg-tungsten"
                    style={{ animationDelay: "160ms" }}
                  />
                  <span
                    className="typing-dot h-1.5 w-1.5 rounded-full bg-tungsten"
                    style={{ animationDelay: "320ms" }}
                  />
                </span>
                <span>{stageLabel(message.stage)}</span>
              </div>
            )}

            {message.content && (
              <div className="whitespace-pre-wrap rounded-sm border border-edge bg-ink px-3 py-2 text-sm leading-relaxed text-bone">
                {message.content}
                {message.streaming && (
                  <span
                    aria-hidden="true"
                    className="ml-0.5 inline-block h-3.5 w-1.5 animate-pulse bg-tungsten align-middle motion-reduce:animate-none"
                  />
                )}
              </div>
            )}

            {message.error && (
              <div
                role="alert"
                className="rounded-sm border border-alert/40 bg-alert/10 px-3 py-2 text-xs text-bone"
              >
                <p>{message.error}</p>
                <button
                  type="button"
                  onClick={() => onRetry(message.id)}
                  className="mt-1.5 font-semibold underline underline-offset-2 hover:text-tungsten"
                >
                  Volver a intentar
                </button>
              </div>
            )}

            {message.movies && message.movies.length > 0 && (
              <div className="space-y-2 pt-1">
                <p className="text-xs font-semibold uppercase tracking-wider text-fog">
                  Películas en el catálogo
                </p>
                <div className="grid grid-cols-2 gap-3">
                  {message.movies.map((movie) => (
                    <MovieCard key={movie.id} movie={movie} />
                  ))}
                </div>
              </div>
            )}
          </div>
        ),
      )}
    </div>
  );
}
