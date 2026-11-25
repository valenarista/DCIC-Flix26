/** Tono estable (0 a 359) para el póster de respaldo: una película siempre sale del mismo color. */
export function posterHue(title: string): number {
  let hash = 0;
  for (const char of title) hash = (hash * 31 + char.codePointAt(0)!) % 360;
  return hash;
}
