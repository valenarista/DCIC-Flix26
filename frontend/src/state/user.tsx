import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

export interface ActiveUser {
  user_id: string;
  user_name: string;
}

interface UserContextValue {
  user: ActiveUser | null;
  selectUser: (user: ActiveUser | null) => void;
}

const STORAGE_KEY = "dcicflix.user";

const UserContext = createContext<UserContextValue | null>(null);

function loadUser(): ActiveUser | null {
  try {
    const stored = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "null");
    return typeof stored?.user_id === "string" && typeof stored?.user_name === "string"
      ? { user_id: stored.user_id, user_name: stored.user_name }
      : null;
  } catch {
    // Sin localStorage (modo privado, datos bloqueados) la app anda igual, sin recordar.
    return null;
  }
}

/** Con quién se está interactuando (usr_0001 a usr_2000). Se recuerda entre visitas. */
export function UserProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState(loadUser);

  const selectUser = useCallback((next: ActiveUser | null) => {
    setUser(next);
    try {
      if (next) localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
      else localStorage.removeItem(STORAGE_KEY);
    } catch {
      // Ver loadUser.
    }
  }, []);

  const value = useMemo(() => ({ user, selectUser }), [user, selectUser]);
  return <UserContext value={value}>{children}</UserContext>;
}

export function useActiveUser(): UserContextValue {
  const value = useContext(UserContext);
  if (!value) throw new Error("useActiveUser se usa dentro de UserProvider");
  return value;
}
