import { redirect } from "next/navigation";

export default async function LegacyCaptures({ searchParams }: { searchParams: Promise<{ id?: string }> }) {
  const { id } = await searchParams;
  redirect(id ? `/aliexpress?capture_id=${encodeURIComponent(id)}` : "/aliexpress");
}
