import type { ProgressData } from "@/lib/progress";

/**
 * Everything the site asks of its database (Better Auth's own queries aside).
 * postgres.ts and mysql.ts both implement it, so a query added to one must be added to the other.
 */
export interface Database {
  /** All of a learner's saved lessons, straight from the database (sanitize before use). */
  getProgress(userId: string): Promise<{ key: string; data: unknown }[]>;
  /** Merge lessons into what's stored, all or nothing, without losing a save made at the same moment. */
  mergeProgress(userId: string, incoming: ProgressData): Promise<void>;
  deleteProgress(userId: string): Promise<void>;

  getElectives(userId: string): Promise<string[]>;
  isEnrolled(userId: string, elective: string): Promise<boolean>;
  /** Does nothing if the learner is already enrolled. */
  enrol(userId: string, elective: string): Promise<void>;
  unenrol(userId: string, elective: string): Promise<void>;

  userExists(id: string): Promise<boolean>;
  /** Delete an account and everything belonging to it. False if there's no such user. */
  deleteUser(id: string): Promise<boolean>;

  getOverview(): Promise<Overview>;
  getLessonActivity(): Promise<Map<string, { started: number; completed: number }>>;
  getSectionLearners(): Promise<Map<string, number>>;
  /** Users, newest first. `pattern` is a LIKE pattern for the name or email (case-insensitive), or null for everyone. */
  listUsers(pattern: string | null, limit: number, offset: number): Promise<{ users: UserRow[]; total: number }>;
  getUser(id: string): Promise<UserDetail | null>;
}

export interface Overview {
  users: number;
  newLast7: number;
  newLast30: number;
  activeLast7: number;
  activeLast30: number;
  lessonsCompleted: number;
  exercisesPassed: number;
  signupsByWeek: { week: string; count: number }[];
  enrolments: Record<string, number>;
}

export interface UserRow {
  id: string;
  name: string;
  email: string;
  createdAt: Date;
  lastActive: Date | null;
  lessonsCompleted: number;
  exercisesPassed: number;
  electives: string[];
}

export interface UserDetail {
  id: string;
  name: string;
  email: string;
  emailVerified: boolean;
  createdAt: Date;
  providers: string[];
  lastSession: Date | null;
  electives: { slug: string; enrolledAt: Date }[];
  lessons: { key: string; completed: boolean; exercisesPassed: number; updatedAt: Date }[];
}
