# reclamamos-sitio

Sitio estático de reclamamostuseguro.com.

- `site/`: lo que se publica (Cloudflare despliega esta carpeta con `wrangler.jsonc` en cada cambio de `main`).
- `tools/build_post.py`: generador de artículos del blog (`--strict` es el control de publicación autónoma).
