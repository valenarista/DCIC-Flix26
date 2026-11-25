import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { getJson, queryString } from "./http";
import type { Movie, MovieSummary, Page, RecommendationList, Review, UserSummary } from "./types";

export const PAGE_SIZE = 24;
export const REVIEWS_PAGE_SIZE = 10;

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

export function useMovie(movieId: string) {
  return useQuery({
    queryKey: ["movie", movieId],
    queryFn: ({ signal }) => getJson<Movie>(`/api/movies/${encodeURIComponent(movieId)}`, signal),
  });
}

export function useMovieReviews(movieId: string, page: number) {
  return useQuery({
    queryKey: ["reviews", movieId, page],
    queryFn: ({ signal }) =>
      getJson<Page<Review>>(
        `/api/movies/${encodeURIComponent(movieId)}/reviews${queryString({ page, size: REVIEWS_PAGE_SIZE })}`,
        signal,
      ),
    // Solo se conserva la página anterior dentro de la misma película.
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[1] === movieId ? previous : undefined,
  });
}

export function useSimilarMovies(movieId: string) {
  return useQuery({
    queryKey: ["similar", movieId],
    queryFn: ({ signal }) =>
      getJson<RecommendationList>(
        `/api/recommendations/movies/${encodeURIComponent(movieId)}/similar?k=12`,
        signal,
      ),
  });
}
