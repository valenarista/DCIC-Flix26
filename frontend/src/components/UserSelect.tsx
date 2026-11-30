import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { useUserSearch } from "../api/catalog";
import type { UserSummary } from "../api/types";
import { useDebouncedValue } from "../hooks/useDebouncedValue";
import { userInitials } from "../lib/format";
import { useActiveUser } from "../state/user";

const SEARCH_DELAY_MS = 250;

/** Elige con qué usuario del catálogo se interactúa. Patrón combobox con lista (ARIA 1.2). */
export function UserSelect() {
  const { user, selectUser } = useActiveUser();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [active, setActive] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const listId = useId();

  const search = useDebouncedValue(text.trim(), SEARCH_DELAY_MS);
  const { data: users = [], isError } = useUserSearch(search, open);

  useEffect(() => {
    if (!open) return;
    input.current?.focus();
    const closeOutside = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", closeOutside);
    return () => document.removeEventListener("pointerdown", closeOutside);
  }, [open]);

  const close = () => {
    setOpen(false);
    button.current?.focus();
  };

  const choose = (chosen: UserSummary | null) => {
    selectUser(chosen && { user_id: chosen.user_id, user_name: chosen.user_name });
    close();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((index) => Math.min(index + 1, users.length - 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((index) => Math.max(index - 1, 0));
    } else if (event.key === "Enter" && users[active]) {
      event.preventDefault();
      choose(users[active]);
    } else if (event.key === "Escape") {
      close();
    }
  };

  return (
    <div ref={root} className="relative ml-auto sm:ml-0">
      <button
        ref={button}
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className="flex items-center gap-2 rounded-sm border border-edge bg-panel/80 px-3 py-1.5 text-sm transition-colors hover:border-fog"
      >
        {user ? (
          <span
            aria-hidden="true"
            className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-tungsten/15 text-[10px] font-bold text-tungsten"
          >
            {userInitials(user.user_name)}
          </span>
        ) : (
          <span className="text-fog">Perfil</span>
        )}
        <span className="font-semibold">{user ? user.user_name : "Elegir usuario"}</span>
        <svg
          aria-hidden="true"
          viewBox="0 0 16 16"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.75"
          className={`h-3.5 w-3.5 shrink-0 text-fog transition-transform duration-150 motion-reduce:transition-none ${open ? "rotate-180" : ""}`}
        >
          <path strokeLinecap="round" strokeLinejoin="round" d="m4 6 4 4 4-4" />
        </svg>
      </button>

      {open && (
        <div className="animate-panel-in absolute right-0 z-30 mt-2 w-80 max-w-[calc(100vw-2rem)] rounded-sm border border-edge bg-panel p-2 shadow-2xl shadow-black/60">
          <input
            ref={input}
            type="search"
            role="combobox"
            aria-expanded="true"
            aria-controls={listId}
            aria-autocomplete="list"
            aria-activedescendant={users[active] ? `${listId}-${users[active].user_id}` : undefined}
            aria-label="Buscar usuario"
            placeholder="Nombre o usr_0042"
            value={text}
            onChange={(event) => {
              setText(event.target.value);
              setActive(0);
            }}
            onKeyDown={onKeyDown}
            className="w-full rounded-sm border border-edge bg-ink px-3 py-2 text-sm transition-colors placeholder:text-fog focus:border-tungsten"
          />
          <ul
            id={listId}
            role="listbox"
            aria-label="Usuarios"
            className="mt-2 max-h-72 overflow-y-auto"
          >
            {users.map((candidate, index) => (
              <li
                key={candidate.user_id}
                id={`${listId}-${candidate.user_id}`}
                role="option"
                aria-selected={candidate.user_id === user?.user_id}
                onClick={() => choose(candidate)}
                onMouseMove={() => setActive(index)}
                className={`cursor-pointer rounded-sm px-3 py-2 text-sm transition-colors ${index === active ? "bg-edge" : ""}`}
              >
                <span className="block font-semibold">{candidate.user_name}</span>
                <span className="block text-xs text-fog">
                  {candidate.user_id}, {candidate.review_count} reseñas
                </span>
              </li>
            ))}
          </ul>
          {isError && <p className="px-3 py-2 text-sm text-alert">No pudimos buscar usuarios.</p>}
          {!isError && users.length === 0 && (
            <p className="px-3 py-2 text-sm text-fog">No hay usuarios que coincidan.</p>
          )}
          {user && (
            <button
              type="button"
              onClick={() => choose(null)}
              className="mt-1 w-full rounded-sm px-3 py-2 text-left text-sm text-fog transition-colors hover:bg-edge hover:text-bone"
            >
              Dejar de usar este perfil
            </button>
          )}
        </div>
      )}
    </div>
  );
}
