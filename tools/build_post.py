#!/usr/bin/env python3
"""Convierte un borrador aprobado (Markdown con encabezado) en un artículo del blog
de reclamamostuseguro.com, con el mismo diseño de los artículos existentes.

Uso:
    python3 -I build_post.py BORRADOR.md --site /ruta/al/sitio [--ref blog/cinco-claves-reclamacion-exitosa] [--overwrite]

Qué hace:
  1. Crea blog/<slug>/index.html (metadatos, Open Graph, Article, FAQPage y BreadcrumbList).
  2. Agrega la tarjeta del artículo al inicio de blog/index.html y a su JSON-LD.
  3. Agrega la URL a sitemap.xml y el enlace a llms.txt.
Con --strict (publicación autónoma) solo publica si el borrador trae "publicar: si" en el
encabezado y no tiene avisos bloqueantes; si no, no escribe nada y sale con código 3.
Solo usa la biblioteca estándar de Python.
"""
import argparse, datetime as dt_mod, html, json, math, re, sys
from pathlib import Path
from urllib.parse import quote

BASE = "https://www.reclamamostuseguro.com"
WA_NUMBER = "573163087487"
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
LANDINGS = {
    "autos-hurto": "Reclamaciones por hurto de vehículo",
    "autos-danos": "Reclamaciones por daños del vehículo",
    "incapacidad-total-y-permanente": "Incapacidad total y permanente",
    "enfermedades-graves": "Seguro de enfermedades graves",
    "seguro-de-vida": "Reclamaciones de seguro de vida",
    "danos": "Seguros de daños (hogar y bienes)",
}
TIPOS = {"guia", "normativa", "sentencia", "noticia"}
SIGLAS_OK = {"RUS", "SOAT", "DIAN", "COP", "NIT", "IVA", "EPS", "ARL", "AFP", "FAQ", "PDF", "SMLMV", "UVT"}

P = "margin:0;color:#2B2E4A;font-size:18px;line-height:1.7"
H2 = "margin:12px 0 0;font-family:'Bricolage Grotesque',sans-serif;font-weight:700;font-size:26px;line-height:1.2"
H3 = "margin:8px 0 0;font-family:'Bricolage Grotesque',sans-serif;font-weight:700;font-size:21px;line-height:1.25"
LIST = "margin:0;color:#2B2E4A;font-size:18px;line-height:1.7;padding-left:22px;display:flex;flex-direction:column;gap:10px"
TH = "text-align:left;padding:10px 12px;background:#F4F5FA;border:1px solid #D9DCEB"
TD = "padding:10px 12px;border:1px solid #D9DCEB;vertical-align:top"


def wa_link(text):
    return f"https://wa.me/{WA_NUMBER}?text={quote(text, safe='')}"


def dt(iso, hora="08:00:00"):
    """Fecha ISO con hora y zona horaria de Bogotá (Google lo exige en datePublished/dateModified)."""
    return f"{iso}T{hora}-05:00"


def fecha_es(iso):
    y, m, d = iso.split("-")
    return f"{int(d)} {MESES[int(m) - 1]} {y}"


def parse_draft(path):
    raw = Path(path).read_text(encoding="utf-8")
    m = re.match(r"﻿?---\s*\n(.*?)\n---\s*\n(.*)\Z", raw, re.S)
    if not m:
        sys.exit("El borrador debe empezar con un encabezado entre líneas '---'.")
    meta = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.strip().startswith("#"):
            k, v = line.split(":", 1)
            meta[k.strip().lower()] = v.strip().strip('"')
    for req in ("title", "description", "slug", "date"):
        if not meta.get(req):
            sys.exit(f"Falta '{req}' en el encabezado del borrador.")
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", meta["slug"]):
        sys.exit("El slug debe ir en minúsculas, con guiones y sin tildes ni espacios.")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", meta["date"]):
        sys.exit("La fecha debe tener formato AAAA-MM-DD.")
    body = re.sub(r"<!--.*?-->", "", m.group(2), flags=re.S)  # los comentarios (p. ej. PARA REVISAR) no se publican ni se revisan como texto
    body = re.sub(r"\A\s*# [^\n]*\n", "", body)  # el título ya es el H1 de la página
    return meta, body.strip()


def inline(s, wa_default):
    s = html.escape(s, quote=False)

    def link(mo):
        text, url = mo.group(1), mo.group(2).replace("&amp;", "&")
        if url == "wa":
            return f'<a class="btn-wa-link" href="{html.escape(wa_default)}" target="_blank" rel="noopener">{text}</a>'
        ext = ' target="_blank" rel="noopener"' if url.startswith("http") and "reclamamostuseguro.com" not in url else ""
        return f'<a href="{html.escape(url)}"{ext}>{text}</a>'

    s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    return s


def render_body(md, wa_default):
    """Devuelve (html, texto_plano, faq[(pregunta, respuesta)])."""
    md = re.sub(r"^(#{2,3} .*)$", r"\n\1\n", md.strip(), flags=re.M)  # cada título va en su propio bloque
    blocks = re.split(r"\n\s*\n", md.strip())
    out, plain, faq = [], [], []
    in_faq, cur_q, cur_a = False, None, []

    def flush_faq():
        nonlocal cur_q, cur_a
        if cur_q and cur_a:
            faq.append((cur_q, " ".join(cur_a)))
        cur_q, cur_a = None, []

    for b in blocks:
        lines = [l.rstrip() for l in b.splitlines() if l.strip()]
        if not lines:
            continue
        first = lines[0]
        if first.startswith("## "):
            flush_faq()
            t = first[3:].strip()
            in_faq = t.lower().startswith("preguntas frecuentes")
            out.append(f'<h2 style="{H2}">{inline(t, wa_default)}</h2>')
            plain.append(t)
            rest = lines[1:]
            if rest:  # texto pegado al título
                out.append(f'<p style="{P}">{inline(" ".join(rest), wa_default)}</p>')
                plain.append(" ".join(rest))
            continue
        if first.startswith("### "):
            t = first[4:].strip()
            if in_faq:
                flush_faq()
                cur_q = re.sub(r"\*\*", "", t)
            out.append(f'<h3 style="{H3}">{inline(t, wa_default)}</h3>')
            plain.append(t)
            rest = lines[1:]
            if rest:
                txt = " ".join(rest)
                out.append(f'<p style="{P}">{inline(txt, wa_default)}</p>')
                plain.append(txt)
                if in_faq and cur_q:
                    cur_a.append(re.sub(r"[*]", "", txt))
            continue
        if first.startswith("|"):
            rows = [[c.strip() for c in l.strip().strip("|").split("|")] for l in lines]
            rows = [r for r in rows if not all(re.fullmatch(r":?-{2,}:?", c) for c in r)]
            head, body = rows[0], rows[1:]
            t = '<div style="overflow-x:auto"><table style="border-collapse:collapse;width:100%;font-size:16px;color:#2B2E4A">'
            t += "<thead><tr>" + "".join(f'<th style="{TH}">{inline(c, wa_default)}</th>' for c in head) + "</tr></thead><tbody>"
            for r in body:
                t += "<tr>" + "".join(f'<td style="{TD}">{inline(c, wa_default)}</td>' for c in r) + "</tr>"
            t += "</tbody></table></div>"
            out.append(t)
            plain.append(" ".join(" ".join(r) for r in rows))
            continue
        if re.match(r"([-*]|\d+\.)\s+", first):
            ordered = bool(re.match(r"\d+\.\s", first))
            items = [re.sub(r"^([-*]|\d+\.)\s+", "", l) for l in lines]
            tag = "ol" if ordered else "ul"
            out.append(f'<{tag} style="{LIST}">' + "".join(f"<li>{inline(i, wa_default)}</li>" for i in items) + f"</{tag}>")
            plain.append(" ".join(items))
            continue
        txt = " ".join(lines)
        out.append(f'<p style="{P}">{inline(txt, wa_default)}</p>')
        plain.append(txt)
        if in_faq and cur_q:
            cur_a.append(re.sub(r"[*]", "", txt))
    flush_faq()
    return "\n".join(out), " ".join(plain), faq


def lint(meta, text, faq):
    w = []
    if len(meta["title"]) > 70:
        w.append((False, f"Título de {len(meta['title'])} caracteres (ideal hasta 60-70)."))
    if len(meta["description"]) > 160:
        w.append((False, f"Meta descripción de {len(meta['description'])} caracteres (máximo 155-160)."))
    if re.search(r"\b\d{1,2}(,\d+)?\s?%[^.]{0,60}(honorari|cobr|éxito)|(honorari|cobr)[^.]{0,60}\b\d{1,2}(,\d+)?\s?%", text, re.I):
        w.append((True, "Parece mencionar un porcentaje de honorarios: no se publican porcentajes."))
    if re.search(r"\b\d+\s+reseñas", text, re.I):
        w.append((True, "Menciona el número de reseñas de Google: no se publica."))
    sig = sorted({t for t in re.findall(r"\b[A-ZÁÉÍÓÚ]{2,6}\b", text) if t not in SIGLAS_OK})
    if sig:
        w.append((True, "Posibles siglas (las normas van con nombre completo): " + ", ".join(sig)))
    if re.search(r"garantiz\w+ (el )?(pago|resultado|éxito)|vas a ganar|ganar[eé]mos tu caso", text, re.I):
        w.append((True, "Posible promesa de resultado: revisar."))
    if not faq:
        w.append((True, "No tiene sección 'Preguntas frecuentes' con ### por pregunta: no se generará FAQPage."))
    if text.count(" ") < 900:
        w.append((True, f"Solo ~{text.count(' ')} palabras (el manual pide 1.200 a 1.800)."))
    return w


def slice_template(ref_html):
    style = re.search(r"<style>.*?</style>", ref_html, re.S).group(0)
    ld_org = re.search(r'<script type="application/ld\+json">(\{"@context": "https://schema.org", "@type": "LegalService".*?)</script>', ref_html, re.S).group(1)
    gtag = re.search(r'(<script async src="https://www\.googletagmanager\.com.*?</script>\s*<script>.*?</script>)', ref_html, re.S).group(1)
    pre = ref_html[ref_html.index("<body>"): ref_html.index('<main id="contenido">')]
    post = ref_html[ref_html.index("</main>") + len("</main>"):]
    return style, ld_org, gtag, pre, post


def ld(obj):
    return '<script type="application/ld+json">' + json.dumps(obj, ensure_ascii=False).replace("</", "<\\/") + "</script>"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("draft")
    ap.add_argument("--site", required=True)
    ap.add_argument("--ref", default="blog/cinco-claves-reclamacion-exitosa")
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--strict", action="store_true",
                    help="Publicación autónoma: no escribe nada si hay avisos bloqueantes o si el borrador no trae 'publicar: si'. Sale con código 3.")
    a = ap.parse_args()
    site = Path(a.site)
    meta, md = parse_draft(a.draft)
    slug, title, desc = meta["slug"], meta["title"], meta["description"]
    url = f"{BASE}/blog/{slug}/"
    out_dir = site / "blog" / slug
    if out_dir.exists() and not a.overwrite:
        sys.exit(f"Ya existe blog/{slug}/. Usa --overwrite para reemplazarlo.")

    wa_text = meta.get("wa_text") or f"Hola, leí el artículo «{title}» y quiero consultar mi caso."
    wa_href = wa_link(wa_text)
    body_html, plain, faq = render_body(md, wa_href)
    avisos = lint(meta, plain, faq)
    tipo = meta.get("tipo", "guia").strip().lower()
    if tipo not in TIPOS:
        avisos.append((True, f"tipo '{tipo}' no válido (guia, normativa, sentencia o noticia)."))
    elif tipo != "guia":
        ext = re.findall(r"\]\(https?://([^/)\s]+)[^)\s]*\)", md)
        if not any(h.lower().endswith(".gov.co") for h in ext):
            avisos.append((True, f"Un artículo de tipo '{tipo}' debe enlazar al menos una fuente oficial (dominio .gov.co)."))
        if tipo in ("sentencia", "noticia") and not meta.get("fuente_fecha"):
            avisos.append((True, f"Un artículo de tipo '{tipo}' debe traer 'fuente_fecha: AAAA-MM-DD' (fecha de la sentencia o de la noticia)."))
        if tipo == "noticia":
            ff = meta.get("fuente_fecha", "")
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", ff) and (dt_mod.date.fromisoformat(meta["date"]) - dt_mod.date.fromisoformat(ff)).days > 45:
                avisos.append((True, "La noticia tiene más de 45 días: no es noticia vigente."))
    for bloqueante, w in avisos:
        print("BLOQUEANTE:" if bloqueante else "AVISO:", w)
    if a.strict:
        motivos = [w for b, w in avisos if b]
        if meta.get("publicar", "").strip().lower() != "si":
            motivos.append("el borrador no trae 'publicar: si' (quien lo escribió marcó dudas para revisión)")
        if motivos:
            print("NO PUBLICABLE (queda como borrador para revisión humana): " + " | ".join(motivos))
            sys.exit(3)

    mins = max(1, math.ceil(len(plain.split()) / 200))
    # Sin nombres de personas: la autoría visible es de la firma (no se muestra "Por ...")
    byline = fecha_es(meta["date"])
    if meta.get("updated"):
        byline += f" · Actualizado el {fecha_es(meta['updated'])}"
    byline += f" · Lectura: {mins} min"

    ref_html = (site / a.ref / "index.html").read_text(encoding="utf-8")
    style, ld_org, gtag, pre, post = slice_template(ref_html)

    org_ref = {"@id": f"{BASE}/#organizacion"}
    author_ld = {"@type": "Organization", "@id": f"{BASE}/#organizacion"}  # siempre la firma
    article = {"@context": "https://schema.org", "@type": "Article", "headline": title, "description": desc, "inLanguage": "es-CO",
               "author": author_ld, "publisher": org_ref, "mainEntityOfPage": url, "image": f"{BASE}/assets/og.png",
               "datePublished": dt(meta["date"]), "dateModified": dt(meta.get("updated") or meta["date"])}
    crumbs = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": "Inicio", "item": BASE + "/"},
        {"@type": "ListItem", "position": 2, "name": "Blog", "item": BASE + "/blog/"},
        {"@type": "ListItem", "position": 3, "name": title, "item": url}]}
    lds = [ld_org_block := f'<script type="application/ld+json">{ld_org}</script>', ld(crumbs), ld(article)]
    if faq:
        lds.append(ld({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": ans}} for q, ans in faq]}))

    # Te puede interesar
    li = ['<li><a href="/#seguros">Todos los tipos de seguro que reclamamos</a></li>']
    if meta.get("landing") in LANDINGS:
        li.insert(0, f'<li><a href="/seguros/{meta["landing"]}/">{LANDINGS[meta["landing"]]}</a></li>')
    for rs in [s.strip() for s in meta.get("related", "").split(",") if s.strip()]:
        rp = site / "blog" / rs / "index.html"
        if rp.exists():
            h1 = re.search(r"<h1[^>]*>(.*?)</h1>", rp.read_text(encoding="utf-8"), re.S).group(1)
            li.append(f'<li><a href="/blog/{rs}/">{h1}</a></li>')
        else:
            print(f"AVISO: el artículo relacionado '{rs}' no existe y se omitió.")
    li.append('<li><a href="/blog/">Ver todos los artículos</a></li>')

    page = f'''<!doctype html>
<html lang="es-CO">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)} | Reclamamos tu seguro</title>
<meta name="description" content="{html.escape(desc, quote=True)}">
<meta name="robots" content="index,follow,max-image-preview:large">
<link rel="canonical" href="{url}">
<meta name="theme-color" content="#4F55F1">
<link rel="icon" type="image/png" href="/assets/logo-icono.png">
<meta property="og:type" content="article"><meta property="og:locale" content="es_CO"><meta property="og:site_name" content="Reclamamos tu seguro">
<meta property="og:title" content="{html.escape(title, quote=True)} | Reclamamos tu seguro"><meta property="og:description" content="{html.escape(desc, quote=True)}">
<meta property="og:url" content="{url}"><meta property="og:image" content="{BASE}/assets/og.png">
<meta name="twitter:card" content="summary_large_image">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,500;12..96,700;12..96,800&family=Figtree:wght@400;500;600;700&family=Poppins:wght@400;700&display=swap" rel="stylesheet">
{style}
{chr(10).join(lds)}
{gtag}
</head>
{pre}<main id="contenido">
<article style="background:#FFFFFF"><div style="max-width:760px;margin:0 auto;padding:40px 24px 64px;display:flex;flex-direction:column;gap:24px">
<nav aria-label="Ruta de navegación" style="font-size:14px;color:#4D5273;display:flex;flex-wrap:wrap;gap:6px 8px"><a href="/" style="color:#4D5273">Inicio</a><span aria-hidden="true">›</span><a href="/blog/" style="color:#4D5273">Blog</a><span aria-hidden="true">›</span><span aria-current="page" style="font-weight:600;color:#12142F">{html.escape(title)}</span></nav>
<h1 style="margin:0;font-family:'Bricolage Grotesque',sans-serif;font-weight:800;font-size:clamp(34px,4.4vw,50px);line-height:1.08;letter-spacing:-0.02em;text-wrap:balance">{html.escape(title)}</h1>
<p style="margin:0;font-size:15px;color:#4D5273">{html.escape(byline)}</p>
{body_html}
<aside style="background:#F4F5FA;border:1.5px solid #D9DCEB;border-radius:18px;padding:28px;display:flex;flex-direction:column;gap:14px">
<h2 style="margin:0;font-family:'Bricolage Grotesque',sans-serif;font-weight:700;font-size:24px;line-height:1.2">¿La aseguradora no te responde o te negó el pago?</h2>
<p style="margin:0;color:#2B2E4A">Cuéntanos tu caso por WhatsApp. Lo revisamos sin costo y solo cobramos si ganas.</p>
<a class="btn-wa" href="{html.escape(wa_href)}" target="_blank" rel="noopener" style="align-self:flex-start;display:inline-flex;align-items:center;gap:8px;background:#25D366;color:#12142F;font-weight:700;font-size:17px;padding:14px 24px;min-height:48px;border-radius:999px;text-decoration:none">Escríbenos por WhatsApp</a>
</aside>
<div><h2 style="margin:0 0 10px;font-size:18px;font-weight:700">Te puede interesar</h2><ul style="margin:0;padding-left:22px;display:flex;flex-direction:column;gap:6px">{"".join(li)}</ul></div>
</div></article>
</main>{post}'''
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "index.html").write_text(page, encoding="utf-8")

    # --- blog/index.html: tarjeta + JSON-LD ---
    bi = site / "blog" / "index.html"
    b = bi.read_text(encoding="utf-8")
    if f'href="/blog/{slug}/"' in b:
        b = re.sub(r'<a class="card-t" href="/blog/%s/".*?</a>\n' % re.escape(slug), "", b, flags=re.S)
    card_by = f"{fecha_es(meta['date'])} · Lectura: {mins} min"
    card = (f'<a class="card-t" href="/blog/{slug}/" style="display:flex;flex-direction:column;gap:8px;background:#fff;border:1.5px solid #D9DCEB;border-radius:18px;padding:24px;text-decoration:none;color:#12142F">'
            f'<h2 style="margin:0;font-family:\'Bricolage Grotesque\',sans-serif;font-weight:700;font-size:22px;line-height:1.2">{html.escape(title)}</h2>'
            f'<span style="font-size:14px;color:#4D5273">{html.escape(card_by)}</span>'
            f'<span style="color:#2B2E4A;font-size:16px">{html.escape(meta.get("summary") or desc)}</span></a>\n')
    marker = re.search(r'<div style="display:grid;grid-template-columns:repeat\(auto-fit,minmax\(min\(100%,280px\),1fr\)\);gap:20px">\n', b)
    if not marker:
        sys.exit("No encontré la cuadrícula de tarjetas en blog/index.html.")
    b = b[:marker.end()] + card + b[marker.end():]

    def upd_blog_ld(mo):
        data = json.loads(mo.group(1))
        data["blogPost"] = [p for p in data["blogPost"] if p["url"] != url]
        data["blogPost"].insert(0, {"@type": "BlogPosting", "headline": title, "url": url, "datePublished": dt(meta["date"])})
        return ld(data)
    b = re.sub(r'<script type="application/ld\+json">(\{"@context": "https://schema.org", "@type": "Blog".*?)</script>', upd_blog_ld, b, flags=re.S)
    bi.write_text(b, encoding="utf-8")

    # --- sitemap.xml ---
    sm = site / "sitemap.xml"
    s = sm.read_text(encoding="utf-8")
    if f"<loc>{url}</loc>" in s:
        s = re.sub(r"<url><loc>%s</loc>.*?</url>\n" % re.escape(url), "", s)
    s = re.sub(r"(<loc>%s/blog/</loc><lastmod>)[^<]*" % re.escape(BASE), r"\g<1>" + meta["date"], s)
    new = f"<url><loc>{url}</loc><lastmod>{meta.get('updated') or meta['date']}</lastmod></url>\n"
    s = s.replace("</urlset>", new + "</urlset>")
    sm.write_text(s, encoding="utf-8")

    # --- llms.txt ---
    lt = site / "llms.txt"
    t = lt.read_text(encoding="utf-8")
    if url not in t:
        line = f"  - [{title}]({url})\n"
        t = re.sub(r"(- \[Blog\]\([^\n]*\n)", lambda mo: mo.group(1) + line, t, count=1)
        lt.write_text(t, encoding="utf-8")

    print(f"Listo: blog/{slug}/ ({mins} min de lectura, {len(faq)} preguntas frecuentes). "
          f"Actualizados blog/index.html, sitemap.xml y llms.txt.")


if __name__ == "__main__":
    main()
