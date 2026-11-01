# matrix-idp — puente OpenID Connect: Akkoma → Matrix

Akkoma habla OAuth2 pero no es un proveedor OpenID Connect. Continuwuity (Matrix) puede delegar
el inicio de sesión en un proveedor OIDC. Este puente pequeño (Flask + PyJWT) traduce uno al otro,
para que **quien tiene cuenta en Akkoma entre a Matrix con esa misma cuenta**.

## Flujo
1. Continuwuity → `/idp/authorize` (valida client_id y redirect_uri exacta; guarda state, nonce y PKCE).
2. Redirige a Akkoma `/oauth/authorize` (app registrada; puede marcarse `trusted` en la tabla `apps`).
3. `/idp/callback`: canjea el código, `verify_credentials`, **rechaza cuentas no locales y nombres no
   válidos en Matrix**, **revoca siempre el token de Akkoma** y emite un código propio (un uso, 60 s).
4. Continuwuity → `/idp/token` (cliente autenticado en tiempo constante, PKCE) → `id_token` ES256 con
   `sub` (id de Akkoma), `preferred_username` (nickname en minúsculas) y `name`.
5. `/idp/userinfo`, `/idp/jwks`, `/idp/.well-known/openid-configuration`.

Las reglas de cuenta (activa, confirmada, aprobada) las aplica Akkoma: no emite tokens a cuentas que no
las cumplen. Nunca se registran códigos, tokens ni secretos.

## Instalación (resumen)
- Usuario de sistema `matrix-idp`; `idp.py` en `/opt/matrix-idp`; unidad `systemd/matrix-idp.service`
  (gunicorn en 127.0.0.1:8092, 1 worker con hilos: el estado vive en memoria).
- `/etc/matrix-idp/idp.conf` (desde `idp.conf.ejemplo`) y `firma.pem` (EC P-256), `root:matrix-idp 640`.
- lighttpd: ruta `^/idp/` → 127.0.0.1:8092 (ver `lighttpd/conf-available/43-matrix.conf`).
- Continuwuity: sección `[global.oauth.oidc]` (ver `matrix/conduwuit.toml.ejemplo`), con
  `prompt_for_localpart = false` para que el @usuario salga siempre de Akkoma.
- `TEST_CLIENT_ENABLED=1` activa una página de prueba en `/idp/prueba/inicio`; apagarla en producción.
