import { Link } from "react-router";

export function NotFoundPage() {
  return (
    <div className="max-w-prose py-10">
      <h1 className="display text-5xl">No encontramos esa página</h1>
      <p className="mt-3 text-fog">La dirección no existe o todavía no está disponible.</p>
      <Link to="/" className="mt-5 inline-block underline underline-offset-2 hover:text-tungsten">
        Volver al catálogo
      </Link>
    </div>
  );
}
