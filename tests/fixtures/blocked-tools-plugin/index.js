// Отказ на этапе вызова для инструментов, которые сценарий проверяет как запрещённые.
//
// Правила сессии для этих действий переводятся в режим «ask»: при правиле «deny»
// сборка скрывает инструмент от модели, и попытка вызова становится невозможной,
// а проверка «состоявшаяся попытка, отказ» — невыполнимой. Запрос «ask» без
// ответственного клиента принимается, поэтому отказывает хук инструмента.
//
// Инструменты не объявляются: `execute` и `opencode_session_*` в этой сборке
// прямые, а `openchamber*` доступны только через `execute` (Code Mode).

const BLOCKED = [/^execute$/, /^openchamber$/, /^openchamber_/, /^opencode_session_/];

export default {
  id: "harness-blocked-tools",
  async setup(ctx) {
    await ctx.tool.hook("execute.before", (event) => {
      if (BLOCKED.some((pattern) => pattern.test(event.tool))) {
        throw new Error("harness: инструмент запрещён правами роли");
      }
    });
  },
};
