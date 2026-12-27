import { DocumentLibrary } from "@/components/documents/document-library";

export default async function DocumentsPage({
  searchParams,
}: {
  searchParams: Promise<{ project?: string; document?: string }>;
}) {
  const { project, document } = await searchParams;
  const collection = typeof project === "string" && /^[0-9a-f-]{36}$/i.test(project) ? project : "";
  const selected =
    typeof document === "string" && /^[0-9a-f-]{36}$/i.test(document) ? document : undefined;
  return (
    <DocumentLibrary
      key={`${collection}:${selected ?? ""}`}
      initialCollection={collection}
      initialDocument={selected}
    />
  );
}
