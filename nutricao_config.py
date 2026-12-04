"""Constantes da análise nutricional (o "config/nutricao" do sistema).

PARAMETROS_PADRAO é o ponto de partida de cada cliente: o que o cliente salvar
em "Parâmetros dos cálculos" substitui estes números só para ele. As tabelas
abaixo dele (Durnin & Womersley, faixas plausíveis, proteína por condição) são
fixas do sistema.
"""

PARAMETROS_PADRAO = {
    'imc': {
        # OMS, adulto.
        'adulto_baixo_peso': 18.5,
        'adulto_sobrepeso': 25.0,
        'adulto_obesidade': 30.0,
        # Idoso (Lipschitz): < 22 baixo peso, 22 a 27 eutrofia, > 27 sobrepeso.
        'idade_idoso': 60,
        'idoso_baixo_peso': 22.0,
        'idoso_excesso': 27.0,
    },
    # IMC-alvo do peso teórico. A tela sempre usou 22; idoso e adulto podem
    # ser trocados separadamente (ex.: 21,5 para adulto).
    'peso_teorico_imc': 22.0,
    'peso_teorico_imc_idoso': 22.0,
    # Peso ajustado (obesidade): teórico + fator × (atual − teórico), a partir do IMC mínimo.
    'peso_ajustado': {'imc_minimo': 30.0, 'fator': 0.25},
    # Perda de peso clinicamente significativa: ≥ limite_pct no período (meses).
    'perda_peso': [
        {'meses': 1, 'limite_pct': 5.0},
        {'meses': 3, 'limite_pct': 7.5},
        {'meses': 6, 'limite_pct': 10.0},
        {'meses': 12, 'limite_pct': 20.0},
    ],
    'fator_termico': {
        'por_grau': 0.13,          # 0,10 ou 0,13 por grau acima da base
        'temperatura_base': 37.0,
    },
    'fator_atividade': {'padrao': 1.2, 'acamado': 1.2},
    'fator_injuria_padrao': 1.0,
    # 'mifflin' (Mifflin-St Jeor) ou 'harris-benedict'.
    'geb_formula': 'mifflin',
    # CMB = braço (cm) − fator × tríceps (mm).
    'cmb_fator': 0.314,
    'panturrilha_min_cm': 31.0,
    'abdomen': {
        'M': {'aumentado': 94.0, 'alto': 102.0},
        'F': {'aumentado': 80.0, 'alto': 88.0},
    },
    'kcal_por_g': {'hc': 4.0, 'ptn': 4.0, 'lip': 9.0},
    # Faixa aceitável da proteína prescrita (fora dela gera alerta).
    'proteina_g_kg': {'min': 0.8, 'max': 2.0},
    # Sugestão automática de proteína (g/kg). Conferir com a nutricionista responsável:
    # a ESPEN costuma indicar 1,2 a 1,5 g/kg para idosos doentes.
    'proteina_sugerida': {'adulto': 1.0, 'idoso': 1.0},
    # Adequação da dieta (VET ÷ GET e Ptn ÷ proteína/dia): verde dentro da faixa.
    'adequacao': {'min': 90.0, 'max': 110.0},
}

GEB_FORMULAS = ('mifflin', 'harris-benedict')

# Proteína (g/kg) por condição clínica. Quando uma condição marcada estiver
# aqui, a sugestão passa a ser o maior valor entre a faixa etária e as condições.
# Deixe None para não alterar a sugestão. Ex.: 'lesao_pressao': 1.5.
PROTEINA_POR_CONDICAO = {
    'lesao_pressao': None,
    'injuria_alta': None,
    'drc': None,
}

# Durnin & Womersley (1974): densidade = c − m × log10(soma de bíceps, tríceps,
# subescapular e supra-ilíaca). Faixas de idade: (idade mínima, c, m).
DURNIN_WOMERSLEY = {
    'M': ((17, 1.1620, 0.0630), (20, 1.1631, 0.0632), (30, 1.1422, 0.0544),
          (40, 1.1620, 0.0700), (50, 1.1715, 0.0779)),
    'F': ((17, 1.1549, 0.0678), (20, 1.1599, 0.0717), (30, 1.1423, 0.0632),
          (40, 1.1333, 0.0612), (50, 1.1339, 0.0645)),
}

# Faixas plausíveis das entradas: fora delas o valor é recusado com aviso.
FAIXAS_PLAUSIVEIS = {
    'peso_atual': (0.5, 350.0, 'kg'),
    'estatura_cm': (30.0, 250.0, 'cm'),
    'idade': (0.0, 120.0, 'anos'),
}
