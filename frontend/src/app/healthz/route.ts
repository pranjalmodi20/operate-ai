export function GET() {
  return Response.json(
    { service: "frontend", status: "ok" },
    {
      headers: { "Cache-Control": "no-store" },
    },
  );
}
