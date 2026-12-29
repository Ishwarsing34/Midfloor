CREATE TABLE IF NOT EXISTS demo_sessions (
  id uuid PRIMARY KEY,
  ip_hash text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS demo_sessions_ip ON demo_sessions (ip_hash, created_at);

-- Counted apart from sessions, so deleting a visitor's data does not reset the caps.
CREATE TABLE IF NOT EXISTS daily_usage (
  day date NOT NULL,
  bucket text NOT NULL,
  used int NOT NULL DEFAULT 0,
  PRIMARY KEY (day, bucket)
);

CREATE TABLE IF NOT EXISTS buildings (
  id int PRIMARY KEY, name text NOT NULL, area text NOT NULL, aliases text[] NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS lifts (
  id int PRIMARY KEY, building_id int NOT NULL REFERENCES buildings, label text NOT NULL,
  UNIQUE (building_id, label)
);
CREATE TABLE IF NOT EXISTS staff (
  id int PRIMARY KEY, name text NOT NULL, title text NOT NULL, call_order int NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS technicians (
  id int PRIMARY KEY, name text NOT NULL, area text NOT NULL, skill text NOT NULL
);

CREATE TABLE IF NOT EXISTS incidents (
  id uuid PRIMARY KEY,
  session_id uuid NOT NULL REFERENCES demo_sessions ON DELETE CASCADE,
  lift_id int REFERENCES lifts,
  kind text NOT NULL CHECK (kind IN ('trapped', 'fault')),
  state text NOT NULL DEFAULT 'active' CHECK (state IN ('active', 'resolved', 'merged')),
  priority int NOT NULL,
  alert_state text NOT NULL DEFAULT 'none'
    CHECK (alert_state IN ('none', 'alerting', 'accepted', 'unanswered')),
  people int,
  injured text,
  fault text,
  merged_into uuid REFERENCES incidents ON DELETE CASCADE,
  created_at timestamptz NOT NULL DEFAULT now(),
  resolved_at timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_incident_per_lift
  ON incidents (session_id, lift_id) WHERE state = 'active' AND lift_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS calls (
  id uuid PRIMARY KEY,
  session_id uuid NOT NULL REFERENCES demo_sessions ON DELETE CASCADE,
  incident_id uuid REFERENCES incidents ON DELETE SET NULL,
  room text NOT NULL UNIQUE,
  provider text NOT NULL,
  model text NOT NULL,
  own_key boolean NOT NULL DEFAULT false,
  state text NOT NULL DEFAULT 'live' CHECK (state IN ('live', 'ended')),
  safety text NOT NULL DEFAULT 'unknown' CHECK (safety IN ('unknown', 'trapped', 'clear')),
  agent_state text NOT NULL DEFAULT 'starting'
    CHECK (agent_state IN ('starting', 'live', 'quiet', 'lost', 'done')),
  agent_seen_at timestamptz,
  break_requested boolean NOT NULL DEFAULT false,
  flagged_turn bigint,
  asked_again boolean NOT NULL DEFAULT false,
  unclear_count int NOT NULL DEFAULT 0,
  end_reason text,
  summary text,
  created_at timestamptz NOT NULL DEFAULT now(),
  ended_at timestamptz
);
CREATE INDEX IF NOT EXISTS calls_session ON calls (session_id);
ALTER TABLE calls ADD COLUMN IF NOT EXISTS agent_job text;
-- A place that is not certain or not complete yet, shown to staff until the lift is saved.
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS maybe_place text;

CREATE TABLE IF NOT EXISTS call_turns (
  id bigserial PRIMARY KEY,
  call_id uuid NOT NULL REFERENCES calls ON DELETE CASCADE,
  item_id text NOT NULL,
  role text NOT NULL CHECK (role IN ('caller', 'asha')),
  text text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  spoken_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (call_id, item_id)
);
ALTER TABLE call_turns ADD COLUMN IF NOT EXISTS spoken_at timestamptz NOT NULL DEFAULT now();

CREATE TABLE IF NOT EXISTS alerts (
  id uuid PRIMARY KEY,
  incident_id uuid NOT NULL REFERENCES incidents ON DELETE CASCADE,
  staff_id int NOT NULL REFERENCES staff,
  attempt int NOT NULL,
  -- An overdue alert can still be accepted: late help beats none.
  status text NOT NULL DEFAULT 'open'
    CHECK (status IN ('open', 'overdue', 'accepted', 'closed', 'lapsed')),
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  accepted_at timestamptz,
  joined_at timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS one_accepted_alert ON alerts (incident_id) WHERE status = 'accepted';

CREATE TABLE IF NOT EXISTS job_offers (
  id uuid PRIMARY KEY,
  incident_id uuid NOT NULL REFERENCES incidents ON DELETE CASCADE,
  technician_id int NOT NULL REFERENCES technicians,
  status text NOT NULL DEFAULT 'open'
    CHECK (status IN ('open', 'accepted', 'declined', 'expired', 'cancelled')),
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_offer
  ON job_offers (incident_id) WHERE status IN ('open', 'accepted');

CREATE TABLE IF NOT EXISTS incident_events (
  id bigserial PRIMARY KEY,
  session_id uuid NOT NULL REFERENCES demo_sessions ON DELETE CASCADE,
  call_id uuid,
  incident_id uuid,
  type text NOT NULL,
  details jsonb NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS incident_events_session ON incident_events (session_id, id);

CREATE OR REPLACE FUNCTION refuse_event_update() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'incident_events rows are never changed'; END $$;
CREATE OR REPLACE TRIGGER incident_events_append_only
  BEFORE UPDATE ON incident_events FOR EACH ROW EXECUTE FUNCTION refuse_event_update();

CREATE TABLE IF NOT EXISTS scheduled_jobs (
  id bigserial PRIMARY KEY,
  session_id uuid NOT NULL REFERENCES demo_sessions ON DELETE CASCADE,
  type text NOT NULL,
  ref_id uuid NOT NULL,
  due_at timestamptz NOT NULL,
  attempts int NOT NULL DEFAULT 0,
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done', 'cancelled', 'failed'))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_pending_job ON scheduled_jobs (type, ref_id) WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS pending_jobs ON scheduled_jobs (due_at) WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS session_keys (
  id uuid PRIMARY KEY,
  session_id uuid NOT NULL REFERENCES demo_sessions ON DELETE CASCADE,
  call_id uuid REFERENCES calls ON DELETE CASCADE,
  provider text NOT NULL,
  ciphertext bytea NOT NULL,
  expires_at timestamptz NOT NULL
);

-- Made-up sample data.
INSERT INTO buildings (id, name, area, aliases) VALUES
  (1, 'Sunrise Heights', 'Andheri', '{"सनराइज हाइट्स"}'),
  (2, 'Sunrise Residency', 'Bandra', '{"सनराइज रेजीडेंसी"}'),
  (3, 'Lotus Tower', 'Powai', '{"लोटस टावर","Lotus Towers"}'),
  (4, 'Green Park Apartments', 'Andheri', '{"ग्रीन पार्क","Green Park"}'),
  (5, 'Shanti Niwas', 'Dadar', '{"शांति निवास"}'),
  (6, 'Orchid Business Centre', 'Powai', '{"ऑर्किड बिजनेस सेंटर","Orchid Center"}')
ON CONFLICT (id) DO NOTHING;
INSERT INTO lifts (id, building_id, label) VALUES
  (1,1,'A'),(2,1,'B'),(3,2,'A'),(4,2,'B'),(5,3,'1'),(6,3,'2'),(7,3,'Service'),
  (8,4,'1'),(9,4,'2'),(10,5,'1'),(11,6,'1'),(12,6,'2'),(13,6,'Service')
ON CONFLICT (id) DO NOTHING;
INSERT INTO staff (id, name, title, call_order) VALUES
  (1,'Meera Joshi','Control room',1),(2,'Imran Shaikh','Shift supervisor',2),(3,'Kavita Rao','Operations head',3)
ON CONFLICT (id) DO NOTHING;
INSERT INTO technicians (id, name, area, skill) VALUES
  (1,'Ravi Patil','Andheri','rescue'),(2,'Suresh Naik','Powai','rescue'),(3,'Farhan Ali','Bandra','rescue'),
  (4,'Deepak More','Dadar','general'),(5,'Anita Kamble','Andheri','general'),(6,'Joseph Dsouza','Powai','general')
ON CONFLICT (id) DO NOTHING;
