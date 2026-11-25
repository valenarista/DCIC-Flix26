import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { getJson, queryString } from "./http";
import type { MovieSummary, Page, RecommendationList, UserSummary } from "./types";

export const PAGE_SIZE = 24;

export type MovieSort = "title" | "year" | "rating";

export interface MovieQuery {
  q: string;
  genre: string;
  sort: MovieSort;
  page: number;
}

export function useMovies(query: MovieQuery) {
  return useQuery({
    queryKey: ["movies", query],
    queryFn: ({ signal }) =>
      getJson<Page<MovieSummary>>(
        `/api/movies${queryString({ ...query, size: PAGE_SIZE })}`,
        signal,
      ),
    // Al cambiar de página se sigue viendo la anterior hasta que llega la nueva.
    placeholderData: keepPreviousData,
  });
}

export function useGenres() {
  return useQuery({
    queryKey: ["genres"],
    queryFn: ({ signal }) => getJson<string[]>("/api/genres", signal),
    staleTime: 5 * 60_000,
  });
}

export function useUserSearch(q: string, enabled: boolean) {
  return useQuery({
    queryKey: ["users", q],
    enabled,
    queryFn: ({ signal }) => getJson<UserSummary[]>(`/api/users${queryString({ q })}`, signal),
    placeholderData: keepPreviousData,
  });
}

export function useRecommendations(userId: string) {
  return useQuery({
    queryKey: ["recommendations", userId],
    queryFn: ({ signal }) =>
      getJson<RecommendationList>(`/api/recommendations/users/${userId}?k=12`, signal),
  });
}
