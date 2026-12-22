# Schnusky Plugin Catalog: especificación

Estado: aprobada (2026-12-21). Repo público hjmeneses/schnusky-plugin-catalog; H0 y H1 hechos (2026-12-21), publicando cada 6 h. Siguiente: H2, o H6 del plugin tras unos días sin fallas.

## 1. Problema

Schnusky Plugin Manager revisa versiones desde cada OBS, por su cuenta (SPEC del plugin, sección 7):

- **El nombre no coincide**: el foro dice `move` (recurso 913), el módulo de OBS es `move-transition`. Hoy se resuelve a mano en `data/sources.json` o con el catálogo de StreamUP; un plugin que no está en ninguno queda sin fuente, y en la pestaña "Nuevos" no se sabe el módulo hasta instalar.
- **Catálogo de StreamUP**: hoy es la única fuente para 72 de 112 plugins, se queda atrás (jrDockie 0.2.7 vs 2.0) y es de un tercero que ya no usamos.
- **Foro de OBS**: la lista por última actualización más una página por plugin, desde cada usuario y por cada plugin. Con el catálogo se lee una vez para todos.
- **GitHub sin token**: 60 peticiones por hora por IP. En teoría ~68 repos no caben en una revisión, pero en los logs del usuario no se ha visto agotarse (el plugin usa ETag, y un 304 no gasta cupo). Es un beneficio menor, no el motivo principal.

## 2. Objetivo

Un repo aparte, sin código de OBS, cuya GitHub Action revisa todas las fuentes cada 6 horas y publica **un solo archivo** con la última versión de cada plugin. El plugin hace una petición con ETag en vez de decenas.

Por qué aparte y no dentro del plugin: el `push.yaml` del plugin corre formato, gates y compilación con cada push a `main`; el cron solo corre desde la rama por defecto; los commits de datos taparían el historial; el token con escritura queda en un repo que solo tiene datos; y otra herramienta puede leer el mismo archivo.

## 3. No objetivos

- Alojar binarios de terceros. Solo se publican enlaces a sus descargas.
- Reemplazar el modo directo del plugin: se queda como respaldo (sección 9).
- Buscar plugins en GitHub. Solo el foro (toda la categoría de plugins, sección 7b) y lo que está en `sources.json`.
- Otras categorías del foro (scripts, temas, herramientas): no son módulos de OBS.
- Mecanismo de v2/v3 programado (sección 8): se deja escrito, no se programa hasta que haga falta.

## 4. Llave de cada plugin

La llave **no es el nombre** (ni del módulo ni del slug del foro):

- `forum:<id>` si tiene página en el foro: `forum:913`. El slug cambia al renombrar la página; el ID no.
- `github:<dueño>/<repo>` si no está en el foro (nuestros 18 repos, el propio administrador, 2 de terceros).

El módulo de OBS es un **dato** de la entrada (`modules`), no la llave. El cliente arma el índice módulo → entrada.

## 5. Archivos

En la rama `main`:

- `data/sources.json`: tabla curada a mano, **fuente única** (mudada en H1 desde `schnusky-plugin-manager/data/sources.json`: 73 módulos de terceros → 73 entradas, 71 con foro y 2 solo GitHub, más 19 propias = 92). Por llave: `name`, `forum`, `repo`, `modules` (a mano en H1).
- `tools/build_catalog.py`: el generador (Python 3.12, solo biblioteca estándar en H1).
- `tools/test_build_catalog.py`: pruebas sin red (versiones, lista del foro con etiquetas, regla de origen, combinación de fuentes); corren antes de generar.
- `.github/workflows/catalog.yaml`: programado, manual y al cambiar `sources.json` o el generador.

En la rama `data` (solo el bot escribe ahí):

- `v1/catalog.json`: lo que leen los clientes, en `https://raw.githubusercontent.com/hjmeneses/schnusky-plugin-catalog/data/v1/catalog.json` (responde con ETag y 304).

Rama `data` con commits en vez de GitHub Pages: el repo sigue "activo" (GitHub apaga el cron tras 60 días sin actividad) y el historial de la rama dice cuándo salió cada versión.

## 6. Formato v1

```json
{
  "schema": "1.0",
  "generated": "2026-12-21T18:23:00Z",
  "retire": null,
  "plugins": {
    "forum:913": {
      "name": "Move",
      "forum": "https://obsproject.com/forum/resources/move.913/",
      "repo": "exeldro/obs-move-transition",
      "modules": ["move-transition"],
      "modulesFrom": "manual",
      "checked": "2026-12-21T18:22:41Z",
      "stable": {
        "version": "3.1.2",
        "date": "2026-12-10",
        "from": ["forum", "github"],
        "assets": [
          { "name": "move-transition-3.1.2-windows-x64.zip", "url": "https://github.com/…", "size": 1234567 }
        ]
      },
      "beta": null,
      "seen": { "forum": "3.1.2", "forumDate": "2026-12-10", "github": "3.1.2" },
      "errors": []
    }
  }
}
```

- `schema`: `"<mayor>.<menor>"`. El menor sube al **agregar** campos; el mayor solo con cambios que rompen (sección 8).
- `generated`: hora de la corrida. El cliente la usa para saber si el archivo está vivo.
- `retire`: `null` o una fecha. Desde esa fecha este archivo deja de actualizarse. Tiene que existir **desde 1.0** para que un cliente viejo sepa leerlo.
- `checked` y `errors` por entrada: una fuente que falla no borra la entrada; se conserva la última versión buena y se anota el error.
- `stable` / `beta`: el plugin ya maneja canales. `beta` sale de los prereleases de GitHub; el foro solo da estable.
- `from`: qué fuentes confirmaron esa versión. Con varias, gana la más alta (misma regla que el plugin, SPEC 7).
- `assets`: los del release de GitHub tal cual; el cliente elige (ya lo hace `pickGithubAsset`). Sin repo, va el enlace de descarga del foro.
- `seen`: lo que dijo cada fuente (`forum`, `forumDate`, `github`, `githubBeta`), para depurar y para que la corrida siguiente conserve lo último bueno si una fuente falla.
- Una página del foro sin versión (Doom Transition) no es un error: la versión sale de GitHub. Un prerelease del foro (`v2.2.3-beta`, win-capture-audio) no cuenta como estable.
- Una fecha no es una versión (`2020-05-17` en "Multiple RTMP outputs"): se descarta, igual que en el plugin.

Campos previstos para 1.1 (H2), que un cliente 1.0 ignora sin romperse: `minObs`, `qt`, `modulesFrom: "binary"`.

## 7. La Action

- `cron: '23 */6 * * *'` (minuto raro para no caer en la hora en punto) y `workflow_dispatch`.
- **Foro**: la lista `forum/plugins/?order=last_update` (dirección canónica; la de `resources/categories/…` redirige ahí), con páginas hasta llegar al día de la corrida anterior (máximo 5). Un plugin que aparece ahí toma la versión de la lista. Los demás leen su página una vez al día: cada uno en la corrida `id % 4` del día, sin guardar estado. La primera corrida lee todas (~71 páginas, ~140 s); las siguientes ~70 s. User-Agent propio con la URL del repo; 1 s entre peticiones al foro. Ojo: un plugin con etiqueta (`Semi-free`) trae un enlace antes del título; la expresión lo salta (la de "Nuevos" en el plugin, `parseForumNew`, no, y pierde esos plugins).
- **GitHub**: `GET /repos/{r}/releases?per_page=30` con el `GITHUB_TOKEN` de la Action (1,000 por hora por repo; ~70 repos por corrida). Sin ETag: con token sobra cupo y no hay que guardar estado. Si un repo se mudó y sus descargas ya son de otro dueño, no se publican y la entrada lleva el error. Un release sin archivos no cuenta (2026-12-22; exeldro/obs-gradient-source 0.3.3 es solo etiqueta y notas, los binarios están en el foro): vale el release anterior con archivos o la versión del foro, y el más nuevo queda en `seen.githubNoFiles`. El administrador, por su parte, baja del foro cuando la versión salió del foro aunque haya repo.
- **Cuándo hace commit**: si cambió alguna versión, o si el último commit tiene más de 24 h (latido). Así `generated` nunca pasa de ~30 h en un archivo sano y el repo se mantiene activo. Decisión de H1: **sin amend**. Un ruleset protege `data` contra force push y borrado, y el `GITHUB_TOKEN` no puede saltárselo; se aceptan ~1 a 4 commits al día de datos. Es una rama solo de datos: si algún día pesa, se rehace a mano quitando el ruleset un momento.
- **Alarmas** (la corrida falla, GitHub manda correo, y **no se publica**):
  - la lista del foro no se pudo leer o salió vacía (cambió el HTML);
  - las entradas con versión caen más del 20 % respecto a la corrida anterior;
  - el archivo generado no pasa la validación del esquema;
  - algún `assets[].url` no cumple la regla de origen de la sección 9, punto 8 (la Action nunca publica una URL que el cliente rechazaría).

  Una corrida fallida deja el archivo anterior; si fallan varias seguidas, el cliente lo ve viejo y pasa a modo directo.

## 7b. Todo el foro (H1b, decidido 2026-12-21)

El usuario decidió que el catálogo cubra **toda la categoría de plugins del foro**, no solo los suyos: así "Nuevos" y cualquier plugin que instale después ya tienen fuente, y H2 (módulos desde los binarios) pasa a tener sentido.

- **Tamaño**: 17 páginas de lista; 357 entradas (2026-12-21). Con sangría de 1 pesa ~620 KB y **~70 KB con gzip**; sin sangría casi no baja con gzip, así que se deja con sangría para que el historial de `data` se pueda leer. raw.githubusercontent.com lo sirve con gzip; el cliente tiene que pedirlo (`CURLOPT_ACCEPT_ENCODING ""`, H6).
- **Entradas automáticas**: cada recurso de la lista es una entrada `forum:<id>` con nombre, página y versión del título. `sources.json` deja de ser la lista completa y pasa a ser **correcciones a mano** sobre lo automático: `modules`, `repo` corregido, `name`, o `skip` con motivo. Las entradas `github:` (sin foro) siguen saliendo solo de ahí.
- **Lectura del foro, más simple que en H1**: la versión de cada plugin ya viene en la lista. **Cada corrida recorre las 17 páginas** (17 peticiones, más simple que cortar por fecha). La página de un recurso se abre **solo si es nuevo o cambió su versión**, para sacar repo, plataformas y OBS mínimo. Se quita la regla `id % 4` de H1. Primera corrida: ~360 páginas y ~300 repos ≈ 10 min, una sola vez; las siguientes ≈ 2,5 min.
- **Repo de GitHub de una entrada automática**: el campo "Source Code URL" de la página del foro, si es `github.com/<dueño>/<repo>`. Va con `repoFrom: "forum"` (lo declara el autor) o `"manual"` (de `sources.json`). Para la regla de origen (sección 9, punto 8) cuenta igual, y el cliente compara contra su copia incluida como siempre.
- **Repos que no sirven**: un repo que declaran varios plugins del foro (tres apuntan a un fork de OBS, `Andersama/obs-studio`), o que ya es el repo a mano de otra entrada (Transition Matrix [Discontinued] apunta al de Transition Table), no se usa para versiones; queda `seen.forumRepoShared`. Un repo del foro renombrado o transferido (los de StreamUP) se cambia solo al nombre actual que da GitHub; uno de `sources.json` mudado queda como error para corregirlo a mano.
- **Sin versión** (35 de 357): autores que no ponen versión en el título o que usan fechas (`2024-12-22`), que no se toman como versión.
- **GitHub**: ~300 repos (2026-12-21). Los de `sources.json` y los propios se consultan en cada corrida; los automáticos, una vez al día (repartidos por corrida), para quedar lejos de las 1,000 por hora.
- **Campos nuevos (formato 1.1, solo agregan)**: `published` (fecha de alta en el foro, para "Nuevos"), `updated` (última actualización en el foro), `author`, `tagline`, `platforms`, `minObsText`, `repoFrom`, `curated` (está en `sources.json`) y en `seen`: `forumPage`, `forumRepo`, `forumRepoShared`. Las entradas sin módulo conocido llevan `modules: []` hasta H2 o hasta que alguien las corrija a mano.
- **Alarma de caída**: se mide sobre todo el catálogo y, aparte, sobre las entradas de `sources.json`, para que la caída de los plugins del usuario no se diluya entre 340.
- **"Nuevos" en el plugin**: con `published` en el catálogo, la pestaña puede dejar de leer el foro directo (parte del H6 o después).

## 8. Versiones del formato

- **Agregar** un campo: mismo archivo, sube el menor (`1.0` → `1.1`). No rompe: el cliente lee con `value("campo")` e ignora lo que no conoce.
- **Quitar, renombrar o cambiar el significado** de un campo: `v2/catalog.json`. Mientras v1 siga activo, la Action genera los dos.
- **Retirar v1**: cuando ya exista `v3` y hayan pasado al menos 6 meses desde `v2`. Primero se pone `retire` en v1 (el cliente avisa con fecha); llegada la fecha, v1 **se congela, no se borra**. El cliente lo ve viejo y vuelve solo al modo directo: más lento, pero no se rompe.
- **Invitar a actualizar**: el administrador es una entrada más del catálogo (`github:hjmeneses/schnusky-plugin-manager`), así que una versión vieja lo ve como actualización; el cliente lo pone **fijo hasta arriba** cuando está desactualizado.

Solo se programa lo de 1.0 (`schema`, `generated`, `retire`). v2/v3 queda escrito aquí y se programa cuando haga falta; lo normal es que v1 solo crezca durante años.

## 9. Lado del plugin (H6 de schnusky-plugin-manager)

1. Pide `v1/catalog.json` con ETag (caché de 1 h) e indexa módulo → entrada por `modules`.
2. Orden de fuentes: `manifest.json` (repo propio) → `sources.json` del usuario → **catálogo** → StreamUP y foro directo.
3. **Archivo vivo**: `generated` de menos de 48 h. Si está viejo, no responde o no se puede leer, modo directo como hoy, usando las llaves y repos del último catálogo bueno (o de la copia incluida).
4. **Copia incluida**: el CI del plugin baja `catalog.json` al compilar y lo empaqueta en `data/`, para el primer arranque sin red y como mapa para el modo directo. Reemplaza a `data/sources.json` del plugin, que se borra.
5. Ajuste "Forzar modo directo", para probar el respaldo (es el camino que menos se usa y el primero que se rompe sin que nadie lo note).
6. El administrador fijo arriba si hay versión nueva; aviso con fecha si `retire` no es `null`.
7. "Nuevos" sigue leyendo el foro `?order=resource_date` directo en H6; pasarlo al catálogo sería un campo nuevo (1.x).
8. **Origen de las descargas** (propuesta de la sesión del H5, 2026-12-21): el catálogo lo escribe un bot, y un token robado o una edición de la rama `data` podría mandar a todos los clientes a un binario malo; `inspectPluginBinary` revisa OBS/Qt, no procedencia. Por eso:
   - la URL **del catálogo** tiene que ser `https://github.com/<repo de esa entrada>/releases/download/…` (o la API de assets de ese repo) o `https://obsproject.com/forum/resources/<id de esa entrada>/download`;
   - y la URL **final**, tras seguir las redirecciones (`HttpResponse.finalUrl`, ya disponible en `prepare()`), tiene que ser la misma o el CDN de releases de GitHub (`release-assets.githubusercontent.com` / `objects.githubusercontent.com`: GitHub siempre redirige ahí, así que `finalUrl` no es `github.com/<repo>`). La del foro solo se sigue a GitHub del mismo repo, como hoy. Los hosts exactos del CDN se confirman en H1;
   - el `repo` y el `forum` de cada entrada se comparan con la copia incluida en el plugin; si cambiaron, no se instala directo: la entrada se marca "la fuente cambió" y se pide confirmación mostrando el antes y el después. Un repo que se mudó de verdad pasa por esa confirmación una vez y queda en la copia del siguiente build.

## 10. Riesgos

- **El foro puede bloquear las IP de GitHub** (centros de datos, posible Cloudflare). Es lo primero que se prueba (H0). Si falla: correr el generador desde la OCI propia y empujar a la rama `data`, o leer el foro solo desde el cliente.
- **Catálogo alterado**: con un token robado o una edición de la rama `data`, el archivo podría apuntar a binarios de otro lado. Mitigación en la sección 9, punto 8: el cliente solo acepta descargas del repo o recurso del foro de esa entrada, y un cambio de fuente contra la copia incluida pide confirmación. Además, la rama `data` protegida: solo el workflow escribe. Ojo: el latido rehace commits con force push, así que la regla tiene que permitírselo al workflow y a nadie más; confirmar en H1 que un ruleset lo permite, o quitar el amend.
- **Términos del foro**: sin API (pide clave), se lee el HTML público. Una corrida cada 6 h, User-Agent identificado, 1 s entre peticiones: menos carga que hoy (cada cliente lee todas las páginas).
- **Privacidad**: `sources.json` refleja los plugins que usa el dueño. Ya es público en el repo del plugin (commit 89de313); mudarlo no expone nada nuevo.
- **Formato de v1**: lo que se equivoque en 1.0 se queda para siempre (quitar es caro). Revisar el ejemplo de la sección 6 antes de programar.

## 11. Hitos

0. **H0 – Prueba del foro desde un runner** (antes de crear nada más): workflow manual que pide la lista `?order=last_update` y 3 páginas de recurso, e imprime estado HTTP y versiones leídas. Si responde, se sigue; si no, decidir según la sección 10. **Hecho 2026-12-21** (run 50897315591): el foro responde 200 desde el runner (nginx, sin Cloudflare); la lista dio 19 plugins y las 3 páginas su versión (Move 3.2.2, 3D Effect 0.1.5, Advanced Scene Switcher 1.37.2). La descarga de un release de GitHub termina en `release-assets.githubusercontent.com`. En H1, revisar por qué la lista dio 19 y no 20 (una entrada sin la marca esperada).
1. **H1 – Catálogo con versiones** (hecho 2026-12-21, primera publicación run 50901180177: 92 entradas, 91 con versión estable; ruleset 30158775 en `data`): repo creado, `sources.json` mudado con llaves `forum:`/`github:` y `modules` a mano, generador (foro + GitHub, canales, assets), rama `data`, latido de 24 h, alarmas, validación del esquema. Formato 1.0.
1b. **H1b – Todo el foro** (sección 7b; programado 2026-12-21: 357 entradas, 322 con versión estable): entradas automáticas desde la lista, `sources.json` como correcciones, páginas solo al cambiar, repo desde "Source Code URL", formato 1.1, archivo compacto.
2. **H2 – Módulos desde los binarios** (programado 2026-12-21, formato 1.2; `tools/binary_scan.py`, sin `pefile`: la tabla PE se lee con `struct`). Notas de la implementación:
   - Solo artefactos de **releases de GitHub**: la descarga del foro responde 403 sin sesión. Los ~107 plugins solo del foro quedan sin módulo salvo corrección a mano.
   - Elección del artefacto por orden de preferencia (dice "windows" > genérico; .zip > .exe > .msi > .7z > .dll suelta); se descartan mac/linux/arm64/32 bits/símbolos. 228 de 357 tienen candidato. "portable" cuenta como "windows" (solo se publica para Windows), así que un zip portátil va antes del instalador.
   - Si el artefacto falla o no trae módulos de OBS, se prueba el siguiente candidato (hasta 3, dentro del presupuesto de descargas); `seen.binary.asset` dice cuál sirvió si no fue el primero. Caso: Flood-Tuber, instalador Inno Setup 6.3+ que innoextract 1.9 (2020, la última publicada) no lee.
   - Resultado `seen.binary.none` (no es error) si el artefacto se leyó y no trae plugin de OBS x64: de Linux con nombre genérico, un programa aparte (PyInstaller, .NET), una carpeta de compilación. `error` queda para lo que hay que atender (instalador que no se abre, con su tipo: "Inno Setup 6.7.0") y sale en el resumen de la corrida. Dentro de un zip, un .exe se abre solo si es instalador (por firma o por nombre setup/install).
   - Subir `SCAN_VERSION` vuelve a revisar solo lo que tuvo `error`; lo demás conserva su resultado con el sello nuevo. `FULL_SCAN` (hoy 2) obliga a revisar todo: subirla solo si cambia cómo se lee lo que ya salía bien.
   - Primera pasada completa (2026-12-22): 229 artefactos, 135 entradas con módulo desde el binario. Quedaron como error 2 Inno Setup 6.7.0 (Master Level Meter, NowPlaylisting; resueltos con `inno-dlls`, abajo) y 1 instalador desconocido (PTZOptics: .exe propio firmado por Haverford Systems con la carga en `.rsrc`; abierto a mano, trae `obs-ptzcontroller.dll`, puesto en `sources.json`. Su error de binario es esperado y se queda).
   - Inno Setup moderno (2026-12-22): `tools/inno-dlls`, programa chico en Rust sobre [innospect](https://crates.io/crates/innospect) (Apache-2.0; sin `unsafe`, hecho para binarios hostiles; Inno Setup 1.2–7.x), versión fija `=0.3.0` con `Cargo.lock`. Se compila en la Action con caché y se intenta antes que innoextract 1.9 (hasta 6.2), que queda de respaldo. Probado con Master Level Meter, NowPlaylisting y dvd screensaver (6.7.0). `SCAN_VERSION` 4. Descartados: innounp 0.31 y 0.50 (no abren 6.7) y los forks de innoextract que sí lo leen (C++ de terceros sin revisar, corriendo sobre binarios ajenos). Cómo compilarlo, probarlo y subir innospect: [`tools/inno-dlls/README.md`](tools/inno-dlls/README.md).
   - Endurecimiento: checkout sin credenciales guardadas (`persist-credentials: false`), el token solo en el paso Publicar, y los extractores corren sin variables `*TOKEN*` en su entorno.
   - Plugins solo del foro (2026-12-22): recorrido único con sesión iniciada (BrowserOS neo) de los 95 de Windows sin módulo; 19 módulos y 13 repos pasaron a `sources.json` a mano. No es parte de la Action (la descarga del foro pide sesión).
   - Se aceptan DLL x64 y ARM64 para el nombre (un instalador NSIS trae las dos con la misma ruta y 7z deja la última); se ignoran 32 bits y los módulos del núcleo de OBS (un paquete trae un OBS portátil).
   - MSI solo con `msiextract` (7z da nombres internos `CM_FP_…`). Un .zip sin DLL que trae un instalador o un .zip se abre un nivel más.
   - Más de 6 módulos tras quitar núcleo y los ya asignados a mano a otra entrada = paquete (Aitum Stream Suite): no se asignan.
   - Un artefacto se revisa una vez por `SCAN_VERSION|versión|archivo` (`seen.binary.stamp`); hasta 40 por corrida u 8 min, primero lo que no tiene módulo. La primera pasada completa toma ~6 corridas.
   - Si el módulo a mano no coincide con el del binario, gana el de mano y sale en el resumen.
   - Plan original: por cada versión nueva, bajar el artefacto de Windows una vez y buscar las DLL que exportan `obs_module_load` (`pefile`; `.exe` con `7z` para NSIS e `innoextract` para Inno Setup, sin ejecutar nada). Llena `modules` (`modulesFrom: "binary"`), `minObs` (patrón `obs_module_ver`, como `inspectPluginBinary`) y `qt` (por las importaciones). Lo que no se pueda abrir queda `manual`. Formato 1.1.
3. **H6 del plugin** (sección 9), cuando H1 lleve unos días publicando sin fallas.

## 12. Decisiones (2026-12-21, aprobadas por el usuario)

1. Nombre del repo: `schnusky-plugin-catalog`.
2. Licencia MIT, como el contrato de profundidad (`LICENSE` copiado de `schnusky-depth`).
3. Los 18 repos propios y el administrador entran desde H1, con llave `github:`.
