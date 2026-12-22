CREATE TABLE IF NOT EXISTS departments (
  id SERIAL PRIMARY KEY,
  name TEXT UNIQUE NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
  id SERIAL PRIMARY KEY,
  username TEXT UNIQUE NOT NULL,
  full_name TEXT NOT NULL,
  email TEXT,
  department_id INT REFERENCES departments(id),
  manager_id INT REFERENCES users(id),
  password_hash TEXT,              -- зөвхөн AUTH_MODE=local үед
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  failed_logins INT NOT NULL DEFAULT 0,
  locked_until TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS user_roles (
  user_id INT REFERENCES users(id) ON DELETE CASCADE,
  role TEXT NOT NULL CHECK (role IN ('admin','proc','fin','approver')),
  PRIMARY KEY (user_id, role)
);
-- Нэгдсэн платформ: хуучин сан (зөвхөн proc, fin) дээр эрхийн жагсаалтыг өргөтгөнө
ALTER TABLE user_roles DROP CONSTRAINT IF EXISTS user_roles_role_check;
ALTER TABLE user_roles ADD CONSTRAINT user_roles_role_check CHECK (role IN ('admin','proc','fin','approver'));
-- Эрх олгосон, хассан түүх: зөвхөн нэмнэ (доорх forbid_change trigger)
CREATE TABLE IF NOT EXISTS role_audit (
  id SERIAL PRIMARY KEY,
  changed_by INT NOT NULL REFERENCES users(id),
  user_id INT NOT NULL REFERENCES users(id),
  role TEXT NOT NULL,
  granted BOOLEAN NOT NULL,
  at TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Эрх шилжүүлэх матриц: дүн min_amount-аас их бол тухайн алхмын хүн батална
CREATE TABLE IF NOT EXISTS approval_matrix (
  id SERIAL PRIMARY KEY,
  department_id INT NOT NULL REFERENCES departments(id),
  step INT NOT NULL,
  min_amount NUMERIC(14,2) NOT NULL DEFAULT 0,
  approver_id INT NOT NULL REFERENCES users(id),
  UNIQUE (department_id, step)
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  user_id INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at TIMESTAMPTZ NOT NULL
);
-- Шалгалтын лавлах өгөгдөл
CREATE TABLE IF NOT EXISTS contracts (
  id SERIAL PRIMARY KEY,
  supplier TEXT NOT NULL,
  item_keyword TEXT NOT NULL,
  valid_to DATE NOT NULL
);
CREATE TABLE IF NOT EXISTS conflicts (
  user_id INT NOT NULL REFERENCES users(id),
  supplier TEXT NOT NULL,
  PRIMARY KEY (user_id, supplier)
);
CREATE SEQUENCE IF NOT EXISTS request_no_seq;
CREATE TABLE IF NOT EXISTS requests (
  id SERIAL PRIMARY KEY,
  no TEXT UNIQUE NOT NULL,
  requester_id INT NOT NULL REFERENCES users(id),
  manager_id INT REFERENCES users(id),
  department_id INT NOT NULL REFERENCES departments(id),
  stage TEXT NOT NULL DEFAULT 'draft' CHECK (stage IN
    ('draft','manager','proc1','finance','proc2','approver','done','returned','cancelled')),
  version INT NOT NULL DEFAULT 1,
  purpose TEXT NOT NULL,
  supplier TEXT NOT NULL,
  supplier_reg TEXT NOT NULL DEFAULT '',
  quote_no TEXT NOT NULL DEFAULT '',
  valid_until DATE,
  quote_total NUMERIC(14,2),
  pay_terms TEXT NOT NULL,
  delivery TEXT NOT NULL DEFAULT '',
  warranty TEXT NOT NULL DEFAULT '',
  budget_line TEXT,
  budget_amount NUMERIC(14,2),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS requests_stage_idx ON requests(stage);
-- Нэгдсэн урсгал: нэг хүсэлт = аль ч төрөл (kind NULL = системээр таамаглуулна, илгээхэд тогтоно)
ALTER TABLE requests ADD COLUMN IF NOT EXISTS kind TEXT CHECK (kind IN ('direct','comparison','special','tender'));
ALTER TABLE requests ADD COLUMN IF NOT EXISTS kind_suggested TEXT;
ALTER TABLE requests ADD COLUMN IF NOT EXISTS kind_reason TEXT NOT NULL DEFAULT '';
ALTER TABLE requests ADD COLUMN IF NOT EXISTS condition_no INT CHECK (condition_no BETWEEN 1 AND 5);
ALTER TABLE requests ADD COLUMN IF NOT EXISTS justification TEXT NOT NULL DEFAULT '';
ALTER TABLE requests ADD COLUMN IF NOT EXISTS offers JSONB NOT NULL DEFAULT '[]';
ALTER TABLE requests ADD COLUMN IF NOT EXISTS portal BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE requests ADD COLUMN IF NOT EXISTS ai_review JSONB;          -- тусгай нөхцөл: AI хоёр дахь шалгалтын хариу (app/special.py)
-- өмнөх хувилбарт зөвхөн шууд худалдан авалт байсан
-- (цуцлагдсан ноорог төрөлгүй байж болно: түгжээтэй тул хөндөхгүй)
UPDATE requests SET kind='direct' WHERE kind IS NULL AND stage NOT IN ('draft','returned','cancelled');
CREATE TABLE IF NOT EXISTS request_items (
  id SERIAL PRIMARY KEY,
  request_id INT NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
  line INT NOT NULL,
  name TEXT NOT NULL,
  spec TEXT NOT NULL DEFAULT '',
  unit TEXT NOT NULL DEFAULT 'ш',
  qty NUMERIC(12,2) NOT NULL CHECK (qty > 0),
  price NUMERIC(14,2) NOT NULL CHECK (price > 0)
);
CREATE TABLE IF NOT EXISTS attachments (
  id SERIAL PRIMARY KEY,
  request_id INT NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK (kind IN ('quote','invoice')),
  filename TEXT NOT NULL,
  content_type TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  data BYTEA NOT NULL,
  uploaded_by INT NOT NULL REFERENCES users(id),
  uploaded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  is_current BOOLEAN NOT NULL DEFAULT TRUE
);
ALTER TABLE attachments DROP CONSTRAINT IF EXISTS attachments_kind_check;
ALTER TABLE attachments ADD CONSTRAINT attachments_kind_check
  CHECK (kind IN ('quote','invoice','evidence','offer','committee','report'));
CREATE TABLE IF NOT EXISTS request_approvers (
  request_id INT NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
  step INT NOT NULL,
  user_id INT NOT NULL REFERENCES users(id),
  approved_at TIMESTAMPTZ,
  PRIMARY KEY (request_id, step)
);
-- Аудитын мөр: зөвхөн нэмнэ, засах болон устгахыг хориглоно
CREATE TABLE IF NOT EXISTS actions (
  id SERIAL PRIMARY KEY,
  request_id INT NOT NULL REFERENCES requests(id),
  user_id INT NOT NULL REFERENCES users(id),
  stage TEXT NOT NULL,
  action TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  total NUMERIC(14,2) NOT NULL,
  alerts JSONB NOT NULL DEFAULT '[]',
  at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE OR REPLACE FUNCTION forbid_change() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION 'actions is append-only'; END $$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS actions_immutable ON actions;
CREATE TRIGGER actions_immutable BEFORE UPDATE OR DELETE ON actions
  FOR EACH ROW EXECUTE FUNCTION forbid_change();
DROP TRIGGER IF EXISTS role_audit_immutable ON role_audit;
CREATE TRIGGER role_audit_immutable BEFORE UPDATE OR DELETE ON role_audit
  FOR EACH ROW EXECUTE FUNCTION forbid_change();
-- Шийдвэрийн сан (app/bank.py): дууссан хүсэлт бүрийн бүрэн хуулбар. Зөвхөн нэмнэ.
CREATE TABLE IF NOT EXISTS decisions (
  id SERIAL PRIMARY KEY,
  request_id INT UNIQUE NOT NULL REFERENCES requests(id),
  outcome TEXT NOT NULL CHECK (outcome IN ('approved','cancelled')),
  kind TEXT NOT NULL,
  total NUMERIC(16,2) NOT NULL,
  snapshot JSONB NOT NULL,
  sheet BYTEA NOT NULL,
  sheet_sha256 TEXT NOT NULL,
  decided_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
DROP TRIGGER IF EXISTS decisions_immutable ON decisions;
CREATE TRIGGER decisions_immutable BEFORE UPDATE OR DELETE ON decisions
  FOR EACH ROW EXECUTE FUNCTION forbid_change();
-- Батлагдсан, цуцлагдсан хүсэлтийг түгжинэ: API-аас гадуур ч засах, устгах боломжгүй
CREATE OR REPLACE FUNCTION forbid_locked() RETURNS trigger AS $$
DECLARE rid INT;
BEGIN
  IF TG_TABLE_NAME = 'requests' THEN
    IF OLD.stage IN ('done','cancelled') THEN RAISE EXCEPTION 'request % is locked', OLD.no; END IF;
  ELSE
    IF TG_OP <> 'INSERT' THEN
      rid := OLD.request_id;
      IF EXISTS (SELECT 1 FROM requests WHERE id=rid AND stage IN ('done','cancelled')) THEN RAISE EXCEPTION 'request % is locked', rid; END IF;
    END IF;
    IF TG_OP <> 'DELETE' THEN
      rid := NEW.request_id;
      IF EXISTS (SELECT 1 FROM requests WHERE id=rid AND stage IN ('done','cancelled')) THEN RAISE EXCEPTION 'request % is locked', rid; END IF;
    END IF;
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS requests_locked ON requests;
CREATE TRIGGER requests_locked BEFORE UPDATE OR DELETE ON requests FOR EACH ROW EXECUTE FUNCTION forbid_locked();
DROP TRIGGER IF EXISTS items_locked ON request_items;
CREATE TRIGGER items_locked BEFORE INSERT OR UPDATE OR DELETE ON request_items FOR EACH ROW EXECUTE FUNCTION forbid_locked();
DROP TRIGGER IF EXISTS attachments_locked ON attachments;
CREATE TRIGGER attachments_locked BEFORE INSERT OR UPDATE OR DELETE ON attachments FOR EACH ROW EXECUTE FUNCTION forbid_locked();
DROP TRIGGER IF EXISTS approvers_locked ON request_approvers;
CREATE TRIGGER approvers_locked BEFORE INSERT OR UPDATE OR DELETE ON request_approvers FOR EACH ROW EXECUTE FUNCTION forbid_locked();
-- Cloud deploy-д файл бичих боломжгүй тул Claude API түлхүүрийг database-д хадгална
CREATE TABLE IF NOT EXISTS app_settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL DEFAULT '',
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Түлхүүрийг вэбээр (Админ → Тохиргоо) өөрчилсөн түүх. Утгыг биш, хэн хэзээ юу хийснийг л бичнэ. Зөвхөн нэмнэ.
CREATE TABLE IF NOT EXISTS settings_audit (
  id SERIAL PRIMARY KEY,
  name TEXT NOT NULL,
  action TEXT NOT NULL CHECK (action IN ('set','cleared')),
  hint TEXT NOT NULL DEFAULT '',
  changed_by INT NOT NULL REFERENCES users(id),
  at TIMESTAMPTZ NOT NULL DEFAULT now()
);
DROP TRIGGER IF EXISTS settings_audit_immutable ON settings_audit;
CREATE TRIGGER settings_audit_immutable BEFORE UPDATE OR DELETE ON settings_audit
  FOR EACH ROW EXECUTE FUNCTION forbid_change();
