# /opt/matrix-idp/idp.py — puente OIDC: Akkoma (OAuth2) → OpenID Connect para Continuwuity (Matrix)
# Nunca registra códigos, tokens ni secretos. Estado en memoria (1 worker con hilos).
import base64, hashlib, hmac, html, json, logging, re, secrets, threading, time, urllib.parse
import jwt, requests
from cryptography.hazmat.primitives import serialization
from flask import Flask, request, redirect, jsonify

CONF_PATH = "/etc/matrix-idp/idp.conf"
KEY_PATH = "/etc/matrix-idp/firma.pem"
LOG_FILE = "/var/log/matrix-idp/idp.log"
HTTP_TIMEOUT = 10
REQ_TTL, CODE_TTL, TOKEN_TTL = 600, 60, 300
LOCALPART = re.compile(r"^[a-z0-9._=/+-]+$")

logging.basicConfig(filename=LOG_FILE, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("matrix-idp")

def load_conf():
    cfg = {}
    with open(CONF_PATH) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                cfg[k.strip()] = v.strip()
    return cfg

CFG = load_conf()
ISSUER = CFG["ISSUER"].rstrip("/")
AKKOMA = CFG["AKKOMA_BASE_URL"].rstrip("/")
with open(KEY_PATH, "rb") as f:
    PRIV = serialization.load_pem_private_key(f.read(), password=None)

def b64u(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
_n = PRIV.public_key().public_numbers()
JWK = {"kty": "EC", "crv": "P-256", "x": b64u(_n.x.to_bytes(32, "big")), "y": b64u(_n.y.to_bytes(32, "big")),
       "use": "sig", "alg": "ES256"}
JWK["kid"] = hashlib.sha256(json.dumps({k: JWK[k] for k in ("crv", "kty", "x", "y")},
                                       sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]

CLIENTS = {CFG["CLIENT_ID"]: {"secret": CFG["CLIENT_SECRET"], "redirect": CFG["CLIENT_REDIRECT_URI"]}}
TEST = CFG.get("TEST_CLIENT_ENABLED") == "1"
if TEST:
    CLIENTS["prueba"] = {"secret": secrets.token_urlsafe(32), "redirect": ISSUER + "/prueba/fin"}

LOCK = threading.Lock()
PEND, CODES, TOKENS, PRUEBA = {}, {}, {}, {}

def purge():
    now = time.time()
    for d in (PEND, CODES, TOKENS, PRUEBA):
        for k in [k for k, v in d.items() if v["exp"] < now]:
            del d[k]

def no_cache(resp):
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Pragma"] = "no-cache"
    return resp

def con_params(uri, params):
    return uri + ("&" if "?" in uri else "?") + urllib.parse.urlencode(params)

def pagina(titulo, cuerpo, codigo=200):
    h = f"<!doctype html><meta charset=utf-8><title>{html.escape(titulo)}</title><h1>{html.escape(titulo)}</h1>{cuerpo}"
    return no_cache(app.response_class(h, status=codigo, mimetype="text/html"))

app = Flask(__name__)

@app.get("/idp/.well-known/openid-configuration")
def discovery():
    return jsonify({
        "issuer": ISSUER,
        "authorization_endpoint": ISSUER + "/authorize",
        "token_endpoint": ISSUER + "/token",
        "userinfo_endpoint": ISSUER + "/userinfo",
        "jwks_uri": ISSUER + "/jwks",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code"],
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": ["ES256"],
        "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post"],
        "scopes_supported": ["openid", "profile"],
        "claims_supported": ["sub", "iss", "aud", "exp", "iat", "nonce", "preferred_username", "name"],
        "code_challenge_methods_supported": ["S256"],
    })

@app.get("/idp/jwks")
def jwks():
    return jsonify({"keys": [JWK]})

@app.get("/idp/authorize")
def authorize():
    a = request.args
    cid, ruri = a.get("client_id", ""), a.get("redirect_uri", "")
    cl = CLIENTS.get(cid)
    if not cl or ruri != cl["redirect"]:
        log.warning("authorize: cliente o redirect_uri no válidos (client_id=%r)", cid)
        return pagina("Solicitud no válida", "<p>Cliente o dirección de retorno desconocidos.</p>", 400)
    def err(e): return no_cache(redirect(con_params(ruri, {"error": e, "state": a.get("state", "")})))
    if a.get("response_type") != "code":
        return err("unsupported_response_type")
    if "openid" not in a.get("scope", "").split():
        return err("invalid_scope")
    cc, ccm = a.get("code_challenge"), a.get("code_challenge_method", "plain")
    if cc and ccm != "S256":
        return err("invalid_request")
    rid = secrets.token_urlsafe(24)
    with LOCK:
        purge()
        PEND[rid] = {"cid": cid, "ruri": ruri, "state": a.get("state", ""), "nonce": a.get("nonce"),
                     "cc": cc, "exp": time.time() + REQ_TTL}
    q = {"response_type": "code", "client_id": CFG["AKKOMA_CLIENT_ID"], "redirect_uri": ISSUER + "/callback",
         "scope": "read", "state": rid}
    return no_cache(redirect(AKKOMA + "/oauth/authorize?" + urllib.parse.urlencode(q)))

@app.get("/idp/callback")
def callback():
    rid = request.args.get("state", "")
    with LOCK:
        p = PEND.pop(rid, None)
    if not p or p["exp"] < time.time():
        return pagina("Solicitud caducada", "<p>Vuelve a intentarlo desde tu aplicación.</p>", 400)
    def back(params):
        return no_cache(redirect(con_params(p["ruri"], {**params, "state": p["state"]})))
    code_akk = request.args.get("code")
    if request.args.get("error") or not code_akk:
        log.info("callback: Akkoma no autorizó (%s)", request.args.get("error", "sin code"))
        return back({"error": "access_denied"})
    acc, at = None, None
    try:
        r = requests.post(AKKOMA + "/oauth/token", timeout=HTTP_TIMEOUT, data={
            "grant_type": "authorization_code", "code": code_akk, "redirect_uri": ISSUER + "/callback",
            "client_id": CFG["AKKOMA_CLIENT_ID"], "client_secret": CFG["AKKOMA_CLIENT_SECRET"]})
        r.raise_for_status()
        at = r.json()["access_token"]
        v = requests.get(AKKOMA + "/api/v1/accounts/verify_credentials", timeout=HTTP_TIMEOUT,
                         headers={"Authorization": "Bearer " + at})
        v.raise_for_status()
        acc = v.json()
    except Exception as e:
        log.warning("callback: fallo al hablar con Akkoma (%s)", type(e).__name__)
        return back({"error": "server_error"})
    finally:
        if at:
            try:
                requests.post(AKKOMA + "/oauth/revoke", timeout=HTTP_TIMEOUT, data={
                    "token": at, "client_id": CFG["AKKOMA_CLIENT_ID"], "client_secret": CFG["AKKOMA_CLIENT_SECRET"]})
            except Exception as e:
                log.warning("callback: no se pudo revocar el token de Akkoma (%s)", type(e).__name__)
    user, acct = acc.get("username", ""), acc.get("acct", "")
    lp = user.lower()
    if "@" in acct or not lp or not LOCALPART.match(lp):
        log.info("callback: cuenta rechazada (no local o nombre no válido en Matrix): %r", acct)
        return back({"error": "access_denied"})
    code = secrets.token_urlsafe(32)
    with LOCK:
        CODES[code] = {"cid": p["cid"], "ruri": p["ruri"], "nonce": p["nonce"], "cc": p["cc"],
                       "sub": str(acc.get("id")), "pu": lp, "name": acc.get("display_name") or user,
                       "exp": time.time() + CODE_TTL}
    log.info("callback: inicio de sesión de '%s' para el cliente '%s'", lp, p["cid"])
    return back({"code": code})

def _cliente():
    h = request.headers.get("Authorization", "")
    if h.startswith("Basic "):
        try:
            cid, sec = base64.b64decode(h[6:]).decode().split(":", 1)
            return urllib.parse.unquote_plus(cid), urllib.parse.unquote_plus(sec)
        except Exception:
            return "", ""
    return request.form.get("client_id", ""), request.form.get("client_secret", "")

@app.post("/idp/token")
def token():
    cid, sec = _cliente()
    cl = CLIENTS.get(cid)
    if not cl or not hmac.compare_digest(sec.encode(), cl["secret"].encode()):
        log.warning("token: autenticación de cliente fallida (client_id=%r)", cid)
        return no_cache(jsonify(error="invalid_client")), 401
    f = request.form
    if f.get("grant_type") != "authorization_code":
        return no_cache(jsonify(error="unsupported_grant_type")), 400
    with LOCK:
        c = CODES.pop(f.get("code", ""), None)
    if not c or c["exp"] < time.time() or c["cid"] != cid or f.get("redirect_uri") != c["ruri"]:
        return no_cache(jsonify(error="invalid_grant")), 400
    if c["cc"]:
        ver = f.get("code_verifier", "")
        if not ver or not hmac.compare_digest(b64u(hashlib.sha256(ver.encode()).digest()), c["cc"]):
            return no_cache(jsonify(error="invalid_grant")), 400
    now = int(time.time())
    perfil = {"sub": c["sub"], "preferred_username": c["pu"], "name": c["name"]}
    claims = {"iss": ISSUER, "aud": cid, "iat": now, "exp": now + TOKEN_TTL, "auth_time": now, **perfil}
    if c["nonce"]:
        claims["nonce"] = c["nonce"]
    idt = jwt.encode(claims, PRIV, algorithm="ES256", headers={"kid": JWK["kid"]})
    at = secrets.token_urlsafe(32)
    with LOCK:
        TOKENS[at] = {"perfil": perfil, "exp": now + TOKEN_TTL}
    return no_cache(jsonify(access_token=at, token_type="Bearer", expires_in=TOKEN_TTL,
                            id_token=idt, scope="openid profile"))

@app.route("/idp/userinfo", methods=["GET", "POST"])
def userinfo():
    h = request.headers.get("Authorization", "")
    at = h[7:] if h.startswith("Bearer ") else ""
    with LOCK:
        t = TOKENS.get(at)
    if not t or t["exp"] < time.time():
        return no_cache(jsonify(error="invalid_token")), 401
    return no_cache(jsonify(t["perfil"]))

if TEST:
    @app.get("/idp/prueba/inicio")
    def prueba_inicio():
        ver, st, nonce = secrets.token_urlsafe(48), secrets.token_urlsafe(16), secrets.token_urlsafe(16)
        with LOCK:
            purge()
            PRUEBA[st] = {"ver": ver, "nonce": nonce, "exp": time.time() + REQ_TTL}
        q = {"response_type": "code", "client_id": "prueba", "redirect_uri": ISSUER + "/prueba/fin",
             "scope": "openid profile", "state": st, "nonce": nonce,
             "code_challenge": b64u(hashlib.sha256(ver.encode()).digest()), "code_challenge_method": "S256"}
        return no_cache(redirect(ISSUER + "/authorize?" + urllib.parse.urlencode(q)))

    @app.get("/idp/prueba/fin")
    def prueba_fin():
        st = request.args.get("state", "")
        with LOCK:
            p = PRUEBA.pop(st, None)
        if not p:
            return pagina("Prueba: estado desconocido", "<p>Empieza de nuevo en /idp/prueba/inicio</p>", 400)
        if request.args.get("error"):
            return pagina("Prueba: acceso denegado", f"<p>error = {html.escape(request.args['error'])}</p>", 403)
        with app.test_client() as tc:
            r = tc.post("/idp/token", data={"grant_type": "authorization_code", "code": request.args.get("code", ""),
                        "redirect_uri": ISSUER + "/prueba/fin", "client_id": "prueba",
                        "client_secret": CLIENTS["prueba"]["secret"], "code_verifier": p["ver"]})
            if r.status_code != 200:
                return pagina("Prueba: el canje del código falló", f"<p>HTTP {r.status_code}</p>", 500)
            tk = r.get_json()
            ui = tc.get("/idp/userinfo", headers={"Authorization": "Bearer " + tk["access_token"]}).get_json()
        try:
            c = jwt.decode(tk["id_token"], PRIV.public_key(), algorithms=["ES256"], audience="prueba", issuer=ISSUER)
            firma = "válida ✔"
        except Exception as e:
            c, firma = {}, f"NO válida ({type(e).__name__})"
        filas = "".join(f"<tr><td>{html.escape(k)}</td><td>{html.escape(str(v))}</td></tr>" for k, v in
                        [("preferred_username (será tu @usuario en Matrix)", c.get("preferred_username")),
                         ("name (nombre visible)", c.get("name")), ("sub (id de Akkoma)", c.get("sub")),
                         ("firma del id_token", firma), ("nonce coincide", c.get("nonce") == p["nonce"]),
                         ("userinfo coincide", ui.get("preferred_username") == c.get("preferred_username"))])
        return pagina("Prueba del puente OIDC: correcta", f"<table border=1 cellpadding=6>{filas}</table>"
                      "<p>No se mostró ningún token ni secreto.</p>")
