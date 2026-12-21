import "server-only";

import { db } from "@/lib/db";

export type { Overview, UserDetail, UserRow } from "@/lib/db/types";

export const getOverview = () => db!.getOverview();

/** Learners who started (have any progress in) and completed each lesson, keyed by lesson key. */
export const getLessonActivity = () => db!.getLessonActivity();

const PAGE_SIZE = 50;

/** Users, newest first, optionally filtered by a search on name or email. */
export async function listUsers(search: string, page: number, limit = PAGE_SIZE) {
  const pattern = search ? `%${search.replace(/[\\%_]/g, (c) => `\\${c}`)}%` : null;
  const { users, total } = await db!.listUsers(pattern, limit, Math.max(0, page - 1) * limit);
  return { users, total, pageSize: limit };
}

export const getUser = (id: string) => db!.getUser(id);

/** Distinct learners with any progress in each phase or elective, keyed by its slug. */
export const getSectionLearners = () => db!.getSectionLearners();
