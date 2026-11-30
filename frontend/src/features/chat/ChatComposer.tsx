import { useId, type FormEvent, type KeyboardEvent } from "react";
import { CHAT_MESSAGE_MAX } from "../../lib/chat";

interface ChatComposerProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  onStop: () => void;
  streaming: boolean;
  errorText: string | null;
}

export function ChatComposer({
  value,
  onChange,
  onSubmit,
  onStop,
  streaming,
  errorText,
}: ChatComposerProps) {
  const inputId = useId();

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!streaming) onSubmit();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      if (!streaming) onSubmit();
    }
  };

  return (
    <form onSubmit={handleSubmit} className="border-t border-edge bg-panel p-3">
      <label htmlFor={inputId} className="sr-only">
        Escribí tu consulta para el chat cinéfilo
      </label>
      <textarea
        id={inputId}
        rows={2}
        maxLength={CHAT_MESSAGE_MAX}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={handleKeyDown}
        disabled={streaming}
        placeholder="Pedí una recomendación o compará películas…"
        className="w-full resize-none rounded-sm border border-edge bg-ink px-3 py-2 text-sm text-bone transition-colors placeholder:text-fog focus:border-tungsten disabled:opacity-60"
      />
      {errorText && (
        <p role="alert" className="mt-1.5 text-xs text-alert">
          {errorText}
        </p>
      )}
      <div className="mt-2 flex items-center justify-between gap-2">
        <span className="text-xs text-fog">
          {value.length > CHAT_MESSAGE_MAX * 0.8
            ? `${value.length} / ${CHAT_MESSAGE_MAX}`
            : "Enter para enviar"}
        </span>
        {streaming ? (
          <button
            type="button"
            onClick={onStop}
            className="rounded-sm border border-edge px-3 py-1.5 text-xs font-semibold text-bone transition-colors hover:border-alert hover:text-alert"
          >
            Detener
          </button>
        ) : (
          <button
            type="submit"
            disabled={!value.trim()}
            className="rounded-sm bg-bone px-3 py-1.5 text-xs font-semibold text-ink transition-colors hover:bg-tungsten disabled:opacity-50"
          >
            Enviar
          </button>
        )}
      </div>
    </form>
  );
}
