import type { Pool, ResultSetHeader, RowDataPacket } from "mysql2/promise";

import type { Database } from "@/lib/db/types";
import { mergeLesson, sanitizeLesson } from "@/lib/progress";

/** Whether one lesson_progress row's JSON is marked completed. */
const COMPLETED = "json_contains(lp.data, 'true', '$.completed')";

/** Exercises marked passed in one lesson_progress row's JSON. */
const PASSED_EXERCISES = `(select count(*)
  from json_table(lp.data, '$.exercises.*' columns (passed int path '$.passed')) x where x.passed)`;

/** Queries for MariaDB and MySQL (tables: db/schema.mysql.sql). Keep in step with postgres.ts. */
export function mysqlDatabase(pool: Pool): Database {
  async function select<T>(sql: string, params: unknown[] = []): Promise<T[]> {
    const [rows] = await pool.query<RowDataPacket[]>(sql, params);
    return rows as T[];
  }

  return {
    async getProgress(userId) {
      const rows = await select<{ lesson_key: string; data: string }>(
        "select lesson_key, data from lesson_progress where user_id = ?",
        [userId],
      );
      return rows.map((r) => ({ key: r.lesson_key, data: JSON.parse(r.data) }));
    },

    async mergeProgress(userId, incoming) {
      const keys = Object.keys(incoming);
      const connection = await pool.getConnection();
      try {
        await connection.beginTransaction();
        // One save at a time per learner: "for update" can't lock lessons that have no row yet, so without this two
        // first saves of the same lesson could overwrite each other.
        await connection.query("select id from `user` where id = ? for update", [userId]);
        const [rows] = await connection.query<RowDataPacket[]>(
          "select lesson_key, data from lesson_progress where user_id = ? and lesson_key in (?) for update",
          [userId, keys],
        );
        const existing = new Map(rows.map((r) => [r.lesson_key, sanitizeLesson(JSON.parse(r.data)) ?? undefined]));
        for (const key of keys) {
          const merged = mergeLesson(existing.get(key), incoming[key]);
          await connection.query(
            `insert into lesson_progress (user_id, lesson_key, data, updated_at)
             values (?, ?, ?, now(3))
             on duplicate key update data = values(data), updated_at = now(3)`,
            [userId, key, JSON.stringify(merged)],
          );
        }
        await connection.commit();
      } catch (error) {
        // If even the rollback fails, drop the connection (which rolls back too) and report the original error.
        await connection.rollback().catch(() => connection.destroy());
        throw error;
      } finally {
        connection.release();
      }
    },

    async deleteProgress(userId) {
      await pool.query("delete from lesson_progress where user_id = ?", [userId]);
    },

    async getElectives(userId) {
      const rows = await select<{ elective_slug: string }>(
        "select elective_slug from elective_enrollment where user_id = ?",
        [userId],
      );
      return rows.map((r) => r.elective_slug);
    },

    async isEnrolled(userId, elective) {
      const rows = await select("select 1 from elective_enrollment where user_id = ? and elective_slug = ?", [
        userId,
        elective,
      ]);
      return rows.length > 0;
    },

    async enrol(userId, elective) {
      // The update changes nothing. ("insert ignore" would also hide real errors, such as an unknown user.)
      await pool.query(
        `insert into elective_enrollment (user_id, elective_slug) values (?, ?)
         on duplicate key update elective_slug = values(elective_slug)`,
        [userId, elective],
      );
    },

    async unenrol(userId, elective) {
      await pool.query("delete from elective_enrollment where user_id = ? and elective_slug = ?", [userId, elective]);
    },

    async userExists(id) {
      return (await select("select 1 from `user` where id = ?", [id])).length > 0;
    },

    async deleteUser(id) {
      const [result] = await pool.query<ResultSetHeader>("delete from `user` where id = ?", [id]);
      return result.affectedRows > 0;
    },

    async getOverview() {
      const [[u], [a], weeks, enrolments] = await Promise.all([
        select<{ users: number; new7: number; new30: number }>(
          `select count(*) users,
                  count(if(createdAt > now(3) - interval 7 day, 1, null)) new7,
                  count(if(createdAt > now(3) - interval 30 day, 1, null)) new30
           from \`user\``,
        ),
        select<{ active7: number; active30: number; completed: number; exercises: string }>(
          `select count(distinct if(updated_at > now(3) - interval 7 day, user_id, null)) active7,
                  count(distinct if(updated_at > now(3) - interval 30 day, user_id, null)) active30,
                  count(if(${COMPLETED}, 1, null)) completed,
                  coalesce(sum(${PASSED_EXERCISES}), 0) exercises
           from lesson_progress lp`,
        ),
        // Weeks start on Monday (weekday() is 0 on Mondays), in UTC like the connection.
        select<{ week: string; count: number }>(
          `select date_format(createdAt - interval weekday(createdAt) day, '%Y-%m-%d') week, count(*) count
           from \`user\` where createdAt > now(3) - interval 12 week
           group by 1 order by 1`,
        ),
        select<{ elective_slug: string; count: number }>(
          "select elective_slug, count(*) count from elective_enrollment group by 1",
        ),
      ]);
      return {
        users: Number(u.users),
        newLast7: Number(u.new7),
        newLast30: Number(u.new30),
        activeLast7: Number(a.active7),
        activeLast30: Number(a.active30),
        lessonsCompleted: Number(a.completed),
        exercisesPassed: Number(a.exercises),
        signupsByWeek: weeks.map((r) => ({ week: r.week, count: Number(r.count) })),
        enrolments: Object.fromEntries(enrolments.map((r) => [r.elective_slug, Number(r.count)])),
      };
    },

    async getLessonActivity() {
      const rows = await select<{ lesson_key: string; started: number; completed: number }>(
        `select lesson_key, count(*) started, count(if(${COMPLETED}, 1, null)) completed
         from lesson_progress lp group by lesson_key`,
      );
      return new Map(rows.map((r) => [r.lesson_key, { started: Number(r.started), completed: Number(r.completed) }]));
    },

    async getSectionLearners() {
      const rows = await select<{ section: string; learners: number }>(
        `select substring_index(lesson_key, '/', 1) section, count(distinct user_id) learners
         from lesson_progress group by 1`,
      );
      return new Map(rows.map((r) => [r.section, Number(r.learners)]));
    },

    async listUsers(pattern, limit, offset) {
      const where = pattern ? "where lower(u.email) like lower(?) or lower(u.name) like lower(?)" : "";
      const params = pattern ? [pattern, pattern] : [];
      const [rows, [total]] = await Promise.all([
        // Pick the page of users first, so the totals are only worked out for the people on it.
        select<{
          id: string;
          name: string;
          email: string;
          created_at: Date;
          last_active: Date | null;
          completed: number;
          exercises: string | null;
          electives: string | null;
        }>(
          `select u.id, u.name, u.email, u.createdAt created_at,
                  (select max(lp.updated_at) from lesson_progress lp where lp.user_id = u.id) last_active,
                  (select count(*) from lesson_progress lp where lp.user_id = u.id and ${COMPLETED}) completed,
                  (select sum(${PASSED_EXERCISES}) from lesson_progress lp where lp.user_id = u.id) exercises,
                  (select group_concat(ee.elective_slug order by ee.elective_slug)
                   from elective_enrollment ee where ee.user_id = u.id) electives
           from (
             select u.id, u.name, u.email, u.createdAt from \`user\` u ${where}
             order by u.createdAt desc, u.id limit ${Math.round(limit)} offset ${Math.round(offset)}
           ) u
           order by u.createdAt desc, u.id`,
          params,
        ),
        select<{ count: number }>(`select count(*) count from \`user\` u ${where}`, params),
      ]);
      const users = rows.map((r) => ({
        id: r.id,
        name: r.name,
        email: r.email,
        createdAt: r.created_at,
        lastActive: r.last_active,
        lessonsCompleted: Number(r.completed),
        exercisesPassed: Number(r.exercises ?? 0),
        electives: r.electives?.split(",") ?? [],
      }));
      return { users, total: Number(total.count) };
    },

    async getUser(id) {
      const [user] = await select<{ id: string; name: string; email: string; emailVerified: number; createdAt: Date }>(
        "select id, name, email, emailVerified, createdAt from `user` where id = ?",
        [id],
      );
      if (!user) return null;
      const [accounts, sessions, electives, lessons] = await Promise.all([
        select<{ providerId: string }>("select distinct providerId from account where userId = ?", [id]),
        select<{ last: Date | null }>("select max(updatedAt) last from session where userId = ?", [id]),
        select<{ elective_slug: string; enrolled_at: Date }>(
          "select elective_slug, enrolled_at from elective_enrollment where user_id = ? order by enrolled_at",
          [id],
        ),
        select<{ lesson_key: string; completed: number | null; exercises: number; updated_at: Date }>(
          `select lp.lesson_key, ${COMPLETED} completed, ${PASSED_EXERCISES} exercises, lp.updated_at
           from lesson_progress lp where lp.user_id = ? order by lp.updated_at desc`,
          [id],
        ),
      ]);
      return {
        ...user,
        emailVerified: Boolean(user.emailVerified),
        providers: accounts.map((r) => r.providerId),
        lastSession: sessions[0]?.last ?? null,
        electives: electives.map((r) => ({ slug: r.elective_slug, enrolledAt: r.enrolled_at })),
        lessons: lessons.map((r) => ({
          key: r.lesson_key,
          completed: Boolean(r.completed),
          exercisesPassed: Number(r.exercises),
          updatedAt: r.updated_at,
        })),
      };
    },
  };
}
