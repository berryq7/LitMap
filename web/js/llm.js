/* Optional LLM adapter. Only the research question is sent — NEVER any bibliographic record.
   Default is offline template (core.generateTsOffline). Bring-your-own-key stays in memory only.
   Endpoints below were verified to allow browser-direct CORS (including file:// Origin: null). */
(function (root) {
  "use strict";
  const CORE = root.LitCore;

  const PRESETS = [
    { name: "DeepSeek（推荐）", endpoint: "https://api.deepseek.com/v1/chat/completions", model: "deepseek-chat", keyUrl: "https://platform.deepseek.com/api_keys" },
    { name: "通义千问（阿里）", endpoint: "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions", model: "qwen-plus", keyUrl: "https://bailian.console.aliyun.com/" },
    { name: "Kimi（月之暗面）", endpoint: "https://api.moonshot.cn/v1/chat/completions", model: "moonshot-v1-8k", keyUrl: "https://platform.moonshot.cn/console/api-keys" },
    { name: "OpenAI", endpoint: "https://api.openai.com/v1/chat/completions", model: "gpt-4o-mini", keyUrl: "https://platform.openai.com/api-keys" },
    { name: "自定义（OpenAI 兼容）", endpoint: "", model: "", keyUrl: "" }
  ];
  const settings = { endpoint: PRESETS[0].endpoint, model: PRESETS[0].model, apiKey: "" };

  const SYSTEM_PROMPT = `You are an academic search-strategy assistant for undergraduate literature reviews.
Given a research question, return ONLY a JSON object with keys:
- "concepts": array of 2-4 core concepts
- "synonyms": object mapping each concept to an array of synonyms / related terms (English, suitable for Web of Science)
- "ts": a copy-ready Web of Science Topic Search string, e.g. TS=(("urban green space*" OR "urban park*") AND ("bird*" OR "avian*"))
Rules:
1. Use ONE field tag TS= followed by an OUTER pair of parentheses that wraps the entire Boolean expression. When joining concepts with AND, put each concept's synonyms in its own INNER parentheses, producing double parentheses: TS=((... OR ...) AND (... OR ...)). Never leave a second "AND (...)" group untagged outside the outer parentheses.
2. Put synonyms of ONE concept inside one parenthesized group with OR; join DIFFERENT concepts with AND. Never merge different concepts with OR.
3. Quote only fixed multi-word phrases; use * truncation on core terms (e.g. bird*, corridor*, "green space*") so WoS stemming and plurals are not lost. Do not wrap every term in exact quotes.
4. Use NEAR/n only when appropriate (e.g. NEAR/5), never bare NEAR.
5. Never invent claims about any article. Add a short "note" reminding the user to verify manually and check the hit count.
Do not mention or ask for any bibliographic records. Reply with JSON only.`;

  function interpretError(status, body) {
    if (status === 401 || status === 403) return "API Key 无效或无权限（HTTP " + status + "），请检查密钥是否正确、是否已充值。";
    if (status === 429) return "请求过于频繁或余额不足（HTTP 429），稍后再试或检查账户余额。";
    if (status === 404) return "端点或模型名不对（HTTP 404），请核对 API 端点与模型名称。";
    return "HTTP " + status + "：" + String(body || "").slice(0, 240);
  }

  async function testConnection() {
    if (!settings.apiKey) return { ok: false, message: "请先填入 API Key。" };
    if (!settings.endpoint) return { ok: false, message: "请先选择或填写 API 端点。" };
    try {
      const resp = await fetch(settings.endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Authorization": "Bearer " + settings.apiKey },
        body: JSON.stringify({ model: settings.model, max_tokens: 8, messages: [{ role: "user", content: "ping" }] })
      });
      if (!resp.ok) return { ok: false, message: interpretError(resp.status, await resp.text()) };
      return { ok: true, message: "连接成功！模型 " + settings.model + " 可正常调用。" };
    } catch (e) {
      return { ok: false, message: "网络或 CORS 失败：" + String(e) + "。请检查网络能否访问该服务，或换一个预设端点。" };
    }
  }

  async function generate(question, useLLM) {
    const q = String(question || "").trim();
    if (!q) return { error: "Enter a research question first." };
    if (!useLLM || !settings.apiKey) {
      const offline = CORE.generateTsOffline(q);
      return { ...offline, question: q, source: "offline" };
    }
    try {
      const resp = await fetch(settings.endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Authorization": "Bearer " + settings.apiKey },
        body: JSON.stringify({
          model: settings.model, temperature: 0.2,
          messages: [{ role: "system", content: SYSTEM_PROMPT }, { role: "user", content: q }]
        })
      });
      if (!resp.ok) {
        const body = await resp.text();
        return { ...CORE.generateTsOffline(q), question: q, source: "offline", fallbackReason: interpretError(resp.status, body) };
      }
      const data = await resp.json();
      const content = data.choices && data.choices[0] && data.choices[0].message && data.choices[0].message.content;
      const clean = String(content || "").replace(/^```(?:json)?\s*/i, "").replace(/```\s*$/, "").trim();
      const parsed = JSON.parse(clean);
      const ts = String(parsed.ts || "");
      const check = CORE.checkTsSyntax(ts);
      return {
        question: q,
        concepts: parsed.concepts || [],
        synonyms: parsed.synonyms || {},
        ts, tsCheck: check,
        note: (parsed.note ? parsed.note + " " : "") + "AI draft — verify manually; only the research question was sent.",
        source: "llm"
      };
    } catch (e) {
      return { ...CORE.generateTsOffline(q), question: q, source: "offline", fallbackReason: "LLM call failed: " + String(e) };
    }
  }

  root.LitLLM = { PRESETS, settings, SYSTEM_PROMPT, generate, testConnection };
})(window);
