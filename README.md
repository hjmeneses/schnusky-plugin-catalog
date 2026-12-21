# Schnusky Plugin Catalog

Catálogo de la última versión de plugins de OBS Studio, para [Schnusky Plugin Manager](https://github.com/hjmeneses/schnusky-plugin-manager).

Una GitHub Action lee el [foro de OBS](https://obsproject.com/forum/plugins/) y los releases de GitHub cada 6 horas y publica un solo archivo:

```
https://raw.githubusercontent.com/hjmeneses/schnusky-plugin-catalog/data/v1/catalog.json
```

- Cada plugin tiene como llave su ID del foro (`forum:913`) o su repo (`github:dueño/repo`). Los nombres de módulo de OBS van en `modules`.
- No se alojan binarios: solo enlaces a los releases del repo de cada plugin o a la descarga de su página del foro.
- Formato y reglas en [SPEC.md](SPEC.md), sección 6. Los campos nuevos se agregan sin romper; un cambio incompatible iría en `v2/`.

La lista de plugins está en [`data/sources.json`](data/sources.json). Para agregar uno, abre un issue o un PR con su página del foro o su repo.

Licencia MIT.
