"""Админы тушаалууд:  python -m app.manage <command> ...   (--help)"""
import argparse, secrets
from . import auth, config, db

def user_id(con, name):
    u = con.execute("SELECT id FROM users WHERE username=%s", (name.lower(),)).fetchone()
    if not u:
        raise SystemExit(f"Хэрэглэгч олдсонгүй: {name}")
    return u["id"]

def dept_id(con, name):
    con.execute("INSERT INTO departments (name) VALUES (%s) ON CONFLICT DO NOTHING", (name,))
    return con.execute("SELECT id FROM departments WHERE name=%s", (name,)).fetchone()["id"]

def add_user(con, username, full_name, dept, manager=None, email=None, roles=(), password=None):
    con.execute("""INSERT INTO users (username, full_name, department_id, manager_id, email, password_hash)
        VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (username) DO UPDATE SET full_name=EXCLUDED.full_name,
        department_id=EXCLUDED.department_id, manager_id=EXCLUDED.manager_id, email=EXCLUDED.email,
        password_hash=COALESCE(EXCLUDED.password_hash, users.password_hash), is_active=TRUE""",
        (username.lower(), full_name, dept_id(con, dept), user_id(con, manager) if manager else None, email,
         auth.hash_password(password) if password else None))
    uid = user_id(con, username)
    con.execute("DELETE FROM user_roles WHERE user_id=%s", (uid,))
    for r in roles:
        con.execute("INSERT INTO user_roles VALUES (%s,%s)", (uid, r))

def set_approver(con, dept, step, username, min_amount=0):
    con.execute("""INSERT INTO approval_matrix (department_id, step, approver_id, min_amount) VALUES (%s,%s,%s,%s)
        ON CONFLICT (department_id, step) DO UPDATE SET approver_id=EXCLUDED.approver_id, min_amount=EXCLUDED.min_amount""",
        (dept_id(con, dept), step, user_id(con, username), min_amount))

def demo(con, password):
    d = "Оффис менежмент"
    add_user(con, "zahiral", "Туршилтын захирал", d, roles=["approver"], password=password)
    add_user(con, "udirdlaga", "Туршилтын шууд удирдлага", d, "zahiral", password=password)
    add_user(con, "ajiltan", "Туршилтын ажилтан", d, "udirdlaga", password=password)
    add_user(con, "ha", "Туршилтын ХА мэргэжилтэн", "Худалдан авалт", roles=["proc"], password=password)
    add_user(con, "sanhuu", "Туршилтын санхүүч", "Санхүү", roles=["fin"], password=password)
    add_user(con, "admin", "Туршилтын админ", "Худалдан авалт", "udirdlaga", roles=["admin"], password=password)
    set_approver(con, d, 1, "zahiral")
    set_approver(con, "Худалдан авалт", 1, "zahiral")      # админы харьцуулалтыг батлах матриц

def main():
    p = argparse.ArgumentParser(prog="python -m app.manage")
    s = p.add_subparsers(dest="cmd", required=True)
    a = s.add_parser("add-user"); a.add_argument("username"); a.add_argument("full_name"); a.add_argument("department")
    a.add_argument("--manager"); a.add_argument("--email"); a.add_argument("--role", action="append", default=[], choices=["admin", "proc", "fin", "approver"])
    a.add_argument("--password", action="store_true", help="нууц үг асууна (AUTH_MODE=local)")
    a = s.add_parser("approver"); a.add_argument("department"); a.add_argument("step", type=int); a.add_argument("username"); a.add_argument("--min", type=float, default=0)
    a = s.add_parser("contract"); a.add_argument("supplier"); a.add_argument("item_keyword"); a.add_argument("valid_to")
    a = s.add_parser("conflict"); a.add_argument("username"); a.add_argument("supplier")
    a = s.add_parser("disable"); a.add_argument("username")
    s.add_parser("demo", help="туршилтын хэрэглэгчид (зөвхөн AUTH_MODE=local)")
    args = p.parse_args()
    if not db.url():
        raise SystemExit("Эхлээд сангийн холболтоо тохируулна уу (http://localhost:8000/setup.html)")
    db.init()
    with db.conn() as con:
        if args.cmd == "add-user":
            pw = None
            if args.password:
                import getpass
                pw = getpass.getpass("Нууц үг: ")
            add_user(con, args.username, args.full_name, args.department, args.manager, args.email, args.role, pw)
        elif args.cmd == "approver":
            set_approver(con, args.department, args.step, args.username, args.min)
        elif args.cmd == "contract":
            con.execute("INSERT INTO contracts (supplier,item_keyword,valid_to) VALUES (%s,%s,%s)", (args.supplier, args.item_keyword, args.valid_to))
        elif args.cmd == "conflict":
            con.execute("INSERT INTO conflicts VALUES (%s,%s) ON CONFLICT DO NOTHING", (user_id(con, args.username), args.supplier))
        elif args.cmd == "disable":
            uid = user_id(con, args.username)
            con.execute("UPDATE users SET is_active=FALSE WHERE id=%s", (uid,))
            con.execute("DELETE FROM sessions WHERE user_id=%s", (uid,))
        elif args.cmd == "demo":
            if config.AUTH_MODE != "local":
                raise SystemExit("demo нь зөвхөн AUTH_MODE=local үед ажиллана")
            pw = secrets.token_urlsafe(9)
            demo(con, pw)
            print(f"Хэрэглэгчид: ajiltan, udirdlaga, ha, sanhuu, zahiral, admin\nНууц үг (бүгд): {pw}")
    db.close()

if __name__ == "__main__":
    main()
