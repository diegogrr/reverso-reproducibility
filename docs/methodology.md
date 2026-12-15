# Métodos e limites de interpretação

## O que se mede

O emissor gera um lote de 202.500 bytes de um stream, com 156 datagramas no VReverso e 155 no QUIC v1. A permutação ocorre antes do trecho cronometrado. A suíte modificada verifica a entrega integral dos bytes e registra as contagens nas linhas `PILOT` de `bench.log`. A suíte original da Figura 3.b tem um limite de 65.532 bytes na primeira leitura do VReverso. Por isso os controles de leitura completa aparecem separadamente.

Uma lacuna existe enquanto faltam dados anteriores ao deslocamento recebido. A fração `g` conta chegadas acima de lacunas. A fração `f` conta quadros que exigem preservação. O índice `R` usa números de sequência segundo a RFC 4737. Nas trocas de vizinhos (`swap`) e inversões de blocos (`rev`), `g = f`. Nas retenções (`hold-NxD`), N datagramas são retidos por D posições. Uma retenção simula a lacuna causada por uma perda sem retransmitir o pacote.

Usam-se medianas do tempo de CPU por lote na mesma execução. Sejam `t1` e `tVR` os tempos do QUIC v1 e do VReverso e `t0` o tempo do VReverso em ordem.

| Medida | Fórmula | Interpretação |
| --- | --- | --- |
| ΔVR | `100 × (tVR/t0 − 1)` | Acréscimo de tempo em relação à entrega em ordem |
| G | `100 × (t1/tVR − 1)` | Ganho de vazão de processamento sobre o QUIC v1 |
| Redução do tempo | `100 × (1 − tVR/t1)` | Medida usada na Figura 3.b original |

Um valor negativo de G indica que o QUIC v1 foi mais rápido. A comparação de ganhos é feita dentro de cada CPU. O experimento não mede vazão de rede.

## Amostragem e decisões de inclusão

As datas do artigo seguem o horário de São Paulo. Os nomes das pastas registram UTC e podem indicar o dia seguinte.

- **31/08 e 03/11.** As duas medições de agosto sob contenção ficam para diagnóstico. Na varredura de novembro, a primeira leitura de tamanho serve de aquecimento na estimativa principal. O relatório independente mostra também a série completa e o subconjunto que cabe na primeira leitura.
- **06/12.** Há quatro controles, três séries do Criterion e seis execuções intercaladas. Faltou memória durante uma série do Criterion. Os dados dessa série foram mantidos, inclusive o ponto assinalado na tabela de métodos. A quarta série prevista foi interrompida. Por perfil, as sementes 1 e 2 usam blocos por variante e a 3 mistura os pares de condição e variante. O regime intercalado foi adotado após observar deriva no Criterion. As 5.000 rodadas por execução incluem 100 descartadas. Uma execução de controle adicional sem estado de saída e ensaios de validação ficaram fora das estimativas e do pacote.
- **08/12.** O arquivo `execucoes.tsv` da bateria identifica cada execução. B1 são quatro séries Criterion, B2 são dez execuções intercaladas de 3.000 rodadas, B3 são seis execuções da janela inicial. B4 são dois controles de energia, separados de B2 mesmo quando as sementes coincidem. A seleção exploratória marca a razão mediana/percentil 1 acima de 1,07. A análise informa também os pares antes da exclusão. A ordem de execução e a atualização do Windows limitam a interpretação.
- **09/12.** O diagnóstico da janela inicial separa as condições L (ociosa), C (compilação concorrente) e E (energia). Só L se soma a B3, totalizando seis repetições por perfil. As medições sob contenção permanecem disponíveis.
- **EC2.** Uma m7a.large com AMD EPYC 9R14 por zona (us-east-1a, 1b e 1c). Em cada máquina, E1 tem duas execuções intercaladas no perfil performance e E2 tem três execuções por perfil da janela inicial. E0 é apenas o ensaio listado no inventário. A validação verifica completude, telemetria, tempo de CPU roubado de até 1%, ausência de nova indicação de falta de memória e identidade da imagem e dos binários. Uma máquina por zona não permite atribuir diferenças à zona.

Os intervalos de 95% usam 2.000 réplicas de bootstrap em blocos de 50 rodadas após descartar as 100 iniciais. Na bateria B2 sorteiam-se execuções dentro do perfil e, em seguida, blocos dentro de cada execução. A análise pareada mantém a mesma referência em ordem. No Criterion, os blocos reúnem 50 amostras por variante. As sementes da análise constam dos scripts. Para QP3 interpola-se o primeiro cruzamento da média de G com zero na família `rev`. Uma réplica sem cruzamento dentro da faixa não autoriza extrapolar um limite superior.

## Cenários

A faixa do firewall é o complemento das proporções em ordem na coluna belga da Tabela 2 de [Rochet](https://doi.org/10.1145/3787927.3787929). Interpretar esse complemento como `f` é uma hipótese. As cinco condições selecionadas são sintéticas.

Na Starlink, cada segmento TCP equivale a um datagrama com 1.298 bytes. Imputa-se a recepção perdida pelo horário de envio mais `k` vezes o RTT mediano, para `k` igual a 1, 1,5, 2 e 4. Os registros não vinculam perdas e retransmissões. O modelo mantém o tempo do QUIC v1 constante e aplica os custos de 06/12 no Ryzen 5 5500U. Há extrapolação além das retenções ensaiadas.

A ordem principal desempata recepções simultâneas pela ordem de envio. O teste de sensibilidade faz uma permutação por transferência com semente 20261213 sem alterar as posições imputadas. As linhas de `trace-counts.csv` seguem a ordem de `starlink.csv`. Em `k = 1,5`, `above`, `saved` e `openings` contam chegadas acima de lacunas, preservações e aberturas. O sufixo `_shuffle` identifica a permutação. `long_count` soma chegadas acima de lacunas em sequências contíguas com mais de 30 quadros. `tied` conta recepções com ao menos um empate entre as `observed`.
