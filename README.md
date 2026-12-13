# Camaras360: Frigate local

Despliegue de prueba para una cámara V360 Pro de dos lentes. Frigate oficial
0.18.2, con vídeo original H.264, grabación continua y panel web autenticado.

## Estructura

- `frigate/`: clon del código oficial, fijado en `v0.18.2`.
- `compose.yaml`: despliegue con la imagen oficial precompilada.
- `.env`: dirección, credenciales y ruta de almacenamiento locales, fuera de Git.
- `.env.example`: ejemplo sin contraseña real.
- `config.example.yml`: configuración inicial reproducible.
- `config/config.yml`: configuración activa editable, fuera de Git.
- `config/`: también contiene la base de datos y el estado de Frigate.
- `ptz_bridge/`: puente ONVIF a PPCS local para las flechas de movimiento.
- Servicio `a9-server`: servidor local para cámaras A9/V720 conectadas por protocolo Naxclow.
- `config/a9/`: configuración persistente del servidor A9.
- `config/ptz.json`: contraseña interna del dispositivo para PTZ, fuera de Git.
- `diagnostics/`: registros y capturas locales de las pruebas, fuera de Git.
- `/home/aha/Downloads/camaras360`: grabaciones, miniaturas y exportaciones.

## Preparación en esta PC (Ubuntu)

Docker Engine, Compose v2 y FFmpeg están instalados mediante los paquetes de Ubuntu.
Los comandos se ejecutan desde la carpeta raíz `camaras360`, no desde `frigate/`.

Para reproducir la instalación en otro equipo:

1. Instalar Docker Engine y Docker Compose v2.
2. Copiar `.env.example` a `.env` y ajustar credenciales y almacenamiento.
3. Crear `config/` y la carpeta de almacenamiento indicada en `.env`.
4. Copiar `config.example.yml` a `config/config.yml`.
5. Copiar el archivo privado `config/ptz.json` de esta instalación, ajustar la IP
   o importar los parámetros de un QR propio según [PTZ.md](PTZ.md).
6. Ejecutar `sudo docker compose up -d --build`.

El clon de código no es necesario para ejecutar la imagen. Se conserva para
consultar y desarrollar sobre la misma versión, sin compilar toda la aplicación.

## Uso

```bash
sudo docker compose up -d
sudo docker compose ps
sudo docker compose logs --tail=100 frigate
sudo docker compose restart frigate
sudo docker compose down
```

Abrir `https://localhost:8971`. Frigate usa inicialmente un certificado
autofirmado. El usuario inicial es `admin`; la contraseña generada aparece en los
logs del primer arranque. Cambiarla desde el panel. Las credenciales de Frigate
son independientes de las credenciales RTSP de la cámara.

Para acceder desde otro dispositivo de la misma red, sustituir `localhost` por
la IP de esta PC. Los puertos internos 5000, 1984 y RTSP 8554 no están publicados.

En esta PC la cámara responde actualmente en `192.168.1.6`; `.env` y
`config/ptz.json` ya usan esa dirección. Conviene reservarla en el router para
evitar que cambie en futuros reinicios.

En la vista en directo aparecen `puerta_lente_1` y `puerta_lente_2`.
La opción `Fluido` usa 640x360 para reducir ancho de banda y carga del navegador;
`Full HD` usa 1920x1080. La grabación siempre usa Full HD a la velocidad original
de la cámara, aproximadamente 12,5 FPS. El vídeo no se recodifica; solo el audio
G.711 se convierte a AAC para las grabaciones MP4.

La detección de objetos, el análisis de movimiento y Birdseye están desactivados.
El rol `detect` se conserva en los flujos secundarios para imágenes de estado y
funciones internas, con procesamiento limitado a 1 FPS; no limita los FPS grabados.

## Retención de prueba

Se conservan **6 horas** de grabación continua (`record.continuous.days: 0.25`).
Las grabaciones más antiguas se eliminan automáticamente; las exportaciones no.
No es un límite estricto de GB. Para revisar espacio real:

```bash
df -h /home/aha/Downloads/camaras360
sudo docker exec camaras360-frigate df -h /media/frigate
```

Los segmentos están bajo `recordings/`, organizados con nombres en UTC.
Revisar y exportar desde Historial en la interfaz, sin borrar manualmente los
segmentos que administra Frigate. Al detener el contenedor se detiene la grabación.
Para una prueba prolongada, mantener el equipo encendido y sin suspensión.

## Cambios y migración

- Dirección o contraseña: editar `.env` y ejecutar `sudo docker compose up -d --force-recreate`.
- Retención o cámaras: editar `config/config.yml` y reiniciar Frigate.
- Contraseñas con caracteres reservados de URL: codificarlos para su uso en RTSP.
- Disco externo: detener el servicio, montar el disco, copiar el almacenamiento
  si se desea conservar el historial y actualizar `FRIGATE_STORAGE_PATH` en `.env`.
- Otro equipo: copiar `config/` con Frigate detenido y el almacenamiento, ajustar
  `.env` y arrancar la misma versión. Verificar la arquitectura de la imagen.

El montaje usa `create_host_path: false` para detectar rutas inexistentes. Para
un disco externo también hay que comprobar que el disco esté realmente montado:
la existencia de la carpeta por sí sola no garantiza que lo esté.

El control PTZ está integrado en la vista individual de `puerta_lente_1` mediante
un puente ONVIF a PPCS en Docker. Habilitar la cámara desde el panel si está
apagada y abrir sus controles PTZ. El puente se comunica directamente con la
cámara por la LAN y no necesita el teléfono para funcionar. Documentación y
resultados de pruebas en [PTZ.md](PTZ.md).

La mini A9/V720 se ha añadido como `v720_a9`, con UID `0800e40B3E88`, y un
servidor local que puede presentar su vídeo como RTSP. **La entrada está pausada
hasta que la cámara se registre en el servidor local**. Para hacerlo, la red debe
redirigir `v720.naxclow.com` y los subdominios `*.naxclow.com` al host `192.168.1.8`
mediante una regla DNS del router/AdGuard y luego reiniciar o reconectar la A9.
Por ahora no se ha modificado el DNS del router. El panel local del servidor A9
está limitado a esta PC en `http://localhost:8557`.

## Verificación inicial realizada

- Contenedor saludable con versión `0.18.2-cfa08c5`.
- Inicio de sesión HTTPS y consulta autenticada de configuración correctos.
- Imágenes actuales JPEG disponibles para ambas lentes.
- Segmentos MP4 de ambas lentes verificados con FFprobe: H.264 1920x1080 a
  12,5 FPS y audio AAC.
- Decodificación completa de un segmento por lente con FFmpeg, sin errores.
- Primeros cuatro segmentos por lente registrados en la base de datos, sin
  huecos superiores a un segundo entre segmentos. Es una comprobación inicial,
  no una garantía de continuidad futura.
- Tras reconectar la cámara y reconstruir con los últimos cambios locales:
  perfiles RTSP recuperados, ambas lentes habilitadas y grabando, últimos
  segmentos reproducibles por FFmpeg y control ONVIF/PPCS verificado en las
  cuatro direcciones. Los servicios Docker aparecen saludables. La métrica de
  calidad estuvo en `fair` durante la primera hora debido a reconexiones y cortes
  ocurridos al reconectar el dispositivo; los segmentos recientes siguen llegando.

## Fuentes

- https://github.com/blakeblackshear/frigate/tree/v0.18.2
- https://docs.frigate.video/frigate/installation/
- https://docs.frigate.video/configuration/record/
