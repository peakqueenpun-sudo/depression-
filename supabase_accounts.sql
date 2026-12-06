-- ใจดี v63-v66: เก็บบัญชีและข้อมูลผู้ใช้ถาวรบน Supabase (บัญชีไม่หายตอน Render deploy / หลับแล้วตื่น)
-- วิธีใช้: Supabase -> SQL Editor -> New query -> วางทั้งไฟล์นี้ -> Run (ทำครั้งเดียว รันซ้ำได้ไม่พัง)
-- ชื่อคอลัมน์ต้องตรงกับ backend/account_store.py (USER_COLS) ถ้าแก้ฝั่งใดฝั่งหนึ่ง ต้องแก้อีกฝั่งด้วย
-- เวลาเก็บเป็นข้อความรูปแบบ ISO เหมือนในไฟล์ .db ของแอป

create table if not exists app_users (
  user_id text primary key,
  display_name text not null,
  email text not null,
  password_hash text not null,          -- PBKDF2 (salt$hash) ไม่ใช่รหัสผ่านจริง
  birth_date text,
  gender text not null default 'prefer_not_to_say',
  emergency_contact_name text,
  emergency_contact_phone text,
  is_active int not null default 1,
  is_anonymous int not null default 0,
  created_at text not null,
  updated_at text not null,
  deleted_at text,
  research_consent int not null default 0,
  age_band text,
  guardian_ack int not null default 0,
  must_change_password int not null default 0,
  recovery_hash text                    -- v64 รหัสกู้คืน (PBKDF2 ไม่ใช่รหัสจริง)
);

-- v64 ถ้าเคยรันไฟล์นี้ตอน v63 แล้ว บรรทัดนี้เพิ่มคอลัมน์ใหม่ให้ (รันซ้ำได้)
alter table app_users add column if not exists recovery_hash text;

-- 1 อีเมล = 1 บัญชี (ไม่สนตัวพิมพ์เล็กใหญ่)
create unique index if not exists app_users_email_unique on app_users (lower(email));

-- การล็อกอินที่ยังค้างอยู่ (เก็บแค่ hash ของ token)
create table if not exists app_sessions (
  token_hash text primary key,
  user_id text not null references app_users(user_id) on delete cascade,
  created_at text not null,
  expires_at text not null
);
create index if not exists app_sessions_user on app_sessions (user_id);

-- ลิงก์ตั้งรหัสผ่านใหม่ (เก็บแค่ hash ของ token ใช้ได้ครั้งเดียว 30 นาที)
create table if not exists app_password_resets (
  token_hash text primary key,
  user_id text not null references app_users(user_id) on delete cascade,
  created_at text not null,
  expires_at text not null,
  used_at text
);
create index if not exists app_password_resets_user on app_password_resets (user_id);

-- เปิด Row Level Security และไม่สร้าง policy = คนทั่วไปอ่าน/เขียนไม่ได้เลย
-- เข้าถึงได้เฉพาะเซิร์ฟเวอร์ (service_role key) กับเจ้าของบัญชี Supabase
alter table app_users enable row level security;
alter table app_sessions enable row level security;
alter table app_password_resets enable row level security;

-- v66 ข้อมูลผู้ใช้อื่นๆ (ประวัติแชต ผลแบบประเมิน บันทึกความรู้สึก ปฏิทิน ฯลฯ) 1 แถวในแอป = 1 แถวที่นี่ เก็บเป็น JSON
-- ดู backend/data_store.py
create table if not exists app_rows (
  table_name text not null,
  row_key text not null,                -- ค่า primary key ของแถวในแอป เช่น ["abc123"]
  user_id text,                         -- เจ้าของข้อมูล (ไว้ค้น/ลบตามผู้ใช้)
  data jsonb not null,
  updated_at text not null,
  primary key (table_name, row_key)
);
create index if not exists app_rows_user on app_rows (user_id);
alter table app_rows enable row level security;

-- v65 ให้สิทธิ์เฉพาะเซิร์ฟเวอร์ (service_role) ใช้ตารางผ่าน API
-- (Supabase รุ่นใหม่ไม่เปิดตารางที่สร้างใหม่ให้ API อัตโนมัติ ไม่มีบรรทัดนี้ /api/health จะขึ้น supabase-no-tables)
-- ไม่ให้สิทธิ์ anon/authenticated = คนทั่วไปยังเข้าไม่ได้
grant select, insert, update, delete on app_users, app_sessions, app_password_resets, app_rows to service_role;

-- ให้ API โหลดรายชื่อตารางใหม่ทันที
notify pgrst, 'reload schema';
