// Launcher de experiencias: buscar, fijar en la barra lateral, ocultar y volver a las recientes.
// Solo lista lo que existe (experiences.js); las preferencias son de interfaz, por usuario.
import { icon } from "../components/icons.js";
import { pageHeader } from "../components/page-header.js";
import { clear, h } from "../dom.js";
import { availableExperiences, experiencePrefs, toggleFavorite, toggleHidden } from "../experiences.js";

const fold = (text) => String(text ?? "").normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();

export function experiencesView({ container, shell }) {
  shell.setTitle("Experiencias");
  let query = "";
  let showHidden = false;
  const search = h("input", {
    id: "experience-search",
    class: "launcher-search",
    type: "search",
    placeholder: "Buscar experiencias",
    "aria-label": "Buscar experiencias",
    autocomplete: "off",
    oninput: (event) => {
      query = fold(event.target.value.trim());
      draw();
    },
  });
  const results = h("div", { class: "launcher" });
  const body = h("div", { class: "page-body stack experiences-page" },
    pageHeader({ description: "Las herramientas de NEXARO. Fija las que más uses para tenerlas en la barra lateral." }),
    h("div", { class: "launcher-search-wrap" }, icon("search", { size: 18 }), search),
    results,
  );
  container.append(body);

  function tile(experience, prefs) {
    const favorite = prefs.favorites.includes(experience.id);
    const hidden = prefs.hidden.includes(experience.id);
    return h("li", { class: `launcher-item${hidden ? " is-hidden" : ""}` },
      h("a", { class: "launcher-link", href: experience.href },
        h("span", { class: "launcher-icon", "aria-hidden": "true" }, icon(experience.icon, { size: 20 })),
        h("span", { class: "launcher-copy" }, h("strong", {}, experience.name), h("span", {}, experience.description)),
      ),
      h("div", { class: "launcher-actions" },
        hidden
          ? null
          : h("button", { class: `icon-button${favorite ? " is-on" : ""}`, type: "button", "aria-pressed": String(favorite), "aria-label": `${favorite ? "Quitar de" : "Fijar en"} la barra lateral: ${experience.name}`, title: favorite ? "Quitar de la barra lateral" : "Fijar en la barra lateral", onclick: () => { toggleFavorite(experience.id); draw(); } }, icon("star", { size: 16 })),
        h("button", { class: "icon-button", type: "button", "aria-pressed": String(hidden), "aria-label": `${hidden ? "Mostrar" : "Ocultar"}: ${experience.name}`, title: hidden ? "Mostrar" : "Ocultar", onclick: () => { toggleHidden(experience.id); draw(); } }, icon(hidden ? "plus" : "close", { size: 16 })),
      ),
    );
  }

  function section(title, items, prefs) {
    if (!items.length) return null;
    return h("section", { class: "launcher-section", "aria-label": title }, h("h2", {}, title), h("ul", { class: "launcher-grid" }, items.map((e) => tile(e, prefs))));
  }

  function draw() {
    const prefs = experiencePrefs();
    const all = availableExperiences();
    const visible = all.filter((e) => !prefs.hidden.includes(e.id));
    const hidden = all.filter((e) => prefs.hidden.includes(e.id));
    clear(results);
    if (query) {
      const found = all.filter((e) => fold(`${e.name} ${e.description} ${e.category}`).includes(query));
      results.append(found.length ? section("Resultados", found, prefs) : h("p", { class: "hint" }, "Ninguna experiencia coincide."));
      return;
    }
    const byId = (ids) => ids.map((id) => visible.find((e) => e.id === id)).filter(Boolean);
    results.append(
      section("Fijadas", byId(prefs.favorites), prefs),
      section("Recientes", byId(prefs.recent), prefs),
      ...[...new Set(visible.map((e) => e.category))].map((category) => section(category, visible.filter((e) => e.category === category), prefs)),
    );
    if (hidden.length) {
      results.append(h("button", { class: "text-link link-button launcher-toggle", type: "button", "aria-expanded": String(showHidden), onclick: () => { showHidden = !showHidden; draw(); } }, showHidden ? "Esconder las ocultas" : `Ver ocultas (${hidden.length})`));
      if (showHidden) results.append(section("Ocultas", hidden, prefs));
    }
  }
  draw();
}
