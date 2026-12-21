-- The same tables as schema.sql, for MySQL and MariaDB.
-- scripts/migrate.mjs runs this after creating Better Auth's tables. Text columns use the database's
-- default character set and collation, as Better Auth's do: foreign keys need both sides to match.

-- Course progress, one row per learner per lesson.
create table if not exists lesson_progress (
  user_id    varchar(36)  not null,
  lesson_key varchar(161) not null,
  data       json         not null,
  updated_at timestamp(3) not null default current_timestamp(3),
  primary key (user_id, lesson_key),
  foreign key (user_id) references `user` (id) on delete cascade
);

-- Electives a learner has chosen to take (optional mini-courses, see content/curriculum.ts).
create table if not exists elective_enrollment (
  user_id       varchar(36)  not null,
  elective_slug varchar(80)  not null,
  enrolled_at   timestamp(3) not null default current_timestamp(3),
  primary key (user_id, elective_slug),
  foreign key (user_id) references `user` (id) on delete cascade
);
