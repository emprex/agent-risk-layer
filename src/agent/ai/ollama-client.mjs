import { performance } from 'node:perf_hooks';

const DEFAULT_OLLAMA_URL = 'http://127.0.0.1:11434';
const DEFAULT_MODEL = 'qwen3:4b-instruct';
const DEFAULT_TIMEOUT_MS = 60000;

function resolveTimeoutMs(explicitTimeoutMs) {
  if (Number.isFinite(explicitTimeoutMs) && explicitTimeoutMs > 0) {
    return explicitTimeoutMs;
  }

  const configured = Number.parseInt(
    String(process.env.ARL_AI_TIMEOUT_MS || '').trim(),
    10
  );

  return Number.isFinite(configured) && configured > 0
    ? configured
    : DEFAULT_TIMEOUT_MS;
}

export async function askLocalOllama({
  messages,
  fetchImpl = globalThis.fetch,
  baseUrl =
    process.env.ARL_OLLAMA_URL ||
    process.env.OLLAMA_URL ||
    DEFAULT_OLLAMA_URL,
  model =
    process.env.ARL_AI_MODEL ||
    DEFAULT_MODEL,
  timeoutMs,
  jsonMode = false,
  maxOutputTokens,
  jsonSchema,
  temperature,
  think,
  contextTokens,
  includeMetrics = false
} = {}) {
  const started = performance.now();
  const metrics = (payload = {}) => {
    if (!includeMetrics) return {};
    const safeNumber = n => Number.isFinite(n) && n >= 0 ? n : null;
    const ms = n => safeNumber(n) === null ? null : Math.round(n / 1e6);
    return {metrics:{
      elapsed_ms: Math.round(performance.now() - started),
      load_ms: ms(payload.load_duration),
      prompt_tokens: safeNumber(payload.prompt_eval_count),
      prompt_ms: ms(payload.prompt_eval_duration),
      output_tokens: safeNumber(payload.eval_count),
      output_ms: ms(payload.eval_duration)
    }};
  };
  const resolvedTimeoutMs = resolveTimeoutMs(timeoutMs);
  if (typeof fetchImpl !== 'function') {
    return {
      available: false,
      reason: 'fetch_unavailable',
      ...metrics()
    };
  }

  const controller = new AbortController();
  const timer = setTimeout(
    () => controller.abort(),
    resolvedTimeoutMs
  );

  try {
    const response = await fetchImpl(
      `${String(baseUrl).replace(/\/$/, '')}/api/chat`,
      {
        method: 'POST',
        headers: {
          'content-type': 'application/json'
        },
        body: JSON.stringify({
          model,
          stream: false,
          messages,
          ...(jsonMode ? {format:jsonSchema || 'json'} : {}),
          ...(typeof think === 'boolean' ? {think} : {}),
          ...((Number.isSafeInteger(maxOutputTokens) && maxOutputTokens >= 128 && maxOutputTokens <= 2048)
            || (Number.isFinite(temperature) && temperature >= 0 && temperature <= 1)
            || (Number.isSafeInteger(contextTokens) && contextTokens >= 1024 && contextTokens <= 32768)
            ? {options:{
              ...(Number.isSafeInteger(maxOutputTokens) && maxOutputTokens >= 128 && maxOutputTokens <= 2048
                ? {num_predict:maxOutputTokens} : {}),
              ...(Number.isFinite(temperature) && temperature >= 0 && temperature <= 1
                ? {temperature} : {}),
              ...(Number.isSafeInteger(contextTokens) && contextTokens >= 1024 && contextTokens <= 32768
                ? {num_ctx:contextTokens} : {})
            }} : {})
        }),
        signal: controller.signal
      }
    );

    if (!response.ok) {
      return {
        available: false,
        reason: `ollama_http_${response.status}`,
        ...metrics()
      };
    }

    const payload = await response.json();
    const content = String(
      payload?.message?.content || ''
    ).trim();

    if (jsonMode && payload?.done_reason === 'length') {
      return {available:false,reason:'ollama_output_truncated',...metrics(payload)};
    }

    if (!content) {
      return {
        available: false,
        reason: 'ollama_empty_response',
        ...metrics(payload)
      };
    }

    return {
      available: true,
      model,
      content,
      ...(jsonMode ? {completionReason:payload?.done_reason || null} : {}),
      ...metrics(payload)
    };
  } catch (error) {
    return {
      available: false,
      reason:
        error?.name === 'AbortError'
          ? 'ollama_timeout'
          : 'ollama_unavailable',
      ...metrics()
    };
  } finally {
    clearTimeout(timer);
  }
}
