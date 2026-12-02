# brazil_erosion

Mapeamento de **voçorocas** (erosão em sulcos profundos, ravinas e voçorocas) no território
brasileiro, no contexto do MapBiomas.

## Objetivo

Produzir um mapa nacional das áreas com voçorocas, com a data aproximada em que cada uma
aparece e como ela evolui, a partir de amostras curadas, imagens de alta resolução,
dados de relevo e solos e modelos de aprendizado de máquina.

Ideia geral, em duas escalas:

1. **Triagem nacional** (média resolução: Sentinel-2, Planet NICFI, DEM): aponta onde há
   suscetibilidade ou indício de voçoroca. Reduz o Brasil a um conjunto de áreas candidatas.
2. **Refinamento local** (alta resolução, < 1 m): confirma e delimita as voçorocas dentro das
   áreas candidatas e acompanha a evolução no tempo.

## Roteiro

Cada etapa entrega um produto que a seguinte usa. `[x]` = feito, `[~]` = em andamento.

### 1. Base de amostras
- [x] Conjunto de teste: 21 pontos curados em Buriticupu-MA (`dados/01_conjunto_teste_shp`).
- [ ] Protocolo de curadoria: definição operacional de voçoroca × ravina × sulco, campos
      obrigatórios, critérios de confiança.
- [ ] Ampliar amostras positivas para todos os biomas e principais classes de solo e relevo.
- [ ] Amostras negativas, incluindo alvos que se confundem com voçoroca: estradas de terra,
      mineração, cascalheiras, leitos de rio secos, solo exposto agrícola, áreas urbanas.

### 2. Imagens de alta resolução por amostra
- [x] Patch atual por ponto, buffer de 300 m (`download_ESRI_patchs.py`, QGIS).
- [x] Série histórica por ponto, uma imagem por data de captura do ESRI Wayback
      (`download_wayback_patches.py`).
- [x] Download da série para os 21 pontos de teste: 134 imagens, 5 a 10 datas por ponto (1999–2025).
- [ ] Checagem de qualidade: nuvem, desalinhamento entre datas, imagens repetidas.

### 3. Rotulagem
- [ ] Delimitar as voçorocas em polígonos (máscaras) sobre os patches, por data.
- [ ] Registrar a primeira data em que cada voçoroca é visível e a taxa de avanço (área e
      comprimento entre datas).

### 4. Variáveis ambientais
- [ ] Relevo: DEM (Copernicus GLO-30 / ANADEM), declividade, curvatura, área de contribuição,
      índices topográficos (TWI, SPI, LS).
- [ ] Solos (classe e textura), geologia, precipitação e erosividade da chuva.
- [ ] Uso e cobertura MapBiomas e sua transição no tempo (desmatamento, pasto, expansão urbana).
- [ ] Índices espectrais Sentinel-2 / Landsat (solo exposto, NDVI, BSI).

### 5. Modelo de suscetibilidade (escala nacional)
- [ ] Extrair as variáveis da etapa 4 nas amostras (GEE).
- [ ] Treinar o classificador (Random Forest / gradient boosting) e gerar o mapa de
      probabilidade de voçoroca para o Brasil.
- [ ] Definir o limiar e gerar as áreas candidatas (grade de células para refinamento).

### 6. Detecção em alta resolução (escala local)
- [ ] Montar o dataset de segmentação: patches da etapa 2 + máscaras da etapa 3, com
      divisão treino/validação por região, para evitar vazamento espacial.
- [ ] Treinar o modelo de segmentação (ex.: U-Net) e aplicar nas áreas candidatas.
- [ ] Aplicar à série histórica para mapear o surgimento e a evolução das voçorocas.

### 7. Validação
- [ ] Conjunto independente, estratificado por bioma.
- [ ] Métricas: acurácia, precisão, recall, F1 e IoU por bioma e por tamanho de voçoroca.
- [ ] Revisão visual dos erros mais frequentes e reajuste das amostras (voltar à etapa 1).

### 8. Produto final
- [ ] Mapa nacional de voçorocas (polígonos e raster) com data e confiança.
- [ ] Estatísticas por bioma, estado, município, bacia, solo e uso da terra.
- [ ] Publicação: asset GEE, camada MapBiomas, nota metodológica (ATBD).

## Scripts

| Script | O que faz | Ambiente |
|---|---|---|
| `download_ESRI_patchs.py` | patch atual por ponto a partir da camada RGB do QGIS | QGIS 3.x (Console Python) |
| `download_wayback_patches.py` | todas as datas de captura distintas do ESRI Wayback por ponto | Python + GDAL |

```bash
python download_wayback_patches.py              # todos os pontos -> dados/imagens_wayback/
python download_wayback_patches.py --ids 1 2    # subconjunto
python download_wayback_patches.py --dry-run    # só lista as datas disponíveis
```

O Wayback tem versões publicadas desde 2014, mas as capturas podem ser mais antigas
(ex.: 2003). Os arquivos se chamam `<id>_<AAAA-MM-DD>.tif` (data de captura), e o
`inventario.csv` lista o que foi baixado.

Contratos e detalhes: `spec_download_patches.md`. Para uso com Claude Code:
`.claude/skills/erosion-patches/SKILL.md`.

### Instalar GDAL em um venv

Os bindings precisam ter a mesma versão da `libgdal` do sistema:

```bash
source /caminho/do/venv/bin/activate
pip install --upgrade setuptools wheel numpy
pip install --no-build-isolation --no-cache-dir "GDAL[numpy]==$(gdal-config --version)"
```

## Dados

- `dados/01_conjunto_teste_shp/`: pontos de teste (21 pontos, EPSG:4326).
- `dados/imagens/`: patches atuais (`<id>.tif`). Não versionado no git.
- `dados/imagens_wayback/`: patches históricos (`<id>_<data>.tif`). Não versionado no git.

As imagens podem ser baixadas em:
https://drive.google.com/drive/folders/1gF8WHcQGgjAlgiOtSB3yHabACgt1d_GN?usp=sharing

Baixe o conteúdo da pasta do Drive para `dados/imagens/`.

## Observação sobre as imagens ESRI

Tiles do ESRI World Imagery / Wayback servem para curadoria e pesquisa. Antes de usá-los
para treinar modelos ou publicar derivados, confira os termos de uso da ESRI. Para produtos
oficiais, prefira fontes com licença aberta (Sentinel-2, Planet NICFI, ortofotos públicas).

