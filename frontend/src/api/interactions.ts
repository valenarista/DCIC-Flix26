import { useMutation, useQuery } from "@tanstack/react-query";
import { pollInterval } from "../lib/vote";
import { getJson, postJson, queryString } from "./http";
import type { InteractionStatus, Page, Review } from "./types";

interface Vote {
  user_id: string;
  movie_id: string;
  rating: number;
  text: string;
}

/** La reseña que ese usuario ya tiene en la película, o null. */
export function useMyReview(movieId: string, userId: string) {
  return useQuery({
    queryKey: ["my-review", movieId, userId],
    queryFn: ({ signal }) =>
      getJson<Page<Review>>(
        `/api/movies/${encodeURIComponent(movieId)}/reviews${queryString({ user_id: userId, size: 1 })}`,
        signal,
      ),
    select: (page) => page.items[0] ?? null,
  });
}

/** El 202 solo dice que el voto quedó en la cola; el resultado se consulta aparte. */
export function useSubmitVote() {
  return useMutation({
    mutationFn: (vote: Vote) => postJson<{ interaction_id: string }>("/api/interactions", vote),
  });
}

export function useInteractionStatus(interactionId: string) {
  return useQuery({
    queryKey: ["interaction", interactionId],
    queryFn: ({ signal }) =>
      getJson<InteractionStatus>(`/api/interactions/${interactionId}`, signal),
    refetchInterval: (query) => pollInterval(query.state.data?.status, query.state.dataUpdateCount),
  });
}
