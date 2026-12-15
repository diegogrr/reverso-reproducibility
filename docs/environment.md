# Ambiente e comandos

## Análise dos dados arquivados

As instruções de instalação estão no [README](../README.md). A análise usa apenas Python e NumPy. Em um terminal com o ambiente virtual ativo, rode na raiz do repositório.

```sh
python reproduce.py --verify-only
python reproduce.py
```

O primeiro comando confere os hashes, os registros dos ambientes e os estimadores do Criterion. O segundo faz também a análise estatística. Cada execução completa cria uma pasta com os relatórios. Os arquivos da Figura 1 já estão nessa pasta. Para gerar o PDF, execute `tectonic figure.tex` dentro dela. A versão de referência foi Tectonic 0.17.0 com as fontes TeX Gyre e PGFPlots. A primeira compilação pode baixar dependências do TeX.

## Registros TCP da Starlink

A auditoria padrão lê estatísticas derivadas. Para voltar aos pacotes, obtenha o diretório `tcp/` do [conjunto de Cech, Mohan e Ott](https://doi.org/10.14459/2026mp1856124). O script opcional usa Bash, rsync e sha512sum em Linux ou WSL e grava fora do repositório. Escolha um diretório novo com espaço para vários gigabytes.

```sh
DATA="$HOME/starlink-cech"
bash projeto/baixar-cech.sh "$DATA" tcp
python -m pip install pyarrow==23.0.1
python reproduce.py --traces "$DATA"
```

O argumento é o diretório que contém `tcp/`. A rotina independente verifica as contagens de f, g e aberturas para cada k, além dos empates e da permutação em k = 1,5. Para refazer também o CSV original pelo algoritmo de intervalos, use `python projeto/projetar-starlink.py --csv "$DATA/derived.csv" "$DATA/tcp"`. Ao comparar caminhos, trate as barras do Windows e do Linux como equivalentes.

## Novas medições com Docker

A reprodução experimental é opcional. O notebook original usava AMD Ryzen 5 5500U, Docker Desktop e WSL2. A réplica usava três instâncias m7a.large, AMD EPYC 9R14, nas zonas us-east-1a, us-east-1b e us-east-1c, uma por zona. Veja `ambiente.txt` em cada execução. A frequência da CPU não pôde ser fixada. A afinidade foi um núcleo por contêiner. O notebook usou o núcleo 0 e a réplica, o núcleo 1.

O Dockerfile fixa a revisão `afa5481451330460b3a4450b957b377d1573d44a` e parte de Rust 1.98 em Debian Bookworm. As versões observadas foram rustc 1.98.0, CMake 3.25.1 e clang 14.0.6. Imagens-base e pacotes externos podem mudar. Novas compilações podem produzir hashes e tempos diferentes.

Com Docker para contêineres Linux e Bash, construa as imagens antes de medir. A primeira contém as suítes originais. A segunda acrescenta o receptor modificado e a execução intercalada.

```sh
docker build -t quiceh-bench:v1 projeto/docker
docker build -f projeto/docker/Dockerfile.item3 -t quiceh-bench:item3-intercalado projeto/docker
export ITEM3_IMAGE=quiceh-bench:item3-intercalado
bash projeto/medir.sh quic_item3 performance validate
```

Aguarde a máquina ficar ociosa, mantenha a alimentação externa e evite compilações, atualizações e análises simultâneas. O invólucro usa 98% de ociosidade como mínimo no pacote de reprodução. A leitura cobre o ambiente Docker. Confira também a atividade do hospedeiro. Cada comando abaixo inicia uma medição e cria um diretório em `new-runs/`, separado das amostras arquivadas.

```sh
bash projeto/medir.sh initial_cwin_bench performance
bash projeto/medir.sh quic_benchmarks default
bash projeto/medir.sh h3_benchmarks performance
ITEM3_SEED=1 bash projeto/medir.sh quic_item3 performance interleaved
```

O exemplo intercalado usa as 13 condições de 06/12. Para a série ampliada de 08/12, use a ordem exata que consta de `ambiente.txt`. O exemplo B2 abaixo reproduz uma das seis sementes de performance (11 a 16). Para o perfil default, as sementes são 11 a 14.

```sh
series=ordered,swap-1,swap-3,swap-8,swap-17,swap-39,rev-2,hold-1x16,hold-2x16,hold-4x16,hold-8x16,rev-4,rev-13,rev-5,rev-6,rev-8,rev-12,rev-26,hold-4x4,hold-4x8,hold-4x24,hold-4x30
ITEM3_SERIES="$series" ITEM3_SEED=11 ITEM3_ROUNDS=3000 bash projeto/medir.sh quic_item3 performance interleaved
ITEM3_SERIES=ordered,swap-17,hold-8x16,rev-4,rev-13 ITEM3_FIRST=v3 bash projeto/medir.sh quic_item3 performance series
```

No último comando, `ITEM3_FIRST=v1` inverte a ordem do Criterion. Para examinar uma nova execução intercalada, passe a pasta criada a `python projeto/analisar-item3.py`. As medições novas não entram em `reproduce.py`.

### Variações do código

A pasta `projeto/docker/item3/` corresponde às intercaladas, à bateria e à réplica. Os controles de leitura completa de 06/12 usaram `projeto/docker/control/`. As três séries Criterion de 06/12 usaram `projeto/docker/series/`. As duas pastas contêm os arquivos-fonte ou patches registrados nos hashes e o respectivo invólucro de execução. Para reconstruir uma dessas versões, escolha `control` ou `series` em `mode`.

```sh
mode=control
docker build -f "projeto/docker/$mode/Dockerfile.item3" -t "quiceh-bench:$mode" "projeto/docker/$mode"
ITEM3_IMAGE="quiceh-bench:$mode" RUNNER="$mode/run-bench.sh" bash projeto/medir.sh quic_item3 performance "$mode"
```

A análise de EC2 é inteiramente local. O pacote não inclui provisionamento de infraestrutura, credenciais nem acesso a serviços de nuvem.
