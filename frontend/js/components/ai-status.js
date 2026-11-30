// Estado de una petición a la IA: fase y tiempo transcurrido mientras espera, y causa del fallo.
// Las fases son orientativas (el servidor no informa del progreso): la primera respuesta de un
// modelo grande sin GPU incluye cargarlo en memoria, que puede llevar minutos.
import { h } from "../dom.js";
import { errorState } from "./states.js";

const CONNECTING_MS = 2_000;
const LOADING_HINT_MS = 15_000;

export function aiProgress(workingLabel) {
  const text = h("span", {});
  const element = h("div", { class: "state", role: "status", "aria-live": "polite" }, h("span", { class: "spinner", "aria-hidden": "true" }), text);
  const started = Date.now();
  let timer = null;
  function render() {
    // Si la vista se ha sustituido (navegación, resultado), el contador se detiene solo.
    if (timer && !element.isConnected) return stop();
    const elapsed = Date.now() - started;
    const seconds = Math.floor(elapsed / 1000);
    let phase = workingLabel;
    if (elapsed < CONNECTING_MS) phase = "Conectando con el modelo...";
    else if (elapsed >= LOADING_HINT_MS) phase = `${workingLabel} El modelo puede estar cargándose en memoria: los modelos grandes sin GPU tardan varios minutos.`;
    text.textContent = seconds ? `${phase} (${seconds} s)` : phase;
  }
  function stop() {
    clearInterval(timer);
    timer = null;
  }
  render();
  timer = setInterval(render, 1000);
  return { element, stop };
}

const TITLES = {
  model_not_available: "Error: modelo no disponible",
  model_timeout: "Error: tiempo de espera agotado",
  model_out_of_memory: "Error: memoria insuficiente para el modelo",
  provider_unavailable: "Error: servicio de modelos no disponible",
  provider_error: "Error del servicio de modelos",
  incomplete_response: "Error: respuesta incompleta",
  internal_error: "Error interno",
};

// Título corto de la causa a partir de un ApiError (detail = {code, message}) o un evento SSE.
export function aiErrorTitle(error) {
  const code = error?.code ?? error?.detail?.code;
  if (code && TITLES[code]) return TITLES[code];
  if (typeof code === "string" && code.startsWith("url_")) return "Error: no se pudo acceder a la URL";
  if (error?.status === 0) return "Error: sin conexión con NEXARO";
  if (error?.status === 422 && /modelo/i.test(error.message ?? "")) return TITLES.model_not_available;
  if (error?.status === 422) return "Error en la petición";
  if (error?.status >= 500) return TITLES.internal_error;
  return ""; // error local (p. ej. cancelado por la persona): basta su mensaje
}

export function aiErrorText(error) {
  const title = aiErrorTitle(error);
  return title ? `${title}. ${error.message}` : error.message;
}

export function aiErrorState(error, { onRetry } = {}) {
  return errorState(aiErrorText(error), { onRetry });
}
