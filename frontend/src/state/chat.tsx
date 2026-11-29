import { createContext, useCallback, useContext, useRef, type ReactNode } from "react";

type AskHandler = (prompt: string) => void;

interface ChatControlValue {
  askChat: (prompt: string) => void;
  registerAskHandler: (handler: AskHandler | null) => void;
}

const DEFAULT_CONTROL: ChatControlValue = {
  askChat: () => {},
  registerAskHandler: () => {},
};

const ChatControlContext = createContext<ChatControlValue>(DEFAULT_CONTROL);

/** Permite que otras vistas (como la ficha de una película) abran el chat con una consulta. */
export function ChatControlProvider({ children }: { children: ReactNode }) {
  const handlerRef = useRef<AskHandler | null>(null);

  const registerAskHandler = useCallback((handler: AskHandler | null) => {
    handlerRef.current = handler;
  }, []);

  const askChat = useCallback((prompt: string) => {
    handlerRef.current?.(prompt);
  }, []);

  return (
    <ChatControlContext.Provider value={{ askChat, registerAskHandler }}>
      {children}
    </ChatControlContext.Provider>
  );
}

export function useChatControl(): ChatControlValue {
  return useContext(ChatControlContext);
}
