import type { Pool } from "pg";

import type { Database } from "@/lib/db/types";
import { mergeLesson, sanitizeLesson } from "@/lib/progress";

/** Exercises marked passed in one lesson_progress row's JSON. */
const PASSED_EXERCISES = `(select count(*) from jsonb_each(coalesce(lp.data->'exercises', '{}'::jsonb)) x
  where (x.value->>'passed')::boolean)`;

/** Queries for Postgres (tables: db/schema.sql). Keep in step with mysql.ts. */
export function postgresDatabase(pool: Pool): Database {
  return {
    async getProgress(userId) {
      const { rows } = await pool.query<{ key: string; data: unknown }>(
        "select lesson_key as key, data from lesson_progress where user_id = $1",
        [userId],
      );
      return rows;
    },

    async mergeProgress(userId, incoming) {
      const keys = Object.keys(incoming);
      const client = await pool.connect();
      try {
        await client.query("begin");
        // One save at a time per learner: "for update" can't lock lessons that have no row yet, so without this two
        // first saves of the same lesson could overwrite each other.
        await client.query(`select id from "user" where id = $1 for update`, [userId]);
        const { rows } = await client.query<{ lesson_key: string; data: unknown }>(
          "select lesson_key, data from lesson_progress where user_id = $1 and lesson_key = any($2) for update",
          [userId, keys],
        );
        const existing = new Map(rows.map((r) => [r.lesson_key, sanitizeLesson(r.data) ?? undefined]));
        for (const key of keys) {
          const merged = mergeLesson(existing.get(key), incoming[key]);
          await client.query(
            `insert into lesson_progress (user_id, lesson_key, data, updated_at)
             values ($1, $2, $3, now())
             on conflict (user_id, lesson_key) do update set data = excluded.data, updated_at = now()`,
            [userId, key, JSON.stringify(merged)],
          );
        }
        await client.query("commit");
      } catch (error) {
        await client.query("rollback");
        throw error;
      } finally {
        client.release();
      }
    },

    async deleteProgress(userId) {
      await pool.query("delete from lesson_progress where user_id = $1", [userId]);
    },

    async getElectives(userId) {
      const { rows } = await pool.query<{ elective_slug: string }>(
        "select elective_slug from elective_enrollment where user_id = $1",
        [userId],
      );
      return rows.map((r) => r.elective_slug);
    },

    async isEnrolled(userId, elective) {
      const { rowCount } = await pool.query(
        "select 1 from elective_enrollment where user_id = $1 and elective_slug = $2",
        [userId, elective],
      );
      return Boolean(rowCount);
    },

    async enrol(userId, elective) {
      await pool.query(
        "insert into elective_enrollment (user_id, elective_slug) values ($1, $2) on conflict do nothing",
        [userId, elective],
      );
    },

    async unenrol(userId, elective) {
      await pool.query("delete from elective_enrollment where user_id = $1 and elective_slug = $2", [userId, elective]);
    },

    async userExists(id) {
      const { rowCount } = await pool.query(`select 1 from "user" where id = $1`, [id]);
      return Boolean(rowCount);
    },

    async deleteUser(id) {
      const { rowCount } = await pool.query(`delete from "user" where id = $1`, [id]);
      return Boolean(rowCount);
    },

    async getOverview() {
      const [users, activity, weeks, enrolments] = await Promise.all([
        pool.query<{ users: string; new7: string; new30: string }>(
          `select count(*) users,
                  count(*) filter (where "createdAt" > now() - interval '7 days') new7,
                  count(*) filter (where "createdAt" > now() - interval '30 days') new30
           from "user"`,
        ),
        pool.query<{ active7: string; active30: string; completed: string; exercises: string }>(
          `select count(distinct user_id) filter (where updated_at > now() - interval '7 days') active7,
                  count(distinct user_id) filter (where updated_at > now() - interval '30 days') active30,
                  count(*) filter (where (data->>'completed')::boolean) completed,
                  coalesce(sum(${PASSED_EXERCISES}), 0) exercises
           from lesson_progress lp`,
        ),
        pool.query<{ week: Date; count: string }>(
          `select date_trunc('week', "createdAt") week, count(*) count
           from "user" where "createdAt" > now() - interval '12 weeks'
           group by 1 order by 1`,
        ),
        pool.query<{ elective_slug: string; count: string }>(
          "select elective_slug, count(*) count from elective_enrollment group by 1",
        ),
      ]);
      const u = users.rows[0];
      const a = activity.rows[0];
      return {
        users: Number(u.users),
        newLast7: Number(u.new7),
        newLast30: Number(u.new30),
        activeLast7: Number(a.active7),
        activeLast30: Number(a.active30),
        lessonsCompleted: Number(a.completed),
        exercisesPassed: Number(a.exercises),
        signupsByWeek: weeks.rows.map((r) => ({ week: r.week.toISOString().slice(0, 10), count: Number(r.count) })),
        enrolments: Object.fromEntries(enrolments.rows.map((r) => [r.elective_slug, Number(r.count)])),
      };
    },

    async getLessonActivity() {
      const { rows } = await pool.query<{ lesson_key: string; started: string; completed: string }>(
        `select lesson_key, count(*) started, count(*) filter (where (data->>'completed')::boolean) completed
         from lesson_progress group by lesson_key`,
      );
      return new Map(rows.map((r) => [r.lesson_key, { started: Number(r.started), completed: Number(r.completed) }]));
    },

    async getSectionLearners() {
      const { rows } = await pool.query<{ section: string; learners: string }>(
        `select split_part(lesson_key, '/', 1) section, count(distinct user_id) learners
         from lesson_progress group by 1`,
      );
      return new Map(rows.map((r) => [r.section, Number(r.learners)]));
    },

    async listUsers(pattern, limit, offset) {
      const where = pattern ? `where u.email ilike $1 or u.name ilike $1` : "";
      const params = pattern ? [pattern] : [];
      const [rows, total] = await Promise.all([
        pool.query<{
          id: string;
          name: string;
          email: string;
          created_at: Date;
          last_active: Date | null;
          completed: string | null;
          exercises: string | null;
          electives: string[] | null;
        }>(
          `select u.id, u.name, u.email, u."createdAt" created_at, p.last_active, p.completed, p.exercises, e.electives
           from "user" u
           left join lateral (
             select max(lp.updated_at) last_active,
                    count(*) filter (where (lp.data->>'completed')::boolean) completed,
                    sum(${PASSED_EXERCISES}) exercises
             from lesson_progress lp where lp.user_id = u.id
           ) p on true
           left join lateral (
             select array_agg(elective_slug order by elective_slug) electives
             from elective_enrollment ee where ee.user_id = u.id
           ) e on true
           ${where}
           order by u."createdAt" desc
           limit ${Number(limit)} offset ${Number(offset)}`,
          params,
        ),
        pool.query<{ count: string }>(`select count(*) count from "user" u ${where}`, params),
      ]);
      const users = rows.rows.map((r) => ({
        id: r.id,
        name: r.name,
        email: r.email,
        createdAt: r.created_at,
        lastActive: r.last_active,
        lessonsCompleted: Number(r.completed ?? 0),
        exercisesPassed: Number(r.exercises ?? 0),
        electives: r.electives ?? [],
      }));
      return { users, total: Number(total.rows[0].count) };
    },

    async getUser(id) {
      const user = await pool.query<{ id: string; name: string; email: string; emailVerified: boolean; createdAt: Date }>(
        `select id, name, email, "emailVerified", "createdAt" from "user" where id = $1`,
        [id],
      );
      if (!user.rows[0]) return null;
      const [accounts, sessions, electives, lessons] = await Promise.all([
        pool.query<{ providerId: string }>(`select distinct "providerId" from account where "userId" = $1`, [id]),
        pool.query<{ last: Date | null }>(`select max("updatedAt") last from session where "userId" = $1`, [id]),
        pool.query<{ elective_slug: string; enrolled_at: Date }>(
          "select elective_slug, enrolled_at from elective_enrollment where user_id = $1 order by enrolled_at",
          [id],
        ),
        pool.query<{ lesson_key: string; completed: boolean | null; exercises: string; updated_at: Date }>(
          `select lp.lesson_key, (lp.data->>'completed')::boolean completed, ${PASSED_EXERCISES} exercises, lp.updated_at
           from lesson_progress lp where lp.user_id = $1 order by lp.updated_at desc`,
          [id],
        ),
      ]);
      return {
        ...user.rows[0],
        providers: accounts.rows.map((r) => r.providerId),
        lastSession: sessions.rows[0]?.last ?? null,
        electives: electives.rows.map((r) => ({ slug: r.elective_slug, enrolledAt: r.enrolled_at })),
        lessons: lessons.rows.map((r) => ({
          key: r.lesson_key,
          completed: Boolean(r.completed),
          exercisesPassed: Number(r.exercises),
          updatedAt: r.updated_at,
        })),
      };
    },
  };
}
