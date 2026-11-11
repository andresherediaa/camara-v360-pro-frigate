# Diagnóstico PTZ de la cámara V360 Pro

## Resultado actual: integrado y verificado

La cámara no ofrece ONVIF, pero ya funciona un puente local propio:

```text
Frigate: puerta_lente_1 / flechas PTZ
  -> ONVIF sobre la red interna de Docker
  -> servicio ptz-bridge / contenedor camaras360-ptz
  -> PPCS por UDP en la LAN
  -> motor de la cámara, canal 0
```

El puente está escrito con la biblioteca estándar de Python. Su ejecución no
necesita Android, ADB, el APK, la biblioteca PPCS del fabricante ni una llamada a
sus servidores. La contraseña interna se obtuvo inicialmente del QR de compartir
de la propia cámara, usando la configuración de cifrado de su APK instalado.
Esa contraseña es distinta de la de RTSP y se guarda en `config/ptz.json`.

Verificaciones realizadas:

- Autenticación PPCS aceptada con la credencial del QR.
- Giro breve a la izquierda y detener; imágenes RTSP antes/después con cambio
  visible de encuadre, guardadas bajo `diagnostics/`.
- Cliente ONVIF real instalado dentro de Frigate: perfiles, capacidades,
  `ContinuousMove` y `Stop` aceptados.
- API de Frigate `/api/puerta_lente_1/ptz/info`: `features: ["pt"]`.
- WebSocket de Frigate, igual que el panel: `MOVE_LEFT`, `MOVE_RIGHT`, `MOVE_UP`,
  `MOVE_DOWN`, cada uno seguido por `STOP`; confirmaciones PPCS en los logs.
- Tras desconectarse el teléfono de ADB, reinicio del puente, autenticación de
  una sesión nueva y movimiento ONVIF con parada confirmados. No se comprobó
  en esta prueba el estado de la aplicación en el teléfono por Wi-Fi.
- Seis pruebas automatizadas de protocolo, fragmentación/reordenamiento,
  traducción ONVIF, validación de entrada y parada por temporizador.

Las cámaras estaban deshabilitadas desde el panel antes de las pruebas. La
verificación habilitó temporalmente la lente 1 sin grabación y después restauró
los interruptores anteriores. Para usar vídeo y PTZ en el panel, habilitar la
cámara `puerta_lente_1`. La grabación sigue las opciones que tenga activadas.

## Uso desde Frigate

1. Abrir `https://localhost:8971` y habilitar `puerta_lente_1` si está apagada.
2. Abrir su vista individual.
3. Abrir el control PTZ y usar las flechas. Soltar el botón envía `STOP`.

El control está asociado únicamente a la lente 1, con el canal de motor `0`
probado. La relación entre otros canales y motores de variantes multilente no
está verificada. No se anuncian zoom óptico, posiciones predefinidas, posición
absoluta ni seguimiento automático. El estado MOVING/IDLE se estima desde la
orden local, no desde un sensor de posición física.

Cada orden tiene una parada automática a los dos segundos si no llega `STOP`.
Para desplazamientos mayores, soltar y volver a pulsar. No se proporciona una
garantía de parada ante pérdida física de comunicación con la cámara.

## Despliegue y configuración privada

`compose.yaml` construye el servicio `ptz-bridge`; sus archivos están en
`ptz_bridge/`. `config/ptz.json` tiene permisos 600 y queda fuera de Git:

```json
{
  "host": "192.168.1.9",
  "password": "CONTRASENA_INTERNA_DEL_DISPOSITIVO",
  "user_id": 0,
  "channels": [0],
  "max_move_seconds": 2.0
}
```

El usuario del contenedor por defecto es `1000:1000`, el de esta PC. Para otro
usuario, definir `PTZ_UID` y `PTZ_GID` en `.env` para que pueda leer ese archivo.
No se publica el puerto HTTP ONVIF 8000 en el host; solo es accesible desde la
red de Docker. El puente no implementa autenticación ONVIF propia.

### Docker Desktop en Windows

Docker Desktop no conserva necesariamente el puerto UDP de salida que PPCS usa
para recibir la respuesta de descubrimiento de la cámara. En ese entorno, detener
el servicio `ptz-bridge`, ejecutar `tools/start_ptz_bridge_windows.ps1` y usar
`host: host.docker.internal` en el bloque ONVIF de Frigate. El lanzador restringe
las solicitudes al origen local usado por Docker Desktop; no se deben publicar
los puertos 8000 ni 33210 en el router.

Se publica UDP **33210**, que también se usa como puerto local del cliente PPCS.
Esto permite recibir las respuestas de descubrimiento desde el puerto dinámico
de la cámara atravesando el NAT de Docker. No se necesita `network_mode: host`.
Para desplegar varias instancias simultáneas habría que parametrizar puertos y
perfiles; esta implementación se ha probado con una cámara física.

```bash
sudo docker compose up -d --build ptz-bridge
sudo docker compose restart frigate
sudo docker compose logs --tail=100 ptz-bridge
python3 -m unittest discover -s tests -v
```

Para migrar, copiar de forma privada `config/ptz.json` junto con el resto de la
configuración, actualizar la IP y construir el puente en el equipo destino.

## Logs y herramientas

- `tools/capture_phone.py --seconds 180`: guarda logcat solo del proceso V360 Pro
  y una captura inicial en un subdirectorio fechado de `diagnostics/`.
- `tools/save_ptz_logs.py`: guarda logs del puente y su estado de salud.
- `tools/check_ptz.py`: comprueba autenticación y consulta capacidades; este
  firmware no responde a la consulta opcional `0x1010`, pero sí acepta PTZ.
- `tools/check_ptz.py --move left --seconds 0.3 --snapshots`: prueba física con
  parada explícita e imágenes de antes/después. Solo usar con la cámara a la vista.
- `tools/verify_frigate_ptz.py`: verificación dentro del contenedor de Frigate;
  `--move` añade los cuatro comandos por WebSocket. Restaura interruptores.
- `tools/decode_share_qr.py`: extrae los parámetros del QR de esta cámara usando
  su APK. Es una herramienta de análisis; sus dependencias no son necesarias
  para ejecutar el puente.
- `tools/import_ptz_credentials.py`: importa un QR ya decodificado sin imprimir
  contraseñas ni sobrescribir la configuración privada existente.

Los logs del puente muestran operaciones, dirección, canal, secuencias y
confirmaciones; nunca contienen el cuerpo de autenticación ni su contraseña.
Los logs del teléfono y el QR decodificado son privados y están excluidos de Git.

Reproducción de la importación, con un QR de compartir propio y visible:

```bash
uv run --with androguard --with cryptography --with Pillow --with zxing-cpp \
  python tools/decode_share_qr.py /ruta/base.apk /ruta/captura-qr.png
python3 tools/import_ptz_credentials.py diagnostics/share-decoded.json --host 192.168.1.9
```

El archivo de parámetros se guarda localmente. No se envía el QR a un servicio
externo ni se distribuyen claves del APK en el código de este proyecto.

## Comprobaciones iniciales de investigación

- Cámara accesible en `192.168.1.9`.
- Frigate continúa saludable durante el diagnóstico. En la comprobación final,
  ambas cámaras lógicas tienen `enabled: false` en el estado de ejecución, aunque
  están habilitadas en el archivo. La última grabación es de aproximadamente las
  00:14 UTC. Esto indica una desactivación en tiempo de ejecución; no se reactivó
  automáticamente porque puede ser una decisión del usuario desde el panel.
- Teléfono Xiaomi conectado por USB con ADB autorizado.
- V360 Pro: paquete `com.dayunlinks.cloudbirds`, versión `7.2.3`.
- Vista de ambas lentes y panel direccional PTZ visibles en la aplicación.
- Descubrimiento ONVIF mediante WS-Discovery: sin respuesta de la cámara.
- UDP 3702: cerrado en la comprobación realizada.
- Barrido de puertos TCP: 23, 843, 1300, 8554 y 8699 abiertos.
- Consultas HTTP a `/onvif/device_service` sobre 843, 1300 y 8699:
  sin una respuesta HTTP que permita identificar un servicio ONVIF.
- La app registra una sesión PPCS con destino a la IP local de la cámara.
- `aiopppp` 0.2.3 descubre el dispositivo por UDP 32108 sin cifrado de transporte.
  Su protocolo binario de aplicación predeterminado no debe confundirse con el
  de esta cámara: solo se aprovechó su descubrimiento para el diagnóstico.
- Prueba con encabezados reconstruidos a partir de las clases de la app:
  handshake PPCS y respuesta de autenticación recibidos correctamente.
- La primera respuesta de login, usando la contraseña RTSP, contenía código `1`
  (`LOGIN_WRONG_PWD`). Con la contraseña propia del QR se obtuvo código `0`.
- Los movimientos manuales solicitados al usuario no produjeron entradas PTZ
  útiles en logcat para completar el diagnóstico de la sesión.

Estas comprobaciones describen el estado observado, no demuestran que ninguna
variante de firmware del mismo nombre comercial pueda ofrecer ONVIF.

## Protocolo identificado en la app

Clases relevantes:

- `ppcs.sdk.P2pSDK`
- `ppcs.sdk.connect.channel.CmdChannel`
- `ppcs.sdk.cmd.CMD.IOCTRL_LOGIN`
- `ppcs.sdk.cmd.CMD.IOTYPE_USER_IPCAM_PTZ_COMMAND`
- Biblioteca nativa `libPPCS_API.so`

El encabezado de aplicación tiene 24 bytes: seis enteros little-endian.
El identificador de encabezado es `1987479688`; siguen longitud del cuerpo,
tipo de comando y campos reservados. El transporte PPCS usa paquetes de datos
con canal, número de secuencia y confirmaciones.

La aplicación define:

| Función | Valor |
| --- | --- |
| Login de dispositivo | `0x0010` |
| Comando PTZ | `0x1001` |
| Detener | `0` |
| Arriba | `1` |
| Abajo | `2` |
| Izquierda | `3` |
| Derecha | `6` |

El cuerpo PTZ tiene 8 bytes: dirección, valor fijo `8`, tres bytes reservados,
velocidad, canal y otro reservado. Se probaron velocidad `0` y canal `0`.
La selección de otros canales no está verificada. Estos números no son comandos
ONVIF ni se pueden enviar directamente por RTSP.

## Referencias

- Frigate PTZ: https://docs.frigate.video/configuration/cameras/
- Biblioteca de referencia PPPP: https://github.com/devbis/aiopppp
- V360 Pro con control PTZ y obtención de parámetros por compartir:
  https://github.com/juaanhb/camviewer
- Formatos de comandos PPCS y PTZ contrastados con:
  https://github.com/GainSec/Super-Awesome-AI-Driver
- Obtención automática de contraseña interna y alternativa sin teléfono:
  https://github.com/yungzzi/v360-web

Los dos primeros proyectos específicos usan un puente Android; `v360-web`
documenta una alternativa con emulación ARM64 y bibliotecas privadas del SDK.
Nuestro transporte probado utiliza directamente UDP local, sin esas dependencias.

El APK original y los repositorios consultados están temporalmente en
`/tmp/opencode/`. Los logs persistentes y las capturas están en `diagnostics/`,
fuera de Git. No se incorporaron APK, capturas, identificadores de dispositivo
ni contraseñas a los archivos versionables del proyecto.
