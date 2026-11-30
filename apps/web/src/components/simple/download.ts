import { apiDownload } from "@/lib/api/client";

/** GETs an export from the API and saves it under the server's filename. */
export async function downloadFile(endpoint: string, fallbackName: string): Promise<string> {
  const { blob, filename } = await apiDownload(endpoint);
  const name = filename ?? fallbackName;
  const href = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = href; link.download = name; document.body.appendChild(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(href), 1000);
  return name;
}
