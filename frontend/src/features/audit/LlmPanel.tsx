import type { AuditRun, RatingMetrics } from "../../api/types";
import { formatPercent } from "../../lib/audit";

const STARS = [1, 2, 3, 4, 5];

/** L01 y la calibración: cuánto imputó el LLM y qué tan bien lo hace cuando se lo mide. */
export function LlmPanel({ run }: { run: AuditRun }) {
  const { imputation, calibration } = run;

  return (
    <section aria-labelledby="llm" className="mt-14">
      <h2 id="llm" className="display text-4xl">
        LLM
      </h2>
      {imputation === null ? (
        <p className="mt-3 text-fog">Esta corrida no imputó ratings con el LLM.</p>
      ) : (
        <>
          <p className="mt-1 max-w-prose text-sm text-fog">
            Las reseñas con el mismo texto comparten una sola inferencia: el modelo leyó{" "}
            {imputation.texts.toLocaleString("es-AR")} textos para{" "}
            {imputation.reviews.toLocaleString("es-AR")} reseñas sin rating.
          </p>
          <dl className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label="Reseñas sin rating" value={imputation.reviews} />
            <Stat label="Textos inferidos" value={imputation.texts} />
            <Stat label="Imputadas" value={imputation.imputed} />
            <Stat label="Sin resolver" value={imputation.unresolved} />
          </dl>
          <div className="mt-6 grid gap-6 lg:grid-cols-2">
            <StarsChart stars={imputation.stars} />
            {calibration ? (
              <MetricsCard
                title="Calibración"
                caption={`Muestra estratificada de ${calibration.metrics.n} reseñas con rating conocido (${calibration.per_star} por estrella), con el rating oculto al modelo.`}
                metrics={calibration.metrics}
              />
            ) : (
              <p className="rounded-sm bg-panel p-5 text-sm text-fog ring-1 ring-edge">
                Esta corrida no midió la calibración.
              </p>
            )}
          </div>
          {imputation.template_agreement && (
            <div className="mt-6">
              <MetricsCard
                title="Acuerdo con la plantilla"
                caption="Textos imputados que en otras reseñas aparecen con un rating único: se compara la inferencia con ese rating."
                metrics={imputation.template_agreement}
              />
            </div>
          )}
          <details className="mt-6 rounded-sm bg-panel p-4 ring-1 ring-edge">
            <summary className="cursor-pointer font-semibold">
              Prompt del sistema y ejemplos few-shot
            </summary>
            <pre className="mt-3 max-h-80 overflow-auto text-xs leading-relaxed whitespace-pre-wrap text-fog">
              {imputation.system_prompt}
            </pre>
            <p className="mt-3 text-sm text-fog">
              {imputation.few_shot_ids.length} reseñas de ejemplo:{" "}
              <span className="font-mono text-xs break-all">
                {imputation.few_shot_ids.join(", ")}
              </span>
            </p>
          </details>
        </>
      )}
    </section>
  );
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-sm bg-panel p-4 ring-1 ring-edge">
      <dt className="text-sm text-fog">{label}</dt>
      <dd className="mt-1 text-2xl font-semibold tabular-nums">{value.toLocaleString("es-AR")}</dd>
    </div>
  );
}

function StarsChart({ stars }: { stars: number[] }) {
  const max = Math.max(1, ...stars);

  return (
    <figure className="rounded-sm bg-panel p-5 ring-1 ring-edge">
      <figcaption className="font-semibold">Estrellas inferidas</figcaption>
      <ul className="mt-4 flex h-48 items-end gap-3">
        {STARS.map((star, index) => (
          <li
            key={star}
            title={`${star} ★: ${stars[index].toLocaleString("es-AR")} reseñas`}
            className="flex h-full flex-1 flex-col justify-end text-center"
          >
            <span className="mb-1 text-xs tabular-nums">
              {stars[index].toLocaleString("es-AR")}
            </span>
            <span
              aria-hidden="true"
              className="block rounded-t bg-series-1"
              style={{ height: `${(stars[index] / max) * 80}%` }}
            />
            <span className="mt-1.5 text-sm text-fog">
              {star} <span aria-label="estrellas">★</span>
            </span>
          </li>
        ))}
      </ul>
    </figure>
  );
}

function MetricsCard({
  title,
  caption,
  metrics,
}: {
  title: string;
  caption: string;
  metrics: RatingMetrics;
}) {
  const mae =
    metrics.mae === null ? "—" : metrics.mae.toLocaleString("es-AR", { maximumFractionDigits: 2 });

  return (
    <figure className="rounded-sm bg-panel p-5 ring-1 ring-edge">
      <figcaption>
        <span className="font-semibold">{title}</span>
        <span className="mt-1 block text-sm text-fog">{caption}</span>
      </figcaption>
      <dl className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Metric label="Exacta" value={formatPercent(metrics.exact)} />
        <Metric label="A ±1 estrella" value={formatPercent(metrics.within_1)} />
        <Metric label="Error absoluto medio" value={mae} />
        <Metric label="Sin resolver" value={`${metrics.unresolved} de ${metrics.n}`} />
      </dl>
      <ConfusionMatrix confusion={metrics.confusion} />
    </figure>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs text-fog">{label}</dt>
      <dd className="text-xl font-semibold tabular-nums">{value}</dd>
    </div>
  );
}

/** Mapa de calor de un solo tono: la intensidad crece con la cantidad y cada celda lleva su
 * número, así comparar no depende de leer el color. */
function ConfusionMatrix({ confusion }: { confusion: number[][] }) {
  const max = Math.max(1, ...confusion.flat());

  return (
    <div className="mt-5 overflow-x-auto">
      <table className="text-sm">
        <caption className="mb-2 text-left text-xs text-fog">
          Filas: rating real · Columnas: lo que leyó el modelo
        </caption>
        <thead>
          <tr>
            <td />
            {STARS.map((star) => (
              <th key={star} scope="col" className="px-1 pb-1 text-xs font-normal text-fog">
                {star} ★
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {confusion.map((row, real) => (
            <tr key={real}>
              <th scope="row" className="pr-2 text-xs font-normal text-fog">
                {real + 1} ★
              </th>
              {row.map((count, read) => {
                const share = count / max;
                return (
                  <td key={read} className="p-0.5">
                    <span
                      title={`Real ${real + 1} ★, leída como ${read + 1} ★: ${count}`}
                      className={`flex size-11 items-center justify-center rounded-sm tabular-nums ring-1 ring-edge ${
                        real === read ? "font-semibold" : ""
                      } ${share > 0.55 ? "text-ink" : "text-bone"}`}
                      style={{
                        backgroundColor: `color-mix(in oklab, var(--color-series-1) ${Math.round(share * 100)}%, transparent)`,
                      }}
                    >
                      {count}
                    </span>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
