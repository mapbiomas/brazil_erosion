# -*- coding: utf-8 -*-
"""Baixa, para cada ponto de erosão, todas as imagens históricas distintas do
ESRI World Imagery Wayback em um buffer métrico ao redor do ponto.

Roda fora do QGIS (só python-gdal). Exemplo:

    python download_wayback_patches.py                      # todos os pontos
    python download_wayback_patches.py --ids 1 2 3          # subconjunto
    python download_wayback_patches.py --dry-run            # só lista versões

Saída: <out>/<nome>_<AAAA-MM-DD>.tif (data de captura da imagem, segundo o
metadado ESRI) e <out>/inventario.csv. Contrato em spec_download_patches.md.
"""
import argparse
import csv
import json
import math
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
import urllib.parse
import urllib.request
from xml.sax.saxutils import escape

from osgeo import gdal, ogr, osr

gdal.UseExceptions()

ROOT = os.path.dirname(os.path.abspath(__file__))
DEF_SHP = os.path.join(ROOT, 'dados', '01_conjunto_teste_shp', '01_conjunto_teste.shp')
DEF_OUT = os.path.join(ROOT, 'dados', 'imagens_wayback')
DEF_CACHE = os.path.join(ROOT, 'dados', '.tile_cache')

CONFIG_URL = 'https://s3-us-west-2.amazonaws.com/config.maptiles.arcgis.com/waybackconfig.json'
TILEMAP_URL = 'https://wayback.maptiles.arcgis.com/arcgis/rest/services/World_Imagery/MapServer/tilemap'
TILE_URL = ('https://wayback.maptiles.arcgis.com/arcgis/rest/services/World_Imagery/WMTS/1.0.0/'
            'default028mm/MapServer/tile/{rel}/${{z}}/${{y}}/${{x}}')
USER_AGENT = 'brazil_erosion-wayback/1.0'
WEB_MERC_HALF = 20037508.342789244
MIN_STDDEV = 8.0          # abaixo disso em todas as bandas = imagem vazia/placeholder
MIN_ZOOM = 12


# ----------------------------------------------------------------- HTTP
def get_json(url, retries=5):
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    for k in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                j = json.load(r)
            if isinstance(j, dict) and 'error' in j:   # ArcGIS devolve erro com HTTP 200
                raise RuntimeError(j['error'])
            return j
        except Exception:
            if k == retries - 1:
                raise
            time.sleep(3 * 2 ** k)


# ----------------------------------------------------------------- Wayback
def load_releases():
    """Lista de releases do mais novo para o mais antigo: dicts com id, date, meta_url."""
    cfg = get_json(CONFIG_URL)
    rels = []
    for k, v in cfg.items():
        m = re.search(r'(\d{4}-\d{2}-\d{2})', v.get('itemTitle', ''))
        if m:
            rels.append({'id': int(k), 'date': m.group(1),
                         'meta_url': v.get('metadataLayerUrl')})
    rels.sort(key=lambda r: r['date'], reverse=True)
    return rels


def tile_xy(lon, lat, z):
    n = 2 ** z
    x = int((lon + 180.0) / 360.0 * n)
    y = int((1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n)
    return x, y


def tile_block(bb3857, z):
    """(top, left, height, width) dos tiles que cobrem o bbox em EPSG:3857."""
    size = 2 * WEB_MERC_HALF / 2 ** z
    xmin, ymin, xmax, ymax = bb3857
    left = int((xmin + WEB_MERC_HALF) // size)
    right = int((xmax + WEB_MERC_HALF) // size)
    top = int((WEB_MERC_HALF - ymax) // size)
    bottom = int((WEB_MERC_HALF - ymin) // size)
    return top, left, bottom - top + 1, right - left + 1


def tilemap(rel_id, z, top, left, h, w):
    return get_json(f'{TILEMAP_URL}/{rel_id}/{z}/{top}/{left}/{h}/{w}')


def find_max_zoom(rel_id, lon, lat, zmax):
    for z in range(zmax, MIN_ZOOM - 1, -1):
        x, y = tile_xy(lon, lat, z)
        if tilemap(rel_id, z, y, x, 1, 1)['data'][0] == 1:
            return z
    return None


def distinct_versions(rels, block, z):
    """Percorre os releases do mais novo ao mais antigo pulando os que não mudam
    nenhum tile do bloco. Retorna [(release, tupla_select)] — uma por imagem distinta."""
    idx = {r['id']: i for i, r in enumerate(rels)}
    out, seen, i = [], set(), 0
    while i < len(rels):
        rel = rels[i]
        tm = tilemap(rel['id'], z, *block)
        data = tm.get('data', [])
        sel = tm.get('select') or [rel['id']] * len(data)
        if not any(data):
            i += 1
            continue
        key = tuple(sel)
        if key not in seen:
            seen.add(key)
            out.append((rel, key))
        # estado é o mesmo enquanto a data do release >= data do select mais novo
        newest = min(idx.get(s, i) for s in sel)
        i = max(i, newest) + 1
    return out


def capture_metadata(rel, lon, lat, z):
    """Data/resolução/fonte da imagem no ponto para o release.

    Tenta a camada do zoom (23-z) e, se vazia, as camadas mais grossas. Retorna {}
    só quando o ponto genuinamente não tem metadado; erro de rede é propagado
    (depois das tentativas de get_json) para não gerar nome errado em silêncio.
    """
    if not rel['meta_url']:
        return {}
    q = urllib.parse.urlencode({
        'geometry': f'{lon},{lat}', 'geometryType': 'esriGeometryPoint', 'inSR': 4326,
        'spatialRel': 'esriSpatialRelIntersects', 'returnGeometry': 'false', 'f': 'json',
        'outFields': 'SRC_DATE,SRC_RES,SRC_ACC,NICE_NAME,NICE_DESC'})
    for layer in range(min(max(23 - z, 0), 13), 14):
        j = get_json(f"{rel['meta_url']}/{layer}/query?{q}")
        if 'error' in j:
            raise RuntimeError(f"metadado release {rel['id']}: {j['error']}")
        if j.get('features'):
            return j['features'][0]['attributes']
    return {}


# ----------------------------------------------------------------- geometria
def srs(epsg):
    s = osr.SpatialReference()
    s.ImportFromEPSG(epsg)
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


def utm_epsg(lon, lat):
    zone = int((lon + 180.0) / 6.0) + 1
    return (32600 if lat >= 0 else 32700) + zone


def buffer_bbox_3857(lon, lat, buffer_m):
    """Buffer em metros no UTM do ponto, bbox reprojetado para EPSG:3857."""
    utm = srs(utm_epsg(lon, lat))
    pt = ogr.CreateGeometryFromWkt(f'POINT ({lon} {lat})')
    pt.AssignSpatialReference(srs(4326))
    pt.TransformTo(utm)
    buf = pt.Buffer(buffer_m, 30)
    buf.TransformTo(srs(3857))
    xmin, xmax, ymin, ymax = buf.GetEnvelope()
    return xmin, ymin, xmax, ymax


# ----------------------------------------------------------------- download
def wms_xml(rel_id, z, cache_dir):
    url = TILE_URL.format(rel=rel_id)
    return f"""<GDAL_WMS>
  <Service name="TMS"><ServerUrl>{escape(url)}</ServerUrl></Service>
  <DataWindow>
    <UpperLeftX>-{WEB_MERC_HALF}</UpperLeftX><UpperLeftY>{WEB_MERC_HALF}</UpperLeftY>
    <LowerRightX>{WEB_MERC_HALF}</LowerRightX><LowerRightY>-{WEB_MERC_HALF}</LowerRightY>
    <TileLevel>{z}</TileLevel><TileCountX>1</TileCountX><TileCountY>1</TileCountY>
    <YOrigin>top</YOrigin>
  </DataWindow>
  <Projection>EPSG:3857</Projection>
  <BlockSizeX>256</BlockSizeX><BlockSizeY>256</BlockSizeY>
  <BandsCount>3</BandsCount>
  <MaxConnections>4</MaxConnections>
  <Timeout>60</Timeout>
  <UserAgent>{USER_AGENT}</UserAgent>
  <ZeroBlockHttpCodes>204,404</ZeroBlockHttpCodes>
  <ZeroBlockOnServerException>true</ZeroBlockOnServerException>
  <Cache><Path>{escape(cache_dir)}</Path></Cache>
</GDAL_WMS>"""


def image_is_empty(path):
    ds = gdal.Open(path)
    try:
        return all(ds.GetRasterBand(i).ComputeStatistics(False)[3] < MIN_STDDEV
                   for i in range(1, ds.RasterCount + 1))
    finally:
        ds = None


def download(rel_id, z, bb3857, out_path, cache_dir):
    res = 2 * WEB_MERC_HALF / (256 * 2 ** z)
    xmin, ymin, xmax, ymax = bb3857
    src = gdal.Open(wms_xml(rel_id, z, cache_dir))
    gdal.Translate(out_path, src, options=gdal.TranslateOptions(
        format='GTiff', projWin=(xmin, ymax, xmax, ymin), projWinSRS='EPSG:3857',
        xRes=res, yRes=res, resampleAlg='bilinear',
        creationOptions=['COMPRESS=DEFLATE', 'TILED=YES']))
    src = None
    if image_is_empty(out_path):
        os.remove(out_path)
        return False
    return True


def tag(out_path, name, attrs, extra):
    ds = gdal.Open(out_path, gdal.GA_Update)
    for i, suf in enumerate(('R', 'G', 'B', 'A')[:ds.RasterCount], start=1):
        ds.GetRasterBand(i).SetDescription(f'{name}_{suf}')
    md = {'PONTO': name}
    md.update({k: '' if v is None else str(v) for k, v in attrs.items()})
    md.update({k: str(v) for k, v in extra.items()})
    ds.SetMetadata(md)
    ds = None


# ----------------------------------------------------------------- pontos
def safe(s):
    return ''.join(c if c.isalnum() or c in '-_.' else '_' for c in str(s).strip())


def read_points(shp, id_field, name_fields):
    ds = ogr.Open(shp)
    if ds is None:
        sys.exit(f'Shapefile inválido: {shp}')
    lyr = ds.GetLayer()
    src_srs = lyr.GetSpatialRef().Clone() if lyr.GetSpatialRef() else srs(4326)
    src_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    to4326 = osr.CoordinateTransformation(src_srs, srs(4326))
    pts = []
    for f in lyr:
        g = f.GetGeometryRef().Clone()
        if g.GetGeometryCount() > 0:      # multiponto -> primeiro ponto
            g = g.GetGeometryRef(0).Clone()
        g.Transform(to4326)
        attrs = f.items()
        pid = attrs.get(id_field, f.GetFID())
        parts = [str(attrs[n]) for n in name_fields if attrs.get(n) not in (None, '')]
        pts.append({'id': pid, 'name': safe('_'.join(parts) or pid),
                    'lon': g.GetX(), 'lat': g.GetY(), 'attrs': attrs})
    return pts


# ----------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--shp', default=DEF_SHP)
    ap.add_argument('--out', default=DEF_OUT)
    ap.add_argument('--cache', default=DEF_CACHE)
    ap.add_argument('--buffer', type=float, default=300.0, help='raio em metros')
    ap.add_argument('--id-field', default='id')
    ap.add_argument('--name-fields', nargs='+', default=['id'])
    ap.add_argument('--max-zoom', type=int, default=19)
    ap.add_argument('--ids', nargs='+', help='processar só estes ids')
    ap.add_argument('--dry-run', action='store_true', help='só lista as versões')
    ap.add_argument('--all-versions', action='store_true',
                    help='mantém versões com a mesma data de captura (sufixo _r<release>)')
    ap.add_argument('--workers', type=int, default=4, help='consultas de metadado em paralelo')
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    rels = load_releases()
    print(f'{len(rels)} releases Wayback ({rels[-1]["date"]} .. {rels[0]["date"]})')

    pts = read_points(a.shp, a.id_field, a.name_fields)
    if a.ids:
        pts = [p for p in pts if str(p['id']) in set(a.ids)]

    inv_path = os.path.join(a.out, 'inventario.csv')
    cols = ['id', 'arquivo', 'data_captura', 'release', 'release_data', 'zoom',
            'res_m', 'fonte', 'sensor', 'status']
    rows = []
    for p in pts:
        lon, lat = p['lon'], p['lat']
        try:
            bb = buffer_bbox_3857(lon, lat, a.buffer)
            z = find_max_zoom(rels[0]['id'], lon, lat, a.max_zoom)
            if z is None:
                raise RuntimeError('sem tiles no ponto')
            versions = distinct_versions(rels, tile_block(bb, z), z)
        except Exception as e:
            print(f'[ERRO] id={p["id"]}: {e}')
            rows.append({'id': p['id'], 'status': f'erro: {e}'})
            continue
        print(f'id={p["id"]}: zoom {z}, {len(versions)} versões distintas')

        try:
            with ThreadPoolExecutor(a.workers) as ex:
                mds = list(ex.map(lambda v: capture_metadata(v[0], lon, lat, z), versions))
        except Exception as e:
            print(f'[ERRO] id={p["id"]}: {e}')
            rows.append({'id': p['id'], 'status': f'erro: {e}'})
            continue
        used = set()
        for (rel, _), md in zip(versions, mds):
            sd = str(md.get('SRC_DATE') or '')
            date = f'{sd[:4]}-{sd[4:6]}-{sd[6:8]}' if len(sd) == 8 else f'rel{rel["date"]}'
            fname = f'{p["name"]}_{date}'
            if fname in used:                 # mesma data de captura, versão diferente
                if not a.all_versions:
                    continue                  # fica a versão mais nova dessa captura
                fname += f'_r{rel["id"]}'
            used.add(fname)
            out_path = os.path.join(a.out, fname + '.tif')
            row = {'id': p['id'], 'arquivo': os.path.basename(out_path), 'data_captura': date,
                   'release': rel['id'], 'release_data': rel['date'], 'zoom': z,
                   'res_m': md.get('SRC_RES', ''), 'fonte': md.get('NICE_DESC', ''),
                   'sensor': md.get('NICE_NAME', '')}
            if a.dry_run:
                row['status'] = 'dry-run'
            else:
                try:
                    ok = download(rel['id'], z, bb, out_path, a.cache)
                    if ok:
                        tag(out_path, p['name'], p['attrs'],
                            {'DATA_CAPTURA': date, 'WAYBACK_RELEASE': rel['id'],
                             'WAYBACK_DATA': rel['date'], 'ZOOM': z,
                             'FONTE': row['fonte'], 'SENSOR': row['sensor'],
                             'SRC_RES': row['res_m']})
                    row['status'] = 'ok' if ok else 'vazia'
                except Exception as e:
                    row['status'] = f'erro: {e}'
            rows.append(row)
            print(f'   {row["status"]:7s} {row["arquivo"]}  (release {rel["date"]}, {row["sensor"]})')

    with open(inv_path, 'w', newline='', encoding='utf-8') as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter=';')
        w.writeheader()
        w.writerows(rows)
    n_ok = sum(r.get('status') == 'ok' for r in rows)
    print(f'\nConcluído: {n_ok} imagens. Inventário: {inv_path}')


if __name__ == '__main__':
    main()
