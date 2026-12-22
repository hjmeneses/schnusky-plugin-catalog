# inno-dlls

Saca las DLL de un instalador **Inno Setup** sin ejecutarlo. Lo usa `binary_scan.py` para encontrar el módulo de OBS de los plugins que se publican como `setup.exe` (H2 del catálogo, [SPEC.md](../../SPEC.md), sección 11, H2).

```
inno-dlls <setup.exe> <carpeta>
```

Cada DLL va en su propia subcarpeta numerada, con su ruta de destino (`<carpeta>/<n>/<ruta>`), para que dos archivos con el mismo destino (32 y 64 bits) no se pisen. Tope de 400 MB en total.

| Salida | Significado |
|---|---|
| 0 | se escribió al menos una DLL |
| 2 | no se pudo leer el instalador |
| 3 | se leyó, pero no trae DLL |

## Por qué existe

Varios plugins (Master Level Meter, NowPlaylisting, dvd screensaver) usan Inno Setup 6.7, y nada de lo que había lo leía:

- **innoextract 1.9** (2020, la última publicada, la de Ubuntu) llega hasta Inno Setup 6.2. Su rama principal llega a 6.4.
- **innounp** 0.31 y 0.50 tampoco abren 6.7.
- **Forks de innoextract** que sí leen 6.7 (rc4, cosmolev, UserUnknownFactor, doZennn): descartados. Son C++ de terceros sin revisar, y aquí se corren sobre binarios ajenos que pueden ser hostiles.

[innospect](https://crates.io/crates/innospect) (ATRAPSLLC/innospect, Apache-2.0) es Rust sin `unsafe`, está hecho para leer binarios hostiles y entiende Inno Setup de 1.2 a 7.x. innoextract se queda de respaldo, y `binary_scan.py` prueba este primero.

## Compilar y probar

Necesita Rust (rustup). En Windows o en WSL:

```
cargo build --locked --release --manifest-path tools/inno-dlls/Cargo.toml
tools/inno-dlls/target/release/inno-dlls setup.exe salida/
```

Para que `binary_scan.py` lo use en local: ponerlo en el `PATH` o en la variable `INNO_DLLS`. En la Action se compila con caché (paso "inno-dlls" de `catalog.yaml`) y se exporta `INNO_DLLS`. Los procesos que abren binarios corren sin ninguna variable que tenga `TOKEN` en el nombre.

## Subir innospect

La versión está fija (`=0.3.0`, con `Cargo.lock`) a propósito: este programa lee archivos de cualquiera. Para subirla, leer el CHANGELOG de innospect, cambiar la versión en `Cargo.toml`, `cargo update -p innospect` y volver a probar con los tres instaladores de arriba. Si ahora abre instaladores que antes fallaban, subir `SCAN_VERSION` en `binary_scan.py` (vuelve a revisar solo los que tuvieron error); `FULL_SCAN` solo si cambia lo que ya salía bien.
