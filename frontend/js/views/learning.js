// Learning Hub (ADR-0032): currículo propio con progreso y notas personales.
// A la izquierda, los cursos con sus lecciones y su estado; a la derecha, la lección abierta.
// URL: #/learning/<curso>/<lección>. Sin lección: se abre la que estaba en curso.
import { api } from "../api.js";
import { emptyState, errorState, loadingState } from "../components/states.js";
import { toast } from "../components/toast.js";
import { clear, h } from "../dom.js";
import { renderMarkdown } from "../markdown.js";
import { navigate } from "../router.js";
import { rememberAgent, setChatDraft } from "../state.js";

const STATUS = { not_started: "Pendiente", in_progress: "En curso", completed: "Completada" };
const lessonHref = (courseId, lessonId) => `#/learning/${encodeURIComponent(courseId)}/${encodeURIComponent(lessonId)}`;

export async function learningView({ container, params, shell }) {
  shell.setTitle("Learning Hub");
  const [courseId = null, lessonId = null] = params;
  const layout = h("div", { class: "writing learning" });
  const list = h("nav", { class: "writing-list", "aria-label": "Cursos y lecciones" });
  const pane = h("div", { class: "writing-pane" });
  layout.append(list, pane);
  container.append(layout);
  pane.append(loadingState());

  let courses;
  try {
    courses = (await api.learningCourses()).courses;
  } catch (error) {
    clear(pane).append(errorState(error.message, { onRetry: () => { clear(container); learningView({ container, params, shell }); } }));
    return;
  }
  if (!layout.isConnected) return;
  renderList();

  if (!courseId || !lessonId) {
    const current = await api.learningContinue().then((r) => r.lesson, () => null);
    if (!layout.isConnected) return; // el usuario ya se fue a otra vista: no se le devuelve aquí
    const first = courses[0]?.lessons[0];
    if (current) return navigate(`/learning/${encodeURIComponent(current.course_id)}/${encodeURIComponent(current.lesson_id)}`);
    if (first) return navigate(`/learning/${encodeURIComponent(courses[0].id)}/${encodeURIComponent(first.id)}`);
    clear(pane).append(emptyState({ title: "Sin cursos", text: "Todavía no hay lecciones disponibles." }));
    return;
  }
  await openLesson();

  function renderList() {
    clear(list);
    for (const course of courses) {
      const done = course.completed_count;
      list.append(h("section", { class: "learning-course" },
        h("h2", { class: "learning-course-title" }, course.title),
        h("p", { class: "hint" }, `${course.level}, ${done} de ${course.lesson_count} completadas`),
        h("progress", { max: String(course.lesson_count), value: String(done), "aria-label": `Progreso de ${course.title}: ${done} de ${course.lesson_count}` }),
        h("ul", {}, course.lessons.map((lesson) => {
          const active = course.id === courseId && lesson.id === lessonId;
          return h("li", {}, h("a", {
            href: lessonHref(course.id, lesson.id),
            class: `writing-link${active ? " active" : ""}`,
            "aria-current": active ? "page" : null,
          }, h("strong", {}, `${lesson.order}. ${lesson.title}`), h("small", { class: `lesson-status is-${lesson.status}` }, STATUS[lesson.status])));
        })),
      ));
    }
  }

  async function openLesson() {
    let lesson;
    try {
      lesson = await api.learningLesson(courseId, lessonId);
    } catch (error) {
      clear(pane).append(errorState(error.message));
      return;
    }
    const status = h("select", { id: "learning-status", "aria-label": "Estado de la lección" },
      Object.entries(STATUS).map(([value, label]) => h("option", { value, selected: value === lesson.progress.status }, label)));
    const notes = h("textarea", { id: "learning-notes", rows: "5", maxlength: "3000", placeholder: "Lo que quieras recordar de esta lección" });
    notes.value = lesson.progress.notes ?? "";
    const save = h("button", { class: "button primary", type: "button", onclick: saveProgress }, "Guardar progreso");
    const tutor = h("button", { class: "button secondary", type: "button", onclick: askTutor }, "Preguntar al tutor");

    async function saveProgress() {
      save.disabled = true;
      try {
        const progress = await api.learningProgress(courseId, lessonId, { status: status.value, notes: notes.value });
        lesson.progress = progress;
        const course = courses.find((c) => c.id === courseId);
        const item = course?.lessons.find((l) => l.id === lessonId);
        if (item) item.status = progress.status;
        if (course) course.completed_count = course.lessons.filter((l) => l.status === "completed").length;
        renderList();
        toast("Progreso guardado.");
      } catch (error) {
        toast(error.message, { error: true });
      } finally {
        save.disabled = false;
      }
    }

    // El tutor recibe la lección como borrador del chat; el usuario lo revisa antes de enviarlo.
    function askTutor() {
      rememberAgent("tutor");
      setChatDraft(`Estoy estudiando «${lesson.title}» (${lesson.course_title}). Explícame los conceptos con un ejemplo y dame pistas progresivas para este ejercicio, sin resolverlo:\n\n${lesson.exercise}`);
      navigate("/chat");
    }

    clear(pane).append(h("article", { class: "writing-sheet learning-lesson" },
      h("p", { class: "hint" }, `${lesson.course_title}, lección ${lesson.order}`),
      h("div", { class: "learning-content" }, renderMarkdown(lesson.content)),
      h("section", { class: "learning-exercise" }, h("h2", {}, "Ejercicio"), h("p", {}, lesson.exercise)),
      h("section", { class: "learning-progress" },
        h("h2", {}, "Tu progreso"),
        h("label", { class: "field" }, h("span", {}, "Estado"), status),
        h("label", { class: "field" }, h("span", {}, "Notas"), notes),
        h("div", { class: "learning-actions" }, save, tutor),
      ),
    ));
  }
}
