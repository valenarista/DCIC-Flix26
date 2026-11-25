export type PageItem = number | "gap";

/** Páginas a mostrar: la primera, la última y las vecinas de la actual, con huecos entre medio. */
export function pageWindow(current: number, total: number): PageItem[] {
  const wanted = new Set([1, total, current - 1, current, current + 1]);
  const pages = [...wanted].filter((page) => page >= 1 && page <= total).sort((a, b) => a - b);
  const items: PageItem[] = [];
  for (const [index, page] of pages.entries()) {
    if (index > 0 && page - pages[index - 1] > 1) items.push("gap");
    items.push(page);
  }
  return items;
}
