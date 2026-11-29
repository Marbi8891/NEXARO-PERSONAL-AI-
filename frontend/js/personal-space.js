// Espacio «Personal» del administrador (ADR-0035). Las funciones de equipo (prompts, Conocimiento,
// Finanzas, claves de API) cuelgan de una organización: si un administrador no tiene ninguna, se
// le crea la suya al entrar, en lugar de enseñarle un estado vacío. El resto de usuarios no cambia.
import { api } from "./api.js";
import { getUser } from "./state.js";

export async function organizationsOrPersonal() {
  const { organizations } = await api.organizations();
  if (organizations.length || getUser()?.role !== "admin") return organizations;
  await api.personalSpace();
  return (await api.organizations()).organizations;
}
