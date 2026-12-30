# Bot de crecidas: Gualeguaychú y Boca

- **Ver el panel:** https://hotelguayra.github.io/botrio/ (o doble clic en `Abrir panel.bat`). Se recarga solo cada 15 minutos.
- **Automático:** corre en GitHub Actions cada 15 minutos (lo dispara la tarea "Panel botrio" de cron-job.org), aunque la PC esté apagada.
  Los pronósticos de Open-Meteo se reusan hasta 50 minutos (`REUSAR` en `bot.py`) para no pasar su límite diario. El historial está en la rama `datos`.
- **Actualizar ahora:** en GitHub, Actions > Panel de crecidas > Run workflow.
- **Tarea de Windows:** desactivada el 22/12/2026. Para volver a usar la PC: `Enable-ScheduledTask "Bot Rio Gualeguaychu"`.
  Prefectura no responde fuera de Argentina: ahí las alturas de Concordia, Concepción y la Boca salen del INA (una por día)
  y los niveles de alerta son los fijos de `NIVELES_PNA`, en `bot.py`.

## Avisos por Telegram
1. En Telegram, abrir @BotFather, mandar `/newbot` y seguir los pasos. Entrega un token.
2. Buscar el bot nuevo y mandarle "hola".
3. Abrir en el navegador `https://api.telegram.org/botTOKEN/getUpdates` y copiar el número de `"chat":{"id":...}`.
4. Crear en esta carpeta `telegram.json`: `{"token": "EL_TOKEN", "chat_id": "EL_NUMERO"}`. No compartir ese archivo.

Manda un resumen por día (después de las 8 h) y un aviso cada vez que cambia el nivel.

## Niveles de vigilancia (criterio propio, no oficial)
- **Rojo:** la ciudad o la Boca ya llegaron al nivel de alerta de Prefectura.
- **Naranja:** la predicción central llega al alerta, coinciden cuenca y Uruguay en naranja, o hay agua en la cuenca
  con el Uruguay alto **y** sudestada (el agua no puede bajar al Uruguay: es la combinación de las mayores crecientes).
- **Amarillo:** el escenario alto llega al alerta, uno de los dos semáforos está en naranja, ambos en amarillo,
  o hay agua en la cuenca con el Uruguay alto o con sudestada.

"Uruguay alto": Boca a menos de 0,50 m del alerta (medida o prevista) o Concepción del Uruguay sobre `concepcion_alto` (4 m).

Los umbrales de caudal y lluvia se cambian en `config.json`.

## Predicción
Regresión entrenada con datos desde 2000 (INA, Prefectura, ERA5 y GloFAS), un modelo por lugar y por día.
Los coeficientes están en `modelo/modelo.json`. `modelo/entrenar.py` documenta cómo se hizo; para volver a correrlo
se corre desde `modelo/datos_entrenamiento`, donde están los datos históricos. El historial de alturas, lluvias y predicciones se guarda en `datos/historial.sqlite`.

Para 5 a 7 días se suma un ajuste por la altura de Paso de los Libres del día anterior (`modelo/libres.json`, hecho con
`modelo/entrenar_libres.py`). Si falta ese dato, no se ajusta. Orden para rehacer todo: `entrenar.py`, `validar_aprendizaje.py`, `entrenar_libres.py`.

**Reflejo del Uruguay:** Concepción es cerca de la mitad de Concordia (1 día después) y Gualeguaychú cerca de un cuarto (2 días después).
Con Concordia en 9,5 a 10,5 m, la mediana desde 2000 es 4,89 m y 2,68 m. El caudal propio del Gualeguaychú se suma a eso.

**Control de saltos imposibles:** se aparta la altura que cambia más que `SALTO_MAX` (en `bot.py`) y que la lectura siguiente no confirma.
Si es la última, queda en espera. Las apartadas de los últimos 10 días se ven en el panel, en "Alturas".

**Medidores aguas arriba (`modelo/entrenar_medidores.py`):** la ciudad a 4-7 días usa además la altura medida del Gualeguaychú en
la Ruta 39 y la Ruta 130 (INA, desde 2001). En la prueba con años no vistos, con río alto el error bajó de 0,50 a 0,46 m a 4 días y de
0,50 a 0,45 m a 5 días; a 7 días, apenas (0,54 a 0,52). A 1-3 días y en la Boca no hubo mejora clara y no se usa. Si falta alguno,
vuelve al modelo de siempre. La Ruta 14 solo se muestra. Se corre después de `entrenar_libres.py`.

## Aprendizaje diario (`aprender.py`)
- Compara cada predicción con el máximo medido ese día y corrige las siguientes con el error medio reciente, por lugar y por
  días de anticipación. Cerca del alerta (a menos de 1 m) la corrección nunca baja la predicción.
- Simulado día por día sobre 26 años: a 3 días, el error medio de la ciudad bajó de 0,276 a 0,266 m y el de la Boca de 0,247 a 0,238 m,
  sin perder detección de crecidas. Se repite con `modelo/validar_aprendizaje.py`.
- Guarda lluvia, viento, caudal y descarga de Salto Grande para explicar cada error. No reajusta solo el peso de cada factor:
  en la simulación eso empeoraba las crecidas. Sumar la descarga de Salto Grande tampoco mejoró (ya está la altura de Concordia).
- Aprende solo la versión online, con el historial unificado (el de la PC se sumó el 22/12/2026).

## Aciertos del bot (`aprender.aciertos`)
- En **Más**, con selector de ciudad o Boca: compara la última predicción de cada día, ya corregida, con el máximo medido. Separa 1 a 3 días, 4 a 7 días y río
  alto (desde 1 m por debajo del alerta). Para confiar pide 21 días comparados, 8 de cada 10 dentro del rango y no errar siempre para el mismo lado.
- Guarda desde el 22/12/2026 el primer pronóstico de lluvia de cada día por estación (tabla `lluvia_prevista`), en días de 9 a 9 h como mide
  Hidráulica, y lo compara con lo que cayó. Es un registro: todavía no corrige la predicción.

## Diario del bot (`diario.py`)
- **Con qué predijo:** la tabla `entradas` guarda dos fotos por día (la primera desde las 9 h y la última) con lluvia, viento y caudal de cada
  pronóstico, alturas usadas, corrección, fuentes caídas y versión del modelo.
- **Qué pasó:** la tabla `diario` anota cada día terminado: máximo, errores de 1 a 7 días antes, causa probable, pronóstico más acertado, lluvia,
  eventos y fallas. Los últimos 4 días se rehacen porque la lluvia medida llega tarde. Se ve en **Más**, "Qué aprendió".
- **Mejoras en prueba** (tabla `pruebas`): dar más peso al pronóstico que acierta, corregir la lluvia prevista y ajustar el ancho del rango (8 de
  cada 10 adentro). Se calculan sin mostrarse. Cada una pasa a usarse sola con 30 días comparados, si acierta más y no empeora con río
  alto, y vuelve atrás sola si empeora. A menos de 1 m del alerta, además, pide 5 días comparados con río alto y nunca baja la predicción.
- Si el diario falla, la predicción sale igual.

## Reentrenar el modelo (`modelo/reentrenar.py`)
- **Informe:** el 3 de cada mes GitHub compara el modelo en uso con los candidatos. El resultado queda en Issues y en el panel de control. No cambia
  nada solo. Después de una crecida conviene pedirlo desde el panel de control.
- **Aprobar o volver atrás:** desde el panel de control. Al aprobar repite la comparación y cambia el modelo solo si sigue conviniendo. El
  anterior queda en `modelo/anterior`. También se puede desde Actions > Informe de reentrenamiento, con `aplicar` o `volver`.
- **Cuándo recomienda cambiar:** si mejora 2% o más en algo y no empeora más de 1% en nada (todos los días, río alto, y con pronósticos reales).
- **Datos:** `actualizar_datos.py` suma lo anotado por el bot desde el 13/12/2026 (`nuevos.json`). `bajar_pronosticos.py` trae lo que se pronosticaba
  1 a 7 días antes, desde 2024 (`pronosticos.json`); no hay archivo del caudal previsto, así que ahí se usa el ocurrido.
- **Probado el 24/12/2026 para el río alto:** dar más peso a esos días baja el error con río alto 3 a 7%, pero sube el general 5 a 16% y da más avisos
  de más. Sumar variables de caudal, suelo y lluvia no mejoró, y una segunda etapa solo para río alto detectaba menos crecidas.

## Panel de control (`web/control.html`)
- **Dirección:** https://hotelguayra.github.io/botrio/control.html, o el botón Control del panel. Lo que muestra sale de `estado.json`.
- **Qué se puede hacer:** actualizar, pedir un informe, aprobar un modelo, volver al anterior y apagar o prender cada mejora en prueba.
- **Quién puede:** la página es pública, pero los botones piden una clave de GitHub (fine-grained, solo botrio, permiso Actions). Queda guardada
  solo en el navegador donde se cargó y dura un año. Para anularla: GitHub > Settings > Developer settings > Fine-grained tokens.
- **No agregar scripts de otros sitios al panel:** podrían leer esa clave. Por eso Windguru va como página incrustada.
- **Avisos (`diario.avisar`):** modelo para aprobar, cambio de modelo, mejora que se empieza o deja de usar, 21 días comparados y fuentes
  caídas todo un día. Los de aprendizaje llegan también como notificación (`control.py`). No avisa crecidas.
- **Notificaciones:** la clave privada es el secreto `VAPID_PRIVADA` y la pública está en `config.json`. Si se cambian, hay que volver a activarlas
  en cada dispositivo. Los dispositivos se guardan cifrados en la rama `datos` (10 como máximo).

## Copias del historial (`respaldo.py`)
- Si no se puede leer la rama `datos`, la corrida se frena. Antes de subir se controla que el historial no esté dañado ni haya perdido registros.
- La rama `respaldo` tiene una copia por día (30) y una por mes (todas).
- **Recuperar una copia:** bajar el `.sqlite.gz` de la rama `respaldo`, descomprimirlo y subirlo a la rama `datos` como `historial.sqlite`.

## Los dos medidores (`unir_alturas` en `bot.py`, `escala` en `aprender.py`)
- En la ciudad y la Boca manda la Municipalidad (cada hora): es lo que se muestra, lo que se compara y la escala de la predicción.
  Prefectura o el INA solo cubren los días sin lecturas municipales. La tabla `lecturas` guarda cada fuente por separado.
- El modelo se entrenó con Prefectura, casi siempre con una lectura por día. Por eso el bot mide, con los últimos 30 días, cuánto más
  marca la Municipalidad a la misma hora (mediana, desde 3 pares) y cuánto supera el máximo del día al promedio (desde 3 días).
  Lo primero se resta al entrar al modelo; las dos cosas se suman al salir.
- Los niveles de alerta son los de Prefectura, sin convertir: en la Boca el aviso llega un poco antes.
- Un día se compara con la predicción solo si tiene 12 lecturas o más.

## Avisos oficiales
- **SMN:** alertas y avisos a muy corto plazo que alcanzan a la ciudad o a la cuenca. Se muestran aparte y no cambian la vigilancia del bot.
  Al 23/12/2026 el SMN publica las horas en UTC rotuladas como argentinas; `leer_smn` lo detecta por el fin de cada período y las corrige.
- **Salto Grande:** comunicado diario (PDF) con el caudal que piensa largar y el máximo de Concordia. Si ese máximo llega al alerta, el semáforo
  del Uruguay pasa a naranja. Se informa como motivo; no entra en el cálculo de la altura.

## Suelo y tiempos entre puertos (`modelo/medir_suelo.py`, `modelo/tiempos.py`)
- Guarda cada día la humedad del suelo de las dos cuencas (Open-Meteo) y la muestra al explicar cada error.
- Con suelo mojado (tercio más húmedo desde 2000) y 40 mm o más previstos, amplía el rango de la ciudad de 2 a 7 días. Probado en
  años no usados para calcularlo: el rango acertaba cerca de 2 de cada 3 veces y pasó a casi 8 de cada 10. A 1 día no mejoró y en la Boca fue dispar.
- No corrige la altura con la humedad: se probó y empeoraba con el río alto.
- Guarda cuántos días tarda cada pico en pasar de un puerto al siguiente. Es informativo: no entra en la predicción.

## Qué muestra el panel
Tiene tres pantallas, iguales en PC y celular (en el celular, con los botones de abajo):
- **Ahora:** solo datos medidos, con la hora de cada lectura: alturas, lluvia caída y viento del aeropuerto de Gualeguaychú (METAR SAAG).
  Lo único previsto es el aviso de arriba y el viento de los próximos días en la Boca, marcados "Previsto" y con borde punteado.
- **Predicción:** alturas, lluvia, caudal, viento y sudestada de los próximos días.
- **Más:** cuatro partes con índice: lo que dijo y lo que fue, si se puede confiar, el agua que viene, y colores y fuentes.
  Rosa: el bot predijo más bajo; azul: más alto; gris: casi justo (5 cm o menos). "La creciente y lo que proyecta" compara lo medido
  con la proyección completa de un día anterior a elección (últimos 35 días, `aprender.previstas`).

- **Alturas de la ciudad y la Boca:** lectura horaria de la Municipalidad (gualeguaychu.gov.ar/alturadelrio, Puerto Local
  y Puerto Boca, últimos 3 días). Prefectura aporta el historial más largo, los niveles de alerta y evacuación y los puertos
  del río Uruguay (Concordia, Concepción). Si a algún puerto le faltan hasta 6 días de lecturas, se completan
  interpolando, y el panel lo avisa.
- **Lluvia en la cuenca del río Uruguay:** 59 subcuencas del INA, desde los ríos Pelotas y Canoas (Santa Catarina)
  hasta la desembocadura. Lo medido es lluvia de estaciones interpolada (llega con 1 o 2 días de demora); lo previsto, GFS.
  Las subcuencas y sus series están en `modelo/cuenca_uruguay.json`.
- **Vientos:** viento hora por hora en la Boca y en el Río de la Plata (GFS, ECMWF e ICON), mapa de viento de la región
  y el cuadro oficial de Windguru del spot 70821 (Boca), que se carga en el navegador.
- **Sudestada:** se busca en el Río de la Plata (30 km/h) y en la Boca (17 km/h, `sudestada_boca_kmh`), 12 horas seguidas.

En el celular cada pantalla se divide en pestañas fijas arriba (`SUB` en `plantilla.html`) y las tablas largas van plegadas. En PC se ve todo seguido.

## Gráficos con rango elegible
- **Alturas medidas:** 24 h, 3, 7 y 30 días o 1 año, con la escala hasta el alerta o acercada. Muestra cambio, mínimo y máximo del período y una tabla.
  `historia` (en `bot.py`) manda todas las lecturas de los últimos 35 días y, antes, el máximo de cada día.
- **Predicción de alturas:** próximos 2, 4 o 7 días. **Viento:** 24 h, 48 h, 4 u 8 días.
- **Lluvia medida por localidad:** 7, 15 o 30 días, una columna por día. Los días que falten en el historial se piden una sola vez a
  Hidráulica (`lluvia_por_dia` en `bot.py`).
- Cada dato se lee deslizando el dedo, con el mouse o con las flechas del teclado. Lo elegido se conserva mientras la pestaña siga abierta.

## Colores del panel
Una sola escala para todo: **verde** (poco o normal), **amarillo**, **naranja**, **rojo** (mucho) y **violeta** (extremo); gris es sin dato.
En **¿Viene sudestada?** el color junta dirección y velocidad (`cdir` en `plantilla.html`): celeste y azul, a favor (norte a oeste); verde, de
costado o flojo; del este al sur, de amarillo a violeta. Naranja empieza en el umbral de `config.json`.

El viento sigue a Windguru (cortes en 28, 39, 48 y 57 km/h, unos 15, 21, 26 y 31 nudos) y la lluvia de un día a Hidráulica
(0, 1 a 40, 41 a 80 y más de 80 mm). En altura, rojo es llegar al alerta y violeta, a la evacuación. Los cortes están en
`plantilla.html` (`ESC`) y se ven en el panel, en "Referencia de colores".
