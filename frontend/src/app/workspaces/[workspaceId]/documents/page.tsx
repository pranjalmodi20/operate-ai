import { DocumentLibrary } from "@/components/documents/document-library";

export default async function DocumentsPage({
  searchParams,
}: {
  searchParams: Promise<{ project?: string }>;
}) {
  const { project } = await searchParams;
  const collection = typeof project === "string" && /^[0-9a-f-]{36}$/i.test(project) ? project : "";
  return <DocumentLibrary key={collection} initialCollection={collection} />;
}
