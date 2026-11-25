import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router";
import "./index.css";
import { Layout } from "./components/Layout";
import { AuditPage } from "./pages/AuditPage";
import { HomePage } from "./pages/HomePage";
import { MoviePage } from "./pages/MoviePage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { LanguageProvider } from "./state/language";
import { StatusProvider } from "./state/status";
import { UserProvider } from "./state/user";

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 30_000, retry: 1, refetchOnWindowFocus: false } },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <StatusProvider>
        <UserProvider>
          <LanguageProvider>
            <BrowserRouter>
              <Routes>
                <Route element={<Layout />}>
                  <Route index element={<HomePage />} />
                  <Route path="movies/:movieId" element={<MoviePage />} />
                  {/* Ruta oculta: sin enlace en la navegación, se abre por URL directa. */}
                  <Route path="audit" element={<AuditPage />} />
                  <Route path="*" element={<NotFoundPage />} />
                </Route>
              </Routes>
            </BrowserRouter>
          </LanguageProvider>
        </UserProvider>
      </StatusProvider>
    </QueryClientProvider>
  </StrictMode>,
);
