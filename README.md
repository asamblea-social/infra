# asamblea.social — infraestructura

**asamblea.social es un proyecto de código abierto.** Somos una plataforma de comunicación
para la organización social, construida con software libre y federado, y por eso publicamos
nuestro software: la configuración del servidor y el código que hemos escrito o modificado
están aquí para que cualquier colectivo pueda revisarlo, aprender de él, reutilizarlo y
mejorarlo. Creemos en la propiedad comunitaria de las herramientas que usamos.

## Qué se publica y qué NUNCA se publica
- **Sí:** configuración de servicios, unidades de systemd, código propio (puentes de
  autenticación, autenticador de Mumble, scripts de respaldo) y parches a proyectos libres.
- **Nunca:** contraseñas, tokens, llaves privadas ni datos de las personas usuarias. Los
  archivos con secretos se publican como `*.ejemplo`, con `<RELLENAR>` en lugar de los valores.
  Antes de cada publicación se audita el contenido contra los secretos reales del servidor.

## Servicios
| Servicio | Dirección | Qué es |
|---|---|---|
| Akkoma | asamblea.social | Red social federada (Fediverso) |
| Voz | voz.asamblea.social | Sala de voz: entras con tu cuenta de Akkoma, sin otra contraseña |
| Mumble | mumble.asamblea.social | Cliente web de Mumble (autenticación con cuentas de Akkoma) |
| Pad | pad.asamblea.social | Etherpad: documentos colaborativos |
| Matrix | m.asamblea.social | Chat cifrado (Continuwuity): entras con tu cuenta de Akkoma |

## Piezas propias
- `mumble-auth/` — autenticador de Mumble contra Akkoma y puente OAuth → boleto para la sala de voz.
- `matrix-idp/` — puente OpenID Connect: convierte el OAuth2 de Akkoma en OIDC para Matrix.
- `voz-web/` — parche de mumble-web para la entrada sin contraseña.
- `akkoma/backup.sh` — respaldo nocturno **cifrado con age** (en el servidor solo vive la llave
  pública) y `akkoma/respaldo-publicar.sh` (historial de respaldo de un solo commit).

## Seguridad
- lighttpd delante de todo; cada servicio escucha solo en 127.0.0.1.
- fail2ban contra registros y accesos abusivos; registro con aprobación manual.
- Respaldos cifrados y verificados cada noche.

## Licencia
Salvo indicación en contrario, el código propio de este repositorio se publica bajo la licencia
**GPL-3.0** (ver `LICENSE`). Los proyectos de terceros conservan sus propias licencias.
