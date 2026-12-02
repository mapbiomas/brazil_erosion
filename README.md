# brazil_erosion

brazil erosion module

Recorte de patches RGB georreferenciados (GeoTIFF) em torno de pontos de erosão
(voçorocas/ravinas), via script PyQGIS `download_ESRI_patchs.py`.
Contrato em `spec_download_patches.md`.

Dois scripts:

- `download_ESRI_patchs.py` — PyQGIS, imagem atual da camada RGB carregada no QGIS.
- `download_wayback_patches.py` — Python + GDAL (sem QGIS), baixa **todas as datas
  de captura distintas** do ESRI World Imagery Wayback por ponto (versões publicadas desde 2014; as capturas podem ser mais antigas, ex.: 2003):

  ```bash
  python download_wayback_patches.py              # todos os pontos -> dados/imagens_wayback/
  python download_wayback_patches.py --ids 1 2    # subconjunto
  python download_wayback_patches.py --dry-run    # só lista as datas disponíveis
  ```

  Arquivos `<id>_<AAAA-MM-DD>.tif` (data de captura) + `inventario.csv`.

## Dados

- `dados/01_conjunto_teste_shp/` — shapefile de pontos de teste (21 pontos, EPSG:4326).
- `dados/imagens/` — patches atuais (`<id>.tif`). Não versionado no git.
- `dados/imagens_wayback/` — patches históricos (`<id>_<data>.tif`). Não versionado no git.

As imagens podem ser baixadas em:
https://drive.google.com/drive/folders/1gF8WHcQGgjAlgiOtSB3yHabACgt1d_GN?usp=sharing

Baixe o conteúdo da pasta do Drive para `dados/imagens/`.
