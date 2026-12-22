# Schnusky Plugin Catalog

Catálogo de la última versión de plugins de OBS Studio, para [Schnusky Plugin Manager](https://github.com/hjmeneses/schnusky-plugin-manager).

Una GitHub Action lee **toda la categoría de plugins** del [foro de OBS](https://obsproject.com/forum/plugins/) y los releases de GitHub cada 6 horas, y publica un solo archivo:

```
https://raw.githubusercontent.com/hjmeneses/schnusky-plugin-catalog/data/v1/catalog.json
```

- Cada plugin tiene como llave su ID del foro (`forum:913`) o su repo (`github:dueño/repo`). Los nombres de módulo de OBS van en `modules`.
- No se alojan binarios: solo enlaces a los releases del repo de cada plugin o a la descarga de su página del foro.
- Formato y reglas en [SPEC.md](SPEC.md), sección 6. Los campos nuevos se agregan sin romper; un cambio incompatible iría en `v2/`.

El módulo de OBS de cada plugin sale de sus binarios: la Action baja el archivo de Windows de cada versión nueva y busca las DLL que exportan `obs_module_load`, sin ejecutar nada (zip, 7z, MSI, NSIS e Inno Setup; para Inno Setup 6.3+ usa [`tools/inno-dlls`](tools/inno-dlls/README.md), sobre innospect).

Los plugins del foro entran solos. [`data/sources.json`](data/sources.json) guarda las correcciones a mano (módulo de OBS, repo correcto) y los plugins que no están en el foro.

Licencia MIT.
