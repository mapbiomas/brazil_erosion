# Spec — Recorte de patches RGB em torno de pontos de erosão (voçorocas)

Versão: 2026-12-02 · Scripts: `download_ESRI_patchs.py` (seções 2–10, imagem atual via QGIS) e
`download_wayback_patches.py` (seção 11, série histórica ESRI Wayback)

## 1. Objetivo

Para cada ponto de erosão (voçoroca/ravina) mapeado em shapefile, gerar um patch RGB
georreferenciado (GeoTIFF) cobrindo um buffer de `BUFFER_M` metros ao redor do ponto.
Os patches servem para curadoria visual e como dataset de ML.

## 2. Ambiente

- Roda **dentro do QGIS 3.x** (Console Python ou Editor de scripts). Depende de `qgis.core`
  e `osgeo.gdal`/`osr` (GDAL embutido no QGIS do Arch).
- A camada RGB precisa estar carregada no projeto QGIS (exceto se a fonte for XYZ, que é
  baixada direto via GDAL a partir da URL da camada).
- O script chama `main()` no fim do arquivo: importar o módulo executa o processamento.

## 3. Entrada

Shapefile de pontos, CRS EPSG:4326 (`dados/01_conjunto_teste_shp/01_conjunto_teste.shp`, 21 pontos).

Campos (22): `id` (int, chave), `id_rep`, `rav_voc`, `data_map`, `fonte`, `img_map`, `img_cur`,
`data_img`, `latitude`, `longitude` (texto), `data_cur`, `curador`, `obs`, `bioma`, `estado`,
`municipio`, `class_solo`, `class_form`, `titulo`, `ano_mapeam` (int), `id_municip`, `id_estado` (int).

Contratos:
- Geometria ponto (multiparte é convertida para simples).
- Campo id resolvido na ordem: `ID_FIELD`, `id`, `ID`, `Id`, `ID_1`, `fid`; se nenhum, usa o FID.
- `latitude`/`longitude` são texto e **não** são usados — a geometria é a fonte da posição.

## 4. Configuração (bloco CONFIGURAÇÃO)

| Parâmetro | Default | Efeito |
|---|---|---|
| `SHP_PATH` | caminho absoluto do shp | entrada; `OUT_DIR` e `TILE_CACHE_DIR` derivam dele |
| `BUFFER_M` | 300.0 | raio do buffer em metros (aplicado em UTM) |
| `ID_FIELD` | `'id'` | campo id preferencial |
| `OUT_DIR` | `<dir do shp>/imagens` | saída |
| `RASTER_LAYER_NAME` | `None` | nome exato da camada RGB; `None` = primeira raster do projeto |
| `TARGET_SIZE_PX` | `None` | só modo GDAL local: força N×N px (lanczos); `None` = resolução nativa |
| `RENDER_SIZE_PX` | 1024 | só modo RENDER: tamanho do render N×N |
| `NAME_FIELDS` | `['id']` | campos concatenados com `_` no nome do arquivo e das bandas |
| `ZOOM_FALLBACK_STEPS` | 3 | modo XYZ: tenta `zmax` até `zmax-3` |
| `MIN_STDDEV` | 8.0 | modo XYZ: abaixo disso em todas as bandas, imagem = vazia/placeholder |
| `TILE_CACHE_DIR` | `<dir do shp>/.tile_cache` | cache de tiles do GDAL_WMS |

## 5. Geometria do recorte (canônico)

1. Ponto → EPSG:4326 (se o shp não estiver nele).
2. Zona UTM pela longitude: `zone = int((lon+180)/6)+1`; EPSG `326zz` (lon ≥ 0) ou `327zz` (lon < 0).
   Atenção: a escolha usa o sinal da **longitude**, não o hemisfério; para o Brasil (lon < 0)
   resulta sempre em 327zz (UTM Sul), o que é correto para quase todo o território, mas
   pontos ao norte do Equador (RR, AP, norte do AM/PA) caem em UTM Sul com falso norte de 10 000 km —
   o buffer continua métrico e correto, só o EPSG é atípico.
3. Buffer de `BUFFER_M` em UTM (30 segmentos/quadrante) → bounding box → EPSG:4326.
4. O bbox 4326 é reprojetado para o CRS do modo de captura.

Nunca bufferizar em graus (EPSG:4326 direto): 300 "graus" gera recorte inválido.

## 6. Modos de captura (decididos pela fonte da camada RGB)

| Condição | Modo | Saída |
|---|---|---|
| `os.path.exists(source)` | **GDAL local** — `gdal.Translate` com `projWin` em 4326 | CRS do raster de origem, resolução nativa (ou `TARGET_SIZE_PX`) |
| source com `type=xyz` e `url` | **XYZ download** — XML `GDAL_WMS`/TMS gerado da URL, `gdal.Translate` em EPSG:3857 com `res = 2·20037508.34/(256·2^z)` | EPSG:3857, resolução do zoom usado; fallback de zoom se vazia |
| outros (WMS etc.) | **RENDER** — `QgsMapRendererSequentialJob` para PNG, depois GeoTIFF | EPSG:3857, `RENDER_SIZE_PX`², extent = `ms.visibleExtent()` |

Teste vazio (XYZ): `ComputeStatistics` por banda; se todas as bandas têm `std < MIN_STDDEV`,
tenta próximo zoom menor. Esgotados os zooms, remove o arquivo e lança erro.

Exemplo observado: ESRI World Imagery, buffer 300 m, lat ~-4.3 → patch 505×506 px, EPSG:3857.

## 7. Saída

- `OUT_DIR/<nome>.tif` — GeoTIFF, `COMPRESS=DEFLATE`, `TILED=YES`, georreferenciado.
- `<nome>` = valores de `NAME_FIELDS` unidos por `_`, saneados (só alfanumérico e `-_.`);
  se vazios, usa o id/FID.
- Bandas descritas como `<nome>_R`, `<nome>_G`, `<nome>_B` (e `_A` se houver).
- Metadados do dataset: `PONTO=<nome>` + todos os atributos do ponto (string; `None` → `''`).
- `*.tif.aux.xml` são criados pelo GDAL (estatísticas) — subproduto, pode ser ignorado.
- `OUT_DIR/falhas.csv` (`id;erro`, separador `;`) só se houve falha.
- Arquivos existentes são sobrescritos sem aviso.

## 8. Erros

- Erro por ponto é capturado, registrado em `falhas.csv` e o loop continua.
- Shapefile inválido ou nenhuma camada raster: mensagem e `return`, nada é gerado.

## 9. Pendências conhecidas

- `SHP_PATH` aponta para `/mnt/Almacen/mapbiomas/vosorocas/...`, não para este repositório
  (`brazil_erosion/dados/01_conjunto_teste_shp/`). Imagens versionadas fora do git: ficam em `dados/imagens/` (Drive, ver README), mas o default de `OUT_DIR` gera em `<dir do shp>/imagens`. Ajustar antes de rodar.
- Modo GDAL local com `TARGET_SIZE_PX=None` usa `resampleAlg='near'`.
- Tiles Google/ESRI: uso acadêmico/pessoal. Para laudo, usar ortofoto oficial (modo GDAL local).
- `download_ESRI_patchs.py` não tem versão standalone; para ESRI, `download_wayback_patches.py` já roda sem QGIS.

## 10. Critério de aceite

Rodar sobre `dados/01_conjunto_teste_shp` produz 21 `.tif` (`1.tif`..`21.tif`), cada um:
georreferenciado, centrado no ponto (±1 px), cobrindo ≥ 600 m × 600 m, 3 bandas com
descrição `<id>_R/G/B`, metadado `id` igual ao nome, e sem `falhas.csv`.

## 11. Série histórica — `download_wayback_patches.py`

Baixa, por ponto, uma imagem para cada **data de captura distinta** disponível no
ESRI World Imagery Wayback. Roda fora do QGIS (Python + `osgeo` gdal/ogr/osr, stdlib).

### 11.1 Fontes (endpoints públicos ESRI)

| Uso | URL |
|---|---|
| lista de releases | `https://s3-us-west-2.amazonaws.com/config.maptiles.arcgis.com/waybackconfig.json` (id → `itemTitle` com data, `metadataLayerUrl`) |
| tilemap | `https://wayback.maptiles.arcgis.com/arcgis/rest/services/World_Imagery/MapServer/tilemap/{rel}/{z}/{row}/{col}/{h}/{w}` |
| tiles | `.../World_Imagery/WMTS/1.0.0/default028mm/MapServer/tile/{rel}/{z}/{y}/{x}` (ordem **y/x**) |
| metadado | `{metadataLayerUrl}/{23-z}/query?geometry=lon,lat&...` → `SRC_DATE`, `SRC_RES`, `NICE_NAME`, `NICE_DESC` |

IDs de release **não** são cronológicos: ordenar pela data em `itemTitle`.
Release = data de publicação do mosaico ≠ data de captura da imagem.

### 11.2 Algoritmo por ponto

1. Bbox: buffer `--buffer` m em UTM (zona pela longitude, hemisfério pela **latitude**) → EPSG:3857.
2. Zoom: maior `z ≤ --max-zoom` com `tilemap(...)/1/1` `data=[1]` no release mais recente
   (ex.: z17 ≈ 1,19 m/px no Maranhão; z18 sem tile).
3. Versões distintas: bloco de tiles que cobre o bbox; do release mais novo ao mais antigo,
   `tilemap` do bloco devolve `select` = release em que cada tile mudou pela última vez.
   Chave da versão = tupla de `select`. Salta direto para o primeiro release com data
   anterior ao `select` mais novo — nº de requisições ≈ nº de versões.
   Blocos com `data` todo zero são pulados.
4. Data de captura: metadado no **ponto central**, camada `23-z` e, se vazia, as camadas mais
   grossas até 13. Sem metadado em nenhuma → `rel<data_release>`. Erro de rede/serviço (inclusive
   `{"error":...}` com HTTP 200) é repetido 5× com backoff e, se persistir, o ponto vai para o
   inventário como `erro:` — nunca cai em silêncio no nome `rel...`.
5. Dedup: por padrão uma imagem por data de captura (fica a versão mais nova, que pode ter
   ajuste de cor/vizinhança); `--all-versions` mantém todas com sufixo `_r<release>`.
6. Download: GDAL_WMS/TMS no release, resolução do zoom, `bilinear`, DEFLATE; descarta se
   todas as bandas têm `std < 8` (placeholder).

### 11.3 Saída

- `dados/imagens_wayback/<nome>_<AAAA-MM-DD>.tif` — EPSG:3857, 3 bandas `<nome>_R/G/B`.
  `<nome>` vem de `--name-fields` (default `id`).
- Metadados GeoTIFF: atributos do ponto + `PONTO`, `DATA_CAPTURA`, `WAYBACK_RELEASE`,
  `WAYBACK_DATA`, `ZOOM`, `FONTE`, `SENSOR`, `SRC_RES`.
- `inventario.csv` (`;`): `id;arquivo;data_captura;release;release_data;zoom;res_m;fonte;sensor;status`
  com `status` ∈ `ok`, `vazia`, `dry-run`, `erro: ...`.
- Cache de tiles em `dados/.tile_cache`.

### 11.4 Limitações

- Data de captura refere-se ao centro; bordas do patch podem ser mosaico de outra data.
- Todas as versões no mesmo zoom do release mais recente; se um release antigo não tiver
  esse zoom, a imagem sai vazia (`status=vazia`).
- ~1 min por ponto (dominado pelas consultas de metadado, paralelizadas com `--workers`, default 4).
- Não rodar duas instâncias na mesma pasta de saída: o `inventario.csv` é reescrito no fim e
  sobrescreve o da outra execução.

### 11.5 Exemplo verificado (ponto 1, Buriticupu-MA)

z17, 12 versões no Wayback → 6 capturas: 2003-06-29 (GeoEye), 2015-07-12, 2017-06-24,
2018-06-12, 2018-12-06, 2022-06-07. Patches 504×507 px, visualmente distintos
(evolução da voçoroca).
