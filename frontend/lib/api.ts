import type {
  ApiErrorBody, ExportResponse, ExtractionResponse, Project,
  ProviderStatus, SymbolModel, UploadResponse,
} from "./types";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
    this.name = "ApiError";
  }
}

async function handle<T>(response: Response): Promise<T> {
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body: ApiErrorBody = await response.json();
      if (body?.detail) detail = body.detail;
    } catch {}
    throw new ApiError(response.status, detail);
  }
  return response.json() as Promise<T>;
}

export async function createProject(params: {
  partNumber: string; reference: string; datasheet: File; images: File[];
}): Promise<UploadResponse> {
  const form = new FormData();
  form.set("part_number", params.partNumber);
  form.set("reference", params.reference || "U");
  form.set("datasheet", params.datasheet);
  for (const image of params.images) form.append("images", image);
  const response = await fetch("/api/projects", { method: "POST", body: form });
  return handle<UploadResponse>(response);
}

export async function getProject(projectId: string): Promise<Project> {
  const response = await fetch(`/api/projects/${projectId}`);
  return handle<Project>(response);
}

export async function extractPins(projectId: string, provider?: string | null): Promise<ExtractionResponse> {
  const response = await fetch(`/api/projects/${projectId}/extract`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ provider: provider ?? null }),
  });
  return handle<ExtractionResponse>(response);
}

export async function getSymbol(projectId: string): Promise<SymbolModel> {
  const response = await fetch(`/api/projects/${projectId}/symbol`);
  return handle<SymbolModel>(response);
}

export async function updateSymbol(projectId: string, symbol: SymbolModel, relayout = true): Promise<SymbolModel> {
  const response = await fetch(`/api/projects/${projectId}/symbol`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ symbol, relayout }),
  });
  return handle<SymbolModel>(response);
}

export async function exportSymbol(projectId: string): Promise<ExportResponse> {
  const response = await fetch(`/api/projects/${projectId}/export`, { method: "POST" });
  return handle<ExportResponse>(response);
}

export function downloadUrl(projectId: string): string {
  return `/api/projects/${projectId}/export/download`;
}

export async function listProviders(): Promise<ProviderStatus[]> {
  const response = await fetch("/api/providers");
  return handle<ProviderStatus[]>(response);
}
