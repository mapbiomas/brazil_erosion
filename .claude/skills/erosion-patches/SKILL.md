---
name: erosion-patches
description: >
  Use ao codificar ou rodar o recorte de patches RGB georreferenciados em torno de pontos de
  erosão (voçorocas/ravinas) do projeto brazil_erosion: script PyQGIS `download_ESRI_patchs.py`,
  buffer métrico em UTM, captura por raster local (GDAL), tiles XYZ (ESRI/Google via GDAL_WMS)
  ou render do QGIS, série histórica ESRI Wayback (`download_wayback_patches.py`, uma imagem por
  data de captura), nomeação de arquivos/bandas e metadados. Dispara em pedidos como
  "baixar imagens dos pontos", "recortar patches", "gerar dataset de voçorocas",
  "imagens de outros anos", "série temporal", "imagem veio vazia", "mudar buffer/resolução",
  ou erros em `falhas.csv`/`inventario.csv`.
---

# Patches RGB de pontos de erosão

**Leia `spec_download_patches.md` (raiz do repo) antes de mudar código.** Ela define entrada,
parâmetros, modos de captura, formato de saída e critério de aceite. Esta skill diz *como*
trabalhar no script sem quebrar esses contratos.

## Regras inegociáveis

1. **Buffer sempre em metros (UTM), nunca em graus.** Use `buffer_extent_4326`; não bufferizar
   em EPSG:4326 nem em 3857 (distorção de escala ~cos(lat)).
2. **Saída sempre georreferenciada.** GeoTIFF com geotransform + CRS. Nunca print de tela,
   nunca PNG/JPEG sem `.jgw`+`.prj`.
3. **Posição vem da geometria**, não dos campos texto `latitude`/`longitude`.
4. **Um ponto com erro não para o lote**: capturar exceção, registrar em `falhas.csv`, seguir.
5. **Não alterar nome de arquivo/banda/metadados** (`<nome>.tif`, `<nome>_R/G/B`, `PONTO` +
   atributos) sem atualizar a spec — consumidores de ML dependem disso.
6. **Imagem vazia não é sucesso**: no modo XYZ manter o teste `MIN_STDDEV` e o fallback de zoom.

## Ambiente e execução

- Só roda dentro do QGIS 3.x (`qgis.core`). Não dá para testar com `python` puro do sistema;
  validação de saída pode ser feita fora com `gdalinfo` / `osgeo.gdal`.
- Antes de rodar: conferir `SHP_PATH` (hoje aponta para `/mnt/Almacen/mapbiomas/vosorocas/...`)
  e `RASTER_LAYER_NAME`; carregar a camada RGB no projeto.
- QGIS: Complementos → Console Python (Ctrl+Alt+P) → abrir script → Executar.

## Fluxo para mudanças

1. Ler a spec e o bloco CONFIGURAÇÃO.
2. Preferir mudar parâmetro a mudar lógica (buffer, tamanho, zoom, campos do nome).
3. Mudança de lógica: manter funções separadas por modo (`capture_gdal`, `capture_xyz`,
   `capture_render`) e o despacho em `main()` pela fonte da camada.
4. Validar no conjunto de teste `dados/01_conjunto_teste_shp` (21 pontos) contra o critério de aceite
   da spec, p.ex.:
   ```bash
   cd dados/imagens
   for f in *.tif; do gdalinfo "$f" | grep -E 'Size is|Description' ; done
   ```
5. Atualizar `spec_download_patches.md` se contrato (parâmetro, saída, modo) mudou.

## Série histórica (Wayback)

- `download_wayback_patches.py` roda fora do QGIS: `python download_wayback_patches.py [--ids ..] [--dry-run]`.
- Nome do arquivo usa **data de captura** (metadado `SRC_DATE`), nunca a data do release.
- Não iterar os ~200 releases um a um: usar o salto por `select` do tilemap (spec 11.2).
- Testar mudanças com `--ids 1 --dry-run` primeiro (ponto 1 = 6 capturas, 2003→2022).

## Diagnóstico rápido

| Sintoma | Causa provável | Ação |
|---|---|---|
| "Nenhuma camada raster" | camada não carregada / nome errado | carregar ou setar `RASTER_LAYER_NAME` |
| imagem preta/cinza uniforme | tile placeholder ("Map data not yet available") | aumentar `ZOOM_FALLBACK_STEPS` ou reduzir `zmax` |
| `sem imagem válida nos zooms` | região sem cobertura no servidor | usar outra fonte ou raster local |
| recorte gigante / deslocado | buffer em graus ou CRS do shp errado | conferir `.prj` e `buffer_extent_4326` |
| modo RENDER inesperado | fonte não é arquivo nem `type=xyz` (WMS) | ok; ou trocar por camada XYZ para baixar direto |

## Arquivos

```
download_ESRI_patchs.py      # PyQGIS, imagem atual
download_wayback_patches.py  # GDAL puro, série histórica ESRI Wayback
spec_download_patches.md     # contrato
notas.txt                    # notas de uso originais
dados/
  01_conjunto_teste_shp/     # shp de teste (21 pontos, EPSG:4326)
  imagens/                   # patches (<id>.tif) — no .gitignore; cópia no Google Drive (ver README)
  imagens_wayback/           # <id>_<AAAA-MM-DD>.tif + inventario.csv — no .gitignore
.tile_cache/                 # cache GDAL_WMS — no .gitignore
```
