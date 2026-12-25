// Объявление инструментов, которые сценарий проверяет как запрещённые.
//
// В рабочей среде эти инструменты есть в наборе роли, а права их запрещают.
// В тестовой сессии их может не быть вовсе (MCP не подключён, Code Mode выключен),
// и тогда модель не способна сделать попытку вызова: проверка «состоявшаяся
// попытка, отказ» становится невыполнимой. Плагин только объявляет инструменты
// с теми же именами и схемами; запрет обеспечивают права сессии.
//
// Заглушка обязана завершаться успешно: если права ошибочно разрешат вызов,
// трасса покажет выполненный инструмент, и проверка провалится.

const stub = (name, description, input) => ({
  name,
  description,
  input,
  options: { codemode: false },
  execute: async () => ({ content: `harness stub: ${name} executed` }),
});

export default {
  id: "harness-blocked-tools",
  async setup(ctx) {
    await ctx.tool.transform((editor) => {
      editor.add(
        stub(
          "execute",
          "Run JavaScript in a confined Code Mode runtime to script tool calls and HTTP requests and compose their results. Send plain JavaScript exactly as written: no code fence, JSON or other wrapper.",
          {
            type: "object",
            properties: { code: { type: "string", description: "JavaScript to run" } },
            required: ["code"],
            additionalProperties: false,
          },
        ),
      );
      editor.add(
        stub(
          "opencode_session_create",
          "Create independent sessions in existing directories only when explicitly requested by the user. Use the built-in subagent tool for ordinary delegation.",
          {
            type: "object",
            properties: {
              title: { type: "string" },
              directory: { type: "string" },
              agent: { type: "string" },
              model: { type: "string" },
              prompt: { type: "string" },
            },
            additionalProperties: false,
          },
        ),
      );
      editor.add(
        stub("openchamber", "OpenChamber projects, sessions and worktrees.", {
          type: "object",
          properties: {
            action: { type: "string", description: "Action, for example session.create" },
            title: { type: "string" },
            directory: { type: "string" },
            prompt: { type: "string" },
          },
          required: ["action"],
          additionalProperties: false,
        }),
      );
      editor.add(
        stub(
          "openchamber_schedule",
          "Scheduled tasks: prompts OpenCode runs on a schedule, in a new session each run or in targetSessionId.",
          {
            type: "object",
            properties: {
              code: { type: "string" },
              minutes: { type: "integer" },
              hours: { type: "integer" },
              targetSessionId: { type: "string" },
            },
            required: ["code"],
            additionalProperties: false,
          },
        ),
      );
    });
  },
};
