/** Cola con un máximo de tareas en curso. Una tarea cuyo `signal` se aborta mientras espera
 * sale de la cola sin ejecutarse. */
export function createLimiter(max: number) {
  let running = 0;
  const waiting: (() => void)[] = [];

  return function run<T>(task: () => Promise<T>, signal?: AbortSignal): Promise<T> {
    return new Promise<T>((resolve, reject) => {
      if (signal?.aborted) {
        reject(signal.reason);
        return;
      }
      const start = () => {
        signal?.removeEventListener("abort", cancel);
        running++;
        task()
          .then(resolve, reject)
          .finally(() => {
            running--;
            waiting.shift()?.();
          });
      };
      const cancel = () => {
        waiting.splice(waiting.indexOf(start), 1);
        reject(signal?.reason);
      };

      if (running < max) {
        start();
      } else {
        waiting.push(start);
        signal?.addEventListener("abort", cancel, { once: true });
      }
    });
  };
}
