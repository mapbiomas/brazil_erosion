# -**- coding: utf-8 -**-
import os
from urllib.parse import parse_qs
from xml.sax.saxutils import escape
from osgeo import gdal, osr
from qgis.core import (QgsProject, QgsVectorLayer, QgsRasterLayer,
                       QgsCoordinateTransform, QgsCoordinateReferenceSystem,
                       QgsGeometry, QgsRectangle, QgsPointXY,
                       QgsMapSettings, QgsMapRendererSequentialJob)
from qgis.PyQt.QtCore import QSize
from qgis.PyQt.QtGui import QColor

# ================== CONFIGURAÇÃO ==================
SHP_PATH   = '/mnt/Almacen/mapbiomas/vosorocas/01_conjunto_teste_shp/01_conjunto_teste.shp'
BUFFER_M   = 300.0
ID_FIELD   = 'id'
OUT_DIR    = os.path.join(os.path.dirname(SHP_PATH), 'imagens')

# >>> ALTERE AQUI: nome exato da camada RGB como aparece no painel de camadas <<<
# Exemplos: 'ESRI World Imagery', 'Google Satellite', 'ortofoto_2024.tif'
# Se None, tenta auto-detectar a primeira camada raster do projeto
RASTER_LAYER_NAME = None  # <<< COLOQUE O NOME AQUI, ex: 'ESRI World Imagery'

TARGET_SIZE_PX = None
RENDER_SIZE_PX = 1024

# Campo(s) do shp usados no nome do arquivo e no nome das bandas.
# Ex.: ['id'] -> 1.tif, bandas '1_R','1_G','1_B'
#      ['id', 'municipio'] -> 1_Buriticupu.tif, bandas '1_Buriticupu_R', ...
NAME_FIELDS = ['id']

# Download direto dos tiles (XYZ) via GDAL, sem depender do que o visor do QGIS
# já carregou. Se a imagem vier vazia/placeholder, tenta zooms menores.
ZOOM_FALLBACK_STEPS = 3      # tenta zmax, zmax-1, ..., zmax-3
MIN_STDDEV = 8.0             # abaixo disso a imagem é considerada vazia/placeholder
TILE_CACHE_DIR = os.path.join(os.path.dirname(SHP_PATH), '.tile_cache')
# ==================================================

EPSG4326 = QgsCoordinateReferenceSystem('EPSG:4326')
EPSG3857 = QgsCoordinateReferenceSystem('EPSG:3857')


def utm_epsg(lon):
    zone = int((lon + 180.0) / 6.0) + 1
    return 32600 + zone if lon >= 0 else 32700 + zone


def make_transform(src, dst):
    return QgsCoordinateTransform(QgsCoordinateReferenceSystem(src),
                                  QgsCoordinateReferenceSystem(dst),
                                  QgsProject.instance())


def resolve_id_field(layer):
    for cand in (ID_FIELD, 'id', 'ID', 'Id', 'ID_1', 'fid'):
        if layer.fields().lookupField(cand) != -1:
            return cand
    return None


def buffer_extent_4326(pt_xy, crs_src):
    pt4326 = pt_xy if crs_src == EPSG4326 else make_transform(crs_src, 'EPSG:4326').transform(pt_xy)
    epsg_utm = utm_epsg(pt4326.x())
    pt_utm = make_transform(crs_src, f'EPSG:{epsg_utm}').transform(pt_xy)
    geom_utm = QgsGeometry.fromPointXY(pt_utm)
    buf = geom_utm.buffer(BUFFER_M, 30)
    bb_utm = buf.boundingBox()
    bb_4326 = make_transform(f'EPSG:{epsg_utm}', 'EPSG:4326').transform(bb_utm)
    return bb_4326


def capture_gdal(raster_path, bb_4326, out_path):
    ds = gdal.Open(raster_path, gdal.GA_ReadOnly)
    if ds is None:
        raise RuntimeError('GDAL não abriu o raster local.')
    projwin = (bb_4326.xMinimum(), bb_4326.yMaximum(),
               bb_4326.xMaximum(), bb_4326.yMinimum())
    opts = gdal.TranslateOptions(
        format='GTiff',
        projWin=projwin,
        projWinSRS='EPSG:4326',
        creationOptions=['COMPRESS=DEFLATE', 'TILED=YES', 'BIGTIFF=IF_SAFER'],
        width=TARGET_SIZE_PX, height=TARGET_SIZE_PX,
        resampleAlg='lanczos' if TARGET_SIZE_PX else 'near',
    )
    out = gdal.Translate(out_path, ds, options=opts)
    out.FlushCache(); out = None; ds = None


def capture_render(layer, bb_4326, out_path):
    rect3857 = make_transform('EPSG:4326', 'EPSG:3857').transform(bb_4326)
    ms = QgsMapSettings()
    ms.setLayers([layer])
    ms.setDestinationCrs(EPSG3857)
    ms.setExtent(QgsRectangle(rect3857.xMinimum(), rect3857.yMinimum(),
                              rect3857.xMaximum(), rect3857.yMaximum()))
    ms.setOutputSize(QSize(RENDER_SIZE_PX, RENDER_SIZE_PX))
    ms.setBackgroundColor(QColor(0, 0, 0))
    job = QgsMapRendererSequentialJob(ms)
    job.start(); job.waitForFinished()
    img = job.renderedImage()

    tmp_png = out_path + '.tmp.png'
    if not img.save(tmp_png, 'PNG'):
        raise RuntimeError('Falha ao salvar PNG temporário.')

    # QgsMapSettings ajusta extent ao aspecto da imagem: usar extent real renderizado
    rect3857 = ms.visibleExtent()
    px_w = rect3857.width() / img.width()
    px_h = rect3857.height() / img.height()
    src = gdal.Open(tmp_png)
    drv = gdal.GetDriverByName('GTiff')
    dst = drv.CreateCopy(out_path, src, options=['COMPRESS=DEFLATE', 'TILED=YES'])
    dst.SetGeoTransform([rect3857.xMinimum(), px_w, 0,
                         rect3857.yMaximum(), 0, -px_h])
    srs = osr.SpatialReference(); srs.ImportFromEPSG(3857)
    dst.SetProjection(srs.ExportToWkt())
    dst.FlushCache(); dst = None; src = None
    os.remove(tmp_png)


def parse_xyz_source(src):
    """Extrai url/zmax de uma fonte XYZ do QGIS. Retorna (url, zmax) ou (None, None)."""
    q = parse_qs(src)
    if q.get('type', [''])[0] != 'xyz' or 'url' not in q:
        return None, None
    zmax = int(q.get('zmax', ['19'])[0] or 19)
    return q['url'][0], zmax


def xyz_gdal_xml(url, zmax):
    gdal_url = (url.replace('{x}', '${x}').replace('{y}', '${y}')
                   .replace('{z}', '${z}'))
    return f"""<GDAL_WMS>
  <Service name="TMS"><ServerUrl>{escape(gdal_url)}</ServerUrl></Service>
  <DataWindow>
    <UpperLeftX>-20037508.34</UpperLeftX><UpperLeftY>20037508.34</UpperLeftY>
    <LowerRightX>20037508.34</LowerRightX><LowerRightY>-20037508.34</LowerRightY>
    <TileLevel>{zmax}</TileLevel><TileCountX>1</TileCountX><TileCountY>1</TileCountY>
    <YOrigin>top</YOrigin>
  </DataWindow>
  <Projection>EPSG:3857</Projection>
  <BlockSizeX>256</BlockSizeX><BlockSizeY>256</BlockSizeY>
  <BandsCount>3</BandsCount>
  <MaxConnections>4</MaxConnections>
  <Timeout>60</Timeout>
  <UserAgent>Mozilla/5.0 (QGIS)</UserAgent>
  <ZeroBlockHttpCodes>204,404</ZeroBlockHttpCodes>
  <ZeroBlockOnServerException>true</ZeroBlockOnServerException>
  <Cache><Path>{escape(TILE_CACHE_DIR)}</Path></Cache>
</GDAL_WMS>"""


def image_is_empty(path):
    ds = gdal.Open(path)
    try:
        for i in range(1, ds.RasterCount + 1):
            _, _, _, std = ds.GetRasterBand(i).ComputeStatistics(False)
            if std >= MIN_STDDEV:
                return False
        return True
    finally:
        ds = None


def capture_xyz(url, zmax, bb_4326, out_path):
    """Baixa os tiles direto do servidor. Retorna o zoom usado."""
    rect = make_transform('EPSG:4326', 'EPSG:3857').transform(bb_4326)
    src = gdal.Open(xyz_gdal_xml(url, zmax))
    if src is None:
        raise RuntimeError('GDAL não abriu a fonte XYZ.')
    try:
        for z in range(zmax, max(zmax - ZOOM_FALLBACK_STEPS, 0) - 1, -1):
            res = 2 * 20037508.342789244 / (256 * 2 ** z)
            opts = gdal.TranslateOptions(
                format='GTiff',
                projWin=(rect.xMinimum(), rect.yMaximum(),
                         rect.xMaximum(), rect.yMinimum()),
                projWinSRS='EPSG:3857',
                xRes=res, yRes=res,
                resampleAlg='bilinear',
                creationOptions=['COMPRESS=DEFLATE', 'TILED=YES'],
            )
            out = gdal.Translate(out_path, src, options=opts)
            if out is None:
                raise RuntimeError(gdal.GetLastErrorMsg() or 'gdal.Translate falhou')
            out.FlushCache(); out = None
            if not image_is_empty(out_path):
                return z
            print(f'      zoom {z}: imagem vazia/placeholder, tentando zoom menor...')
        os.remove(out_path)
        raise RuntimeError(f'sem imagem válida nos zooms {zmax}..{zmax - ZOOM_FALLBACK_STEPS}')
    finally:
        src = None


def make_name(feat, fallback):
    parts = []
    for f in NAME_FIELDS:
        if feat.fields().lookupField(f) != -1 and feat[f] not in (None, ''):
            parts.append(str(feat[f]).strip())
    name = '_'.join(parts) if parts else str(fallback)
    return ''.join(c if c.isalnum() or c in '-_.' else '_' for c in name)


def tag_bands(out_path, name, feat):
    """Nomeia as bandas com o nome do ponto e grava os atributos como metadados."""
    ds = gdal.Open(out_path, gdal.GA_Update)
    for i, suf in enumerate(('R', 'G', 'B', 'A')[:ds.RasterCount], start=1):
        ds.GetRasterBand(i).SetDescription(f'{name}_{suf}')
    md = {'PONTO': name}
    for fld in feat.fields():
        v = feat[fld.name()]
        md[fld.name()] = '' if v is None else str(v)
    ds.SetMetadata(md)
    ds.FlushCache(); ds = None


def find_raster_layer():
    """Tenta encontrar automaticamente uma camada raster no projeto."""
    if RASTER_LAYER_NAME:
        layers = QgsProject.instance().mapLayersByName(RASTER_LAYER_NAME)
        if layers:
            return layers[0]
        else:
            print(f"AVISO: Camada '{RASTER_LAYER_NAME}' não encontrada.")
            print("Camadas disponíveis:")
            for name, layer in QgsProject.instance().mapLayers().items():
                if isinstance(layer, QgsRasterLayer):
                    print(f"  RASTER: '{name}'")
            return None
    
    # Auto-detectar: pega a primeira camada raster do projeto
    for name, layer in QgsProject.instance().mapLayers().items():
        if isinstance(layer, QgsRasterLayer):
            print(f"Auto-detectado: usando camada raster '{name}'")
            return layer
    
    return None


def main():
    os.makedirs(OUT_DIR, exist_ok=True)

    vl = QgsVectorLayer(SHP_PATH, 'pontos', 'ogr')
    if not vl.isValid():
        print('Shapefile inválido:', SHP_PATH); return
    crs_src = vl.crs()
    id_field = resolve_id_field(vl)
    print('CRS do shp:', crs_src.authid(), '| campo id:', id_field)

    # Encontrar camada RGB
    rgb = find_raster_layer()
    if not rgb:
        print('\nERRO: Nenhuma camada raster encontrada no projeto.')
        print('Soluções:')
        print('  1. Carregue uma camada RGB (GeoTIFF local ou Google/ESRI via QuickMapServices)')
        print('  2. Defina RASTER_LAYER_NAME com o nome exato da camada')
        print('  3. Selecione a camada raster no painel de camadas e rode novamente')
        return

    src = rgb.source()
    is_local = os.path.exists(src)
    xyz_url, xyz_zmax = (None, None) if is_local else parse_xyz_source(src)
    if is_local:
        mode = 'GDAL (raster local)'
    elif xyz_url:
        mode = f'DOWNLOAD XYZ via GDAL (zmax={xyz_zmax})'
    else:
        mode = 'RENDER (WMS/outros)'
    print('Modo de captura:', mode, '| fonte:', src[:80])

    n_ok, n_err = 0, 0
    falhas = []
    for feat in vl.getFeatures():
        pid = feat[id_field] if id_field else feat.id()
        try:
            # ✅ Versão compatível com todas as versões do QGIS 3.x:
            geom = feat.geometry()
            if geom.isMultipart():
                geom = geom.convertToSingleType()
            pt = QgsPointXY(geom.asPoint())
            bb = buffer_extent_4326(pt, crs_src)
            name = make_name(feat, pid)
            out_path = os.path.join(OUT_DIR, f'{name}.tif')
            info = ''
            if is_local:
                capture_gdal(src, bb, out_path)
            elif xyz_url:
                info = f' (zoom {capture_xyz(xyz_url, xyz_zmax, bb, out_path)})'
            else:
                capture_render(rgb, bb, out_path)
            tag_bands(out_path, name, feat)
            n_ok += 1
            print(f'  [ok] {name}{info} -> {out_path}')
        except Exception as e:
            n_err += 1
            falhas.append((pid, str(e)))
            print(f'  [ERRO] id={pid}: {e}')

    if falhas:
        log = os.path.join(OUT_DIR, 'falhas.csv')
        with open(log, 'w', encoding='utf-8') as fh:
            fh.write('id;erro\n')
            for pid, err in falhas:
                fh.write(f'{pid};{err}\n')
        print(f'Falhas registradas em: {log}')
    print(f'\nConcluído. {n_ok} imagens salvas, {n_err} erros. Pasta: {OUT_DIR}')


main()
