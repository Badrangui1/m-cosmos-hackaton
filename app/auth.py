import hashlib, hmac, os, secrets, ssl
from fastapi import HTTPException, Request
from . import config, db

def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1)
    return salt.hex() + "$" + h.hex()

def _check_local(pw, stored):
    if not stored:
        return False
    salt, h = stored.split("$")
    test = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    return hmac.compare_digest(test.hex(), h)

def _check_ldap(username, pw):
    from ldap3 import Connection, Server, Tls
    if not config.LDAP_URL.lower().startswith("ldaps://"):
        raise HTTPException(500, "LDAP_URL нь ldaps:// байх ёстой")
    tls = Tls(validate=ssl.CERT_REQUIRED, ca_certs_file=config.LDAP_CA_FILE)
    server = Server(config.LDAP_URL, tls=tls, connect_timeout=5)
    try:
        c = Connection(server, user=f"{username}@{config.LDAP_DOMAIN}", password=pw, receive_timeout=5)
        ok = c.bind()
        c.unbind()
        return ok
    except Exception:
        return False

def login(username: str, password: str) -> str:
    username = username.strip().lower()
    # Хоосон нууц үгээр AD руу хандвал anonymous bind амжилттай болдог тул заавал шалгана
    if not password:
        raise HTTPException(401, "Нэвтрэх нэр эсвэл нууц үг буруу")
    token = None
    with db.conn() as con:
        u = con.execute("""SELECT *, locked_until > now() AS locked FROM users
                           WHERE username=%s AND is_active FOR UPDATE""", (username,)).fetchone()
        if u and not u["locked"]:
            ok = _check_ldap(username, password) if config.AUTH_MODE == "ldap" else _check_local(password, u["password_hash"])
            if ok:
                token = secrets.token_urlsafe(32)
                con.execute("UPDATE users SET failed_logins=0, locked_until=NULL WHERE id=%s", (u["id"],))
                con.execute("DELETE FROM sessions WHERE expires_at < now()")
                con.execute("INSERT INTO sessions VALUES (%s,%s, now() + make_interval(hours => %s))",
                            (_th(token), u["id"], config.SESSION_HOURS))
            else:
                # 5 удаа буруу бол 15 минут түгжинэ
                con.execute("""UPDATE users SET failed_logins = CASE WHEN failed_logins>=4 THEN 0 ELSE failed_logins+1 END,
                               locked_until = CASE WHEN failed_logins>=4 THEN now() + interval '15 minutes' END
                               WHERE id=%s""", (u["id"],))
    if not token:
        raise HTTPException(401, "Нэвтрэх нэр эсвэл нууц үг буруу")
    return token

def _th(token):
    return hashlib.sha256(token.encode()).hexdigest()

def logout(token):
    with db.conn() as con:
        con.execute("DELETE FROM sessions WHERE token_hash=%s", (_th(token),))

def current_user(request: Request) -> dict:
    token = request.cookies.get("session")
    if token:
        with db.conn() as con:
            u = con.execute("""SELECT u.id, u.username, u.full_name, u.manager_id, u.department_id, d.name AS department,
                   COALESCE((SELECT array_agg(role) FROM user_roles r WHERE r.user_id=u.id), '{}') AS roles
                 FROM sessions s JOIN users u ON u.id=s.user_id LEFT JOIN departments d ON d.id=u.department_id
                 WHERE s.token_hash=%s AND s.expires_at > now() AND u.is_active""", (_th(token),)).fetchone()
        if u:
            return u
    raise HTTPException(401, "Нэвтэрнэ үү")
