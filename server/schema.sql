-- schema.sql — Create all tables for satsang_portal

-- Users (auth)
CREATE TABLE IF NOT EXISTS users (
    id          SERIAL PRIMARY KEY,
    username    VARCHAR(100) UNIQUE NOT NULL,
    password    VARCHAR(255) NOT NULL,
    role        VARCHAR(20) NOT NULL DEFAULT 'member',
    name        VARCHAR(200) NOT NULL,
    email       VARCHAR(200) UNIQUE NOT NULL,
    member_id   VARCHAR(50),
    created_at  TIMESTAMP DEFAULT NOW()
);

-- Zones
CREATE TABLE IF NOT EXISTS zones (
    id           SERIAL PRIMARY KEY,
    name         VARCHAR(200) NOT NULL,
    code         VARCHAR(20) NOT NULL,
    active       BOOLEAN DEFAULT TRUE,
    member_count INTEGER DEFAULT 0,
    incharge     VARCHAR(200),
    phone        VARCHAR(20)
);

-- Branches
CREATE TABLE IF NOT EXISTS branches (
    id           SERIAL PRIMARY KEY,
    code         VARCHAR(50) NOT NULL,
    name         VARCHAR(200) NOT NULL,
    zone         VARCHAR(200),
    active       BOOLEAN DEFAULT TRUE,
    member_count INTEGER DEFAULT 0
);

-- Member Types (lookup)
CREATE TABLE IF NOT EXISTS member_types (
    id   SERIAL PRIMARY KEY,
    name VARCHAR(100) UNIQUE NOT NULL
);

-- Members
CREATE TABLE IF NOT EXISTS members (
    uid             VARCHAR(50) PRIMARY KEY,
    bslno           VARCHAR(50),
    name            VARCHAR(200) NOT NULL,
    email           VARCHAR(200),
    mobile          VARCHAR(20),
    zone            VARCHAR(200),
    type            VARCHAR(100),
    status          VARCHAR(50) DEFAULT 'Active',
    approval_status VARCHAR(50) DEFAULT 'Pending',
    join_date       DATE
);

-- Registration Links
CREATE TABLE IF NOT EXISTS reg_links (
    id          SERIAL PRIMARY KEY,
    title       VARCHAR(300) NOT NULL,
    code        VARCHAR(50) NOT NULL,
    url         VARCHAR(500),
    active      BOOLEAN DEFAULT TRUE,
    max_uses    INTEGER DEFAULT 0,
    used_count  INTEGER DEFAULT 0,
    expiry      DATE,
    created_on  DATE DEFAULT CURRENT_DATE
);

-- Pending Member Registrations (submitted via reg link, awaiting admin approval)
-- Mirrors all user-fillable fields from member_details
CREATE TABLE IF NOT EXISTS pending_members (
    id                          SERIAL PRIMARY KEY,
    reg_link_code               VARCHAR(50),
    submitted_at                TIMESTAMP DEFAULT NOW(),
    status                      VARCHAR(20) DEFAULT 'pending',  -- pending | approved | rejected
    reviewed_at                 TIMESTAMP,
    reviewed_by                 VARCHAR(100),
    -- Personal
    name                        VARCHAR(200),
    uid                         VARCHAR(50),
    date_of_initiation          DATE,
    date_of_registration_jigyasu DATE,
    date_of_first_initiation    DATE,
    date_of_second_initiation   DATE,
    date_of_birth               DATE,
    blood_group                 VARCHAR(10),
    caste                       VARCHAR(100),
    nationality                 VARCHAR(100),
    profession                  VARCHAR(200),
    ashram                      VARCHAR(100),
    -- Contact
    mobile1                     VARCHAR(30),
    mobile2                     VARCHAR(30),
    landline                    VARCHAR(30),
    office_phone                VARCHAR(30),
    email1                      VARCHAR(200),
    email2                      VARCHAR(200),
    -- Address
    address_line1               VARCHAR(300),
    address_line2               VARCHAR(300),
    address_line3               VARCHAR(300),
    city                        VARCHAR(100),
    pincode                     VARCHAR(20),
    state                       VARCHAR(100),
    country                     VARCHAR(100),
    -- Professional
    qualification               VARCHAR(200),
    occupation                  VARCHAR(200),
    designation                 VARCHAR(200),
    organization                VARCHAR(200),
    profession_code             VARCHAR(50),
    -- Father
    father_title                VARCHAR(20),
    father_first_name           VARCHAR(100),
    father_middle_name          VARCHAR(100),
    father_last_name            VARCHAR(100),
    father_branch               VARCHAR(200),
    father_bslno                VARCHAR(50),
    father_uid                  VARCHAR(50),
    father_doi                  DATE,
    father_phone                VARCHAR(30),
    father_city                 VARCHAR(100),
    father_state                VARCHAR(100),
    -- Mother
    mother_title                VARCHAR(20),
    mother_first_name           VARCHAR(100),
    mother_middle_name          VARCHAR(100),
    mother_last_name            VARCHAR(100),
    mother_branch               VARCHAR(200),
    mother_bslno                VARCHAR(50),
    mother_uid                  VARCHAR(50),
    mother_doi                  DATE,
    mother_phone                VARCHAR(30),
    mother_city                 VARCHAR(100),
    mother_state                VARCHAR(100),
    -- Spouse
    spouse_title                VARCHAR(20),
    spouse_first_name           VARCHAR(100),
    spouse_middle_name          VARCHAR(100),
    spouse_last_name            VARCHAR(100),
    spouse_branch               VARCHAR(200),
    spouse_bslno                VARCHAR(50),
    spouse_uid                  VARCHAR(50),
    spouse_doi                  DATE,
    spouse_phone                VARCHAR(30),
    spouse_city                 VARCHAR(100),
    spouse_state                VARCHAR(100),
    -- Nee (maiden name)
    nee_first_name              VARCHAR(100),
    nee_middle_name             VARCHAR(100),
    nee_last_name               VARCHAR(100),
    -- Group memberships
    mahila_association_member   VARCHAR(10),
    youth_member                VARCHAR(10),
    associate_youth_member      VARCHAR(10),
    junior_pre_initiate_member  VARCHAR(10),
    senior_pre_initiate_member  VARCHAR(10),
    crc_member                  VARCHAR(10),
    cca_member                  VARCHAR(10),
    sant_su_member              VARCHAR(10),
    -- Reference 1
    ref1_name                   VARCHAR(200),
    ref1_address                VARCHAR(300),
    ref1_email                  VARCHAR(200),
    ref1_phone                  VARCHAR(30),
    ref1_branch                 VARCHAR(200),
    ref1_relation               VARCHAR(100),
    -- Reference 2
    ref2_name                   VARCHAR(200),
    ref2_address                VARCHAR(300),
    ref2_email                  VARCHAR(200),
    ref2_phone                  VARCHAR(30),
    ref2_branch                 VARCHAR(200),
    ref2_relation               VARCHAR(100),
    notes                       TEXT,
    seva_interests              TEXT
);

-- Migrate: add new columns to pending_members if upgrading from an older schema
ALTER TABLE pending_members ADD COLUMN IF NOT EXISTS uid                          VARCHAR(50);
ALTER TABLE pending_members ADD COLUMN IF NOT EXISTS sn_ext                       VARCHAR(50);
ALTER TABLE pending_members ADD COLUMN IF NOT EXISTS date_of_initiation          DATE;
ALTER TABLE pending_members ADD COLUMN IF NOT EXISTS date_of_registration_jigyasu DATE;
ALTER TABLE pending_members ADD COLUMN IF NOT EXISTS date_of_first_initiation    DATE;
ALTER TABLE pending_members ADD COLUMN IF NOT EXISTS date_of_second_initiation   DATE;
ALTER TABLE pending_members ADD COLUMN IF NOT EXISTS member_type                  VARCHAR(50);
ALTER TABLE pending_members ADD COLUMN IF NOT EXISTS profession_code              VARCHAR(50);
ALTER TABLE pending_members ADD COLUMN IF NOT EXISTS gender                       VARCHAR(20);
ALTER TABLE pending_members ADD COLUMN IF NOT EXISTS marital_status               VARCHAR(50);
ALTER TABLE pending_members ADD COLUMN IF NOT EXISTS previous_branch              VARCHAR(200);
ALTER TABLE pending_members ADD COLUMN IF NOT EXISTS father_country               VARCHAR(100);
ALTER TABLE pending_members ADD COLUMN IF NOT EXISTS mother_country               VARCHAR(100);
ALTER TABLE pending_members ADD COLUMN IF NOT EXISTS spouse_country               VARCHAR(100);

-- Contributions
CREATE TABLE IF NOT EXISTS contributions (
    id          SERIAL PRIMARY KEY,
    member_name VARCHAR(200),
    member_id   VARCHAR(50),
    amount      NUMERIC(12,2) NOT NULL,
    category    VARCHAR(100),
    date        DATE,
    status      VARCHAR(50) DEFAULT 'Pending',
    mode        VARCHAR(50)
);

-- Events
CREATE TABLE IF NOT EXISTS events (
    id            SERIAL PRIMARY KEY,
    title         VARCHAR(300) NOT NULL,
    date          DATE,
    time          VARCHAR(20),
    venue         VARCHAR(300),
    type          VARCHAR(50),
    status        VARCHAR(50) DEFAULT 'Upcoming',
    attendees     INTEGER DEFAULT 0,
    max_attendees INTEGER DEFAULT 0
);

-- Announcements
CREATE TABLE IF NOT EXISTS announcements (
    id       SERIAL PRIMARY KEY,
    title    VARCHAR(300) NOT NULL,
    content  TEXT,
    date     DATE,
    author   VARCHAR(200),
    priority VARCHAR(20) DEFAULT 'medium',
    active   BOOLEAN DEFAULT TRUE
);

-- Seva Categories
CREATE TABLE IF NOT EXISTS seva_categories (
    id          SERIAL PRIMARY KEY,
    name        VARCHAR(200) NOT NULL,
    description TEXT,
    active      BOOLEAN DEFAULT TRUE,
    sort_order  INTEGER DEFAULT 0
);

-- eSatsang Attendance
CREATE TABLE IF NOT EXISTS esatsang_attendance (
    id              SERIAL PRIMARY KEY,
    attendance_date DATE,
    member_id       VARCHAR(50),
    event_name      VARCHAR(300),
    first_name      VARCHAR(100),
    middle_name     VARCHAR(100),
    last_name       VARCHAR(100),
    member_uid      VARCHAR(50),
    branch_name     VARCHAR(200),
    location        VARCHAR(200),
    attendance_type VARCHAR(50)
);

-- Indexes for esatsang_attendance (speed up ORDER BY date, member UID lookups)
CREATE INDEX IF NOT EXISTS idx_esatsang_date     ON esatsang_attendance (attendance_date DESC);
CREATE INDEX IF NOT EXISTS idx_esatsang_uid      ON esatsang_attendance (member_uid);
CREATE INDEX IF NOT EXISTS idx_esatsang_member   ON esatsang_attendance (member_id);
CREATE INDEX IF NOT EXISTS idx_esatsang_branch   ON esatsang_attendance (branch_name);

-- Branch Attendance
CREATE TABLE IF NOT EXISTS branch_attendance (
    id                  SERIAL PRIMARY KEY,
    member_id           VARCHAR(50),
    member_name         VARCHAR(200),
    events_attended     INTEGER DEFAULT 0,
    total_branch_events INTEGER DEFAULT 0,
    branch_name         VARCHAR(200)
);

-- Haazri Attendance
CREATE TABLE IF NOT EXISTS haazri_attendance (
    id                SERIAL PRIMARY KEY,
    uid               VARCHAR(50),
    name              VARCHAR(200),
    date_time_str     VARCHAR(100),
    haazri_id         VARCHAR(50),
    event_name        VARCHAR(300),
    branch_name       VARCHAR(200),
    geolocation_name  VARCHAR(300)
);

-- Member Details (imported from Excel)
CREATE TABLE IF NOT EXISTS member_details (
    sl                              INTEGER,
    uid                             VARCHAR(50) PRIMARY KEY,
    name                            VARCHAR(200),
    date_of_initiation              DATE,
    bsl                             VARCHAR(50),
    date_of_birth                   DATE,
    date_of_registration_jigyasu    DATE,
    date_of_first_initiation        DATE,
    date_of_second_initiation       DATE,
    caste                           VARCHAR(100),
    nationality                     VARCHAR(100),
    qualification                   VARCHAR(200),
    occupation                      VARCHAR(200),
    designation                     VARCHAR(200),
    organization                    VARCHAR(200),
    profession                      VARCHAR(200),
    address_line1                   VARCHAR(300),
    address_line2                   VARCHAR(300),
    address_line3                   VARCHAR(300),
    city                            VARCHAR(100),
    pincode                         VARCHAR(20),
    state                           VARCHAR(100),
    country                         VARCHAR(100),
    sn_ext                          VARCHAR(50),
    ashram                          VARCHAR(100),
    email1                          VARCHAR(200),
    email2                          VARCHAR(200),
    mobile1                         VARCHAR(30),
    mobile2                         VARCHAR(30),
    landline                        VARCHAR(30),
    office_phone                    VARCHAR(30),
    blood_group                     VARCHAR(10),
    branch_id_card_received         VARCHAR(100),
    father_title                    VARCHAR(20),
    father_first_name               VARCHAR(100),
    father_middle_name              VARCHAR(100),
    father_last_name                VARCHAR(100),
    father_branch                   VARCHAR(200),
    father_bslno                    VARCHAR(50),
    father_uid                      VARCHAR(50),
    father_doi                      DATE,
    father_phone                    VARCHAR(30),
    father_city                     VARCHAR(100),
    father_state                    VARCHAR(100),
    mother_title                    VARCHAR(20),
    mother_first_name               VARCHAR(100),
    mother_middle_name              VARCHAR(100),
    mother_last_name                VARCHAR(100),
    mother_branch                   VARCHAR(200),
    mother_bslno                    VARCHAR(50),
    mother_uid                      VARCHAR(50),
    mother_doi                      DATE,
    mother_phone                    VARCHAR(30),
    mother_city                     VARCHAR(100),
    mother_state                    VARCHAR(100),
    spouse_title                    VARCHAR(20),
    spouse_first_name               VARCHAR(100),
    spouse_middle_name              VARCHAR(100),
    spouse_last_name                VARCHAR(100),
    spouse_branch                   VARCHAR(200),
    spouse_bslno                    VARCHAR(50),
    spouse_uid                      VARCHAR(50),
    spouse_doi                      DATE,
    spouse_phone                    VARCHAR(30),
    spouse_city                     VARCHAR(100),
    spouse_state                    VARCHAR(100),
    mahila_association_member       VARCHAR(10),
    youth_member                    VARCHAR(10),
    associate_youth_member          VARCHAR(10),
    junior_pre_initiate_member      VARCHAR(10),
    senior_pre_initiate_member      VARCHAR(10),
    crc_member                      VARCHAR(10),
    cca_member                      VARCHAR(10),
    sant_su_member                  VARCHAR(10),
    nee_first_name                  VARCHAR(100),
    nee_middle_name                 VARCHAR(100),
    nee_last_name                   VARCHAR(100),
    ref1_name                       VARCHAR(200),
    ref1_address                    VARCHAR(300),
    ref1_email                      VARCHAR(200),
    ref1_phone                      VARCHAR(30),
    ref1_branch                     VARCHAR(200),
    ref1_relation                   VARCHAR(100),
    ref2_name                       VARCHAR(200),
    ref2_address                    VARCHAR(300),
    ref2_email                      VARCHAR(200),
    ref2_phone                      VARCHAR(30),
    ref2_branch                     VARCHAR(200),
    ref2_relation                   VARCHAR(100),
    dor_youth                       DATE,
    date_of_initiation_new          DATE,
    date_transfer_in                DATE,
    transfer_from_branch            VARCHAR(200),
    date_transfer_out               DATE,
    transfer_to_branch              VARCHAR(200),
    date_of_expire                  DATE,
    record_status                   VARCHAR(50),
    profession_code                 VARCHAR(50),
    communication_grid_code         VARCHAR(50),
    -- Extra fields from FormA
    category                        VARCHAR(100),
    gender                          VARCHAR(20),
    marital_status                  VARCHAR(50),
    previous_branch                 VARCHAR(200)
);

-- Migrate: add FormA extra columns to member_details if upgrading
ALTER TABLE member_details ADD COLUMN IF NOT EXISTS category        VARCHAR(100);
ALTER TABLE member_details ADD COLUMN IF NOT EXISTS gender          VARCHAR(20);
ALTER TABLE member_details ADD COLUMN IF NOT EXISTS marital_status  VARCHAR(50);
ALTER TABLE member_details ADD COLUMN IF NOT EXISTS previous_branch VARCHAR(200);
-- Seva interests: existing members default to blank until they pick from the dropdown.
ALTER TABLE member_details ADD COLUMN IF NOT EXISTS seva_interests  TEXT;

-- Mandatory "Form A" text columns: backfill blanks to 'N/A', default 'N/A', enforce NOT NULL.
-- (Date columns are left nullable — they surface as N/A only in the Form A export.)
DO $$
DECLARE col TEXT;
BEGIN
    FOREACH col IN ARRAY ARRAY[
        'name','category','gender','caste','nationality','qualification','occupation',
        'address_line1','city','pincode','state','country','mobile1',
        'father_title','father_first_name','nee_first_name'
    ] LOOP
        EXECUTE format('UPDATE member_details SET %I = ''N/A'' WHERE %I IS NULL OR btrim(%I) = ''''', col, col, col);
        EXECUTE format('ALTER TABLE member_details ALTER COLUMN %I SET DEFAULT ''N/A''', col);
        EXECUTE format('ALTER TABLE member_details ALTER COLUMN %I SET NOT NULL', col);
    END LOOP;
END $$;

-- Superhumane (children in Sant-Su scheme) — linked to parents via father_uid / mother_uid
CREATE TABLE IF NOT EXISTS superhumane_details (
    id                  SERIAL PRIMARY KEY,
    sno                 INTEGER,
    member_type         VARCHAR(50),
    name                VARCHAR(200),
    form_check          VARCHAR(200),
    uid_check           VARCHAR(100),
    bsl                 VARCHAR(50),
    gender              VARCHAR(5),
    comments            TEXT,
    uid                 VARCHAR(50) UNIQUE,
    date_of_birth       DATE,
    phase               INTEGER,
    branch              VARCHAR(200),
    father_name         VARCHAR(200),
    father_contact      VARCHAR(30),
    father_uid          VARCHAR(50),
    father_doi          DATE,
    mother_name         VARCHAR(200),
    mother_contact      VARCHAR(30),
    mother_uid          VARCHAR(50),
    mother_doi          DATE,
    address             TEXT,
    grandfather_name    VARCHAR(200),
    grandfather_uid     VARCHAR(50),
    grandfather_contact VARCHAR(30),
    grandmother_name    VARCHAR(200),
    grandmother_uid     VARCHAR(50),
    grandmother_contact VARCHAR(30),
    date_entry_scheme   DATE,
    date_exit_scheme    DATE
);

-- OTP tokens for email-based login verification
CREATE TABLE IF NOT EXISTS otp_tokens (
    id         SERIAL PRIMARY KEY,
    email      VARCHAR(200) NOT NULL,
    code       VARCHAR(6)   NOT NULL,
    expires_at TIMESTAMP    NOT NULL,
    used       BOOLEAN      DEFAULT FALSE,
    created_at TIMESTAMP    DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_otp_email ON otp_tokens (email);

-- Tie each OTP to a specific account. Families share inboxes, so email alone
-- is ambiguous — without this, one relative's login invalidates another's code.
ALTER TABLE otp_tokens ADD COLUMN IF NOT EXISTS user_id INTEGER;
CREATE INDEX IF NOT EXISTS idx_otp_user ON otp_tokens (user_id);

-- Why the code was issued: 'login' | 'signup' | 'signup-resend' | 'forgot'
ALTER TABLE otp_tokens ADD COLUMN IF NOT EXISTS purpose VARCHAR(20) DEFAULT 'login';

-- Signups awaiting email verification. Nothing is written to `users` until the
-- code is confirmed, so a mistyped email leaves no orphan row and never
-- occupies a username.
CREATE TABLE IF NOT EXISTS pending_signups (
    id          SERIAL PRIMARY KEY,
    username    VARCHAR(100) NOT NULL,
    password    VARCHAR(255) NOT NULL,
    name        VARCHAR(200) NOT NULL,
    email       VARCHAR(200) NOT NULL,
    member_uid  VARCHAR(50),
    code        VARCHAR(6)   NOT NULL,
    expires_at  TIMESTAMP    NOT NULL,
    created_at  TIMESTAMP    DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_pending_signup_username ON pending_signups (LOWER(username));

CREATE TABLE IF NOT EXISTS member_edit_log (
    id             SERIAL PRIMARY KEY,
    member_uid     TEXT NOT NULL,
    member_name    TEXT,
    edited_by      TEXT,
    edited_at      TIMESTAMPTZ DEFAULT NOW(),
    fields_changed TEXT
);
CREATE INDEX IF NOT EXISTS idx_mel_edited_at ON member_edit_log (edited_at DESC);
-- 'member' = own profile edit, 'child' = a parent editing their Sant-Su child.
ALTER TABLE member_edit_log ADD COLUMN IF NOT EXISTS record_type VARCHAR(20) NOT NULL DEFAULT 'member';

-- Admin edits to member records (who edited whose data, and what changed).
CREATE TABLE IF NOT EXISTS admin_edit_log (
    id             SERIAL PRIMARY KEY,
    member_uid     VARCHAR(50) NOT NULL,
    member_name    TEXT,
    admin_username TEXT,
    admin_name     TEXT,
    fields_changed TEXT,
    edited_at      TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_ael_edited_at ON admin_edit_log (edited_at DESC);

-- Country fields for family members (added later; member_details is the live table).
ALTER TABLE member_details ADD COLUMN IF NOT EXISTS father_country VARCHAR(100);
ALTER TABLE member_details ADD COLUMN IF NOT EXISTS mother_country VARCHAR(100);
ALTER TABLE member_details ADD COLUMN IF NOT EXISTS spouse_country VARCHAR(100);
-- Why an admin deactivated the member (transfer out, expired, ...); cleared on reactivation.
ALTER TABLE member_details ADD COLUMN IF NOT EXISTS deactivation_remark TEXT;

-- Member photos: file name inside PHOTO_DIR (random, never user-supplied).
ALTER TABLE member_details  ADD COLUMN IF NOT EXISTS photo_file TEXT;
ALTER TABLE member_details  ADD COLUMN IF NOT EXISTS photo_updated_at TIMESTAMP;
ALTER TABLE pending_members ADD COLUMN IF NOT EXISTS photo_file TEXT;

-- Spelling fix for a seva option; stored selections must match the option text exactly.
UPDATE member_details  SET seva_interests = REPLACE(seva_interests, 'Night Pehna:', 'Night Pehera:') WHERE seva_interests LIKE '%Night Pehna:%';
UPDATE pending_members SET seva_interests = REPLACE(seva_interests, 'Night Pehna:', 'Night Pehera:') WHERE seva_interests LIKE '%Night Pehna:%';

-- Seva options are now plain categories; fold old "Category: Activity" selections into their category.
UPDATE member_details m SET seva_interests = s.new FROM (
    SELECT uid, string_agg(DISTINCT cat, ', ') AS new FROM (
        SELECT uid, CASE split_part(trim(x), ':', 1)
                      WHEN 'Dayalbagh Field Security' THEN 'Dayalbagh Field Security Duty'
                      WHEN 'Night Pehna' THEN 'Night Pehera'
                      ELSE split_part(trim(x), ':', 1) END AS cat
          FROM member_details, unnest(string_to_array(seva_interests, ',')) AS x
         WHERE seva_interests LIKE '%:%' AND trim(x) <> ''
    ) t GROUP BY uid
) s WHERE m.uid = s.uid;
UPDATE pending_members p SET seva_interests = s.new FROM (
    SELECT id, string_agg(DISTINCT cat, ', ') AS new FROM (
        SELECT id, CASE split_part(trim(x), ':', 1)
                     WHEN 'Dayalbagh Field Security' THEN 'Dayalbagh Field Security Duty'
                     WHEN 'Night Pehna' THEN 'Night Pehera'
                     ELSE split_part(trim(x), ':', 1) END AS cat
          FROM pending_members, unnest(string_to_array(seva_interests, ',')) AS x
         WHERE seva_interests LIKE '%:%' AND trim(x) <> ''
    ) t GROUP BY id
) s WHERE p.id = s.id;

-- "Living in Soami Nagar" uses the SN/EXT codes S / E; fold in long-form values from older forms.
UPDATE member_details  SET sn_ext = 'S' WHERE sn_ext = 'Within SN';
UPDATE member_details  SET sn_ext = 'E' WHERE sn_ext = 'Outside SN';
UPDATE pending_members SET sn_ext = 'S' WHERE sn_ext = 'Within SN';
UPDATE pending_members SET sn_ext = 'E' WHERE sn_ext = 'Outside SN';

-- ═══════════════════════════════════════════════════════════════════
-- Identity migration — member_details.uid is the permanent identifier.
-- Idempotent: safe to re-run on every startup.
-- ═══════════════════════════════════════════════════════════════════

-- Families legitimately share one inbox, so email cannot be unique.
ALTER TABLE users DROP CONSTRAINT IF EXISTS users_email_key;

-- Discard fabricated member_id values (e.g. 'M-10007') that match no member.
UPDATE users SET member_id = NULL
 WHERE member_id IS NOT NULL
   AND member_id NOT IN (SELECT uid FROM member_details);

-- If several accounts already point at the same member, keep the oldest and
-- unlink the rest, otherwise the UNIQUE constraint below cannot be created.
UPDATE users SET member_id = NULL
 WHERE id IN (
     SELECT id FROM (
         SELECT id, ROW_NUMBER() OVER (PARTITION BY member_id ORDER BY id) AS rn
           FROM users WHERE member_id IS NOT NULL
     ) dupes WHERE rn > 1
 );

-- Backfill only where the email identifies exactly ONE member AND exactly one
-- account wants that member. Anything ambiguous stays NULL and is claimed by
-- UID/Branch ID at next login.
WITH candidate AS (
    SELECT usr.id AS user_id, MIN(md.uid) AS uid
      FROM users usr
      JOIN member_details md
        ON LOWER(TRIM(md.email1)) = LOWER(TRIM(usr.email))
        OR LOWER(TRIM(md.email2)) = LOWER(TRIM(usr.email))
     WHERE usr.role = 'member' AND usr.member_id IS NULL
     GROUP BY usr.id
    HAVING COUNT(DISTINCT md.uid) = 1
),
unclaimed AS (
    SELECT uid, MIN(user_id) AS user_id
      FROM candidate
     WHERE uid NOT IN (SELECT member_id FROM users WHERE member_id IS NOT NULL)
     GROUP BY uid
    HAVING COUNT(*) = 1
)
UPDATE users u SET member_id = p.uid
  FROM unclaimed p
 WHERE u.id = p.user_id;

-- One account per member, and uid changes cascade instead of orphaning.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'users_member_id_key') THEN
        ALTER TABLE users ADD CONSTRAINT users_member_id_key UNIQUE (member_id);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'users_member_id_fkey') THEN
        ALTER TABLE users ADD CONSTRAINT users_member_id_fkey
            FOREIGN KEY (member_id) REFERENCES member_details (uid)
            ON UPDATE CASCADE ON DELETE SET NULL;
    END IF;
END $$;

-- Personal login links (https://snbranch.org/<token>), one active link per member.
CREATE TABLE IF NOT EXISTS member_links (
    id            SERIAL PRIMARY KEY,
    member_uid    VARCHAR(50) NOT NULL REFERENCES member_details (uid)
                  ON UPDATE CASCADE ON DELETE CASCADE,
    token         CHAR(16)    NOT NULL UNIQUE,
    created_at    TIMESTAMP   NOT NULL DEFAULT NOW(),
    created_by    VARCHAR(100),
    revoked_at    TIMESTAMP,
    last_used_at  TIMESTAMP,
    use_count     INTEGER     NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_member_links_one_active
    ON member_links (member_uid) WHERE revoked_at IS NULL;

-- Server-generated settings shared by all workers (e.g. session signing key when SECRET_KEY is unset).
CREATE TABLE IF NOT EXISTS app_settings (
    key   VARCHAR(100) PRIMARY KEY,
    value TEXT NOT NULL
);

