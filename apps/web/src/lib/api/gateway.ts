/** The web server's own errors (nginx answers these when the API is
 * restarting or unreachable), worded so they are never mistaken for an
 * API or email answer (6 Dec 2026). */
export function gatewayMessage(status: number): string | null {
  if (status === 502 || status === 503 || status === 504) {
    return `The server could not be reached (${status} from the web server). The API may be restarting; try again in a moment.`;
  }
  return null;
}
