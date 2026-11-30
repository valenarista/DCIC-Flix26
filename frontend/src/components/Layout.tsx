import { Link, Outlet } from "react-router";
import { ChatWidget } from "../features/chat/ChatWidget";
import { ChatControlProvider } from "../state/chat";
import { LanguageSelect } from "./LanguageSelect";
import { SearchBox } from "./SearchBox";
import { StatusBanner } from "./StatusBanner";
import { UserSelect } from "./UserSelect";

export function Layout() {
  return (
    <ChatControlProvider>
      <div className="flex min-h-dvh flex-col">
        <a
          href="#contenido"
          className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-2 focus:z-50 focus:bg-bone focus:px-3 focus:py-2 focus:text-ink"
        >
          Saltar al contenido
        </a>
        <header className="sticky top-0 z-20 border-b border-edge/80 bg-ink/85 backdrop-blur-md">
          <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 gap-y-3 px-4 py-3 sm:px-6">
            <Link
              to="/"
              className="display text-3xl tracking-tight transition-opacity hover:opacity-90"
            >
              DCIC-Flix<span className="text-tungsten">26</span>
            </Link>
            <SearchBox />
            <LanguageSelect />
            <UserSelect />
          </div>
        </header>
        <StatusBanner />
        <main id="contenido" className="mx-auto w-full max-w-7xl flex-1 px-4 py-8 sm:px-6">
          <Outlet />
        </main>
        <footer className="mt-16 border-t border-edge/60 bg-ink/60">
          <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-4 gap-y-1 py-6 pl-4 pr-44 text-xs text-fog sm:pl-6 sm:pr-48">
            <span className="display text-base text-bone/80">
              DCIC-Flix<span className="text-tungsten">26</span>
            </span>
            <span>Tópicos Avanzados de Desarrollo Web · DCIC-UNS</span>
          </div>
        </footer>
        <ChatWidget />
      </div>
    </ChatControlProvider>
  );
}
