import { requireAdminApi } from "@/lib/admin";
import { getElective } from "@/lib/content";
import { db } from "@/lib/db";

export const dynamic = "force-dynamic";

async function target(request: Request, ctx: RouteContext<"/api/admin/users/[id]/electives">) {
  const session = await requireAdminApi();
  if (session instanceof Response) return session;
  const { id } = await ctx.params;
  let slug: unknown;
  try {
    slug = (await request.json())?.slug;
  } catch {
    return Response.json({ error: "Invalid JSON" }, { status: 400 });
  }
  if (typeof slug !== "string" || !getElective(slug)) return Response.json({ error: "Unknown elective" }, { status: 404 });
  if (!(await db!.userExists(id))) return Response.json({ error: "No such user" }, { status: 404 });
  return { id, slug };
}

/** Enrol a learner in an elective. */
export async function POST(request: Request, ctx: RouteContext<"/api/admin/users/[id]/electives">) {
  const t = await target(request, ctx);
  if (t instanceof Response) return t;
  await db!.enrol(t.id, t.slug);
  return Response.json({ enrolled: true });
}

/** Remove a learner from an elective (their lesson progress is kept). */
export async function DELETE(request: Request, ctx: RouteContext<"/api/admin/users/[id]/electives">) {
  const t = await target(request, ctx);
  if (t instanceof Response) return t;
  await db!.unenrol(t.id, t.slug);
  return Response.json({ enrolled: false });
}
