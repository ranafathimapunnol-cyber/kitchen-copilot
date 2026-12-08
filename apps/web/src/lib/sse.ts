/** Server-sent events (POST /api/agent/messages/stream): a tiny parser for
 * the `event:` / `data:` frames the API sends. Pure, so it is unit-tested. */

export type SseEvent = { event: string; data: unknown };

/** Splits buffered text into complete events and the unfinished rest. */
export function parseSse(buffer: string): { events: SseEvent[]; rest: string } {
  const parts = buffer.replace(/\r\n/g, "\n").split("\n\n");
  const rest = parts.pop() ?? "";
  const events: SseEvent[] = [];
  for (const part of parts) {
    let event = "message";
    const data: string[] = [];
    for (const line of part.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
    }
    if (data.length === 0) continue;
    const text = data.join("\n");
    let parsed: unknown = text;
    try { parsed = JSON.parse(text); } catch { /* plain text */ }
    events.push({ event, data: parsed });
  }
  return { events, rest };
}
