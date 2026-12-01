"""Cálculos da análise nutricional, sem banco e sem tela.

Tudo aqui recebe números (ou None) e devolve números (ou None). Campo vazio
nunca vira NaN: a função devolve None e a tela mostra "—". Os pontos de corte
ficam em PARAMETROS_PADRAO e podem ser trocados pela configuração do cliente.
"""
import copy
import math

TRACO = '—'

PARAMETROS_PADRAO = {
    'imc': {
        # OMS, adulto.
        'adulto_baixo_peso': 18.5,
        'adulto_sobrepeso': 25.0,
        'adulto_obesidade': 30.0,
        # Idoso (Lipschitz): abaixo de 22 baixo peso, acima de 27 excesso.
        'idade_idoso': 60,
        'idoso_baixo_peso': 22.0,
        'idoso_excesso': 27.0,
    },
    'peso_teorico_imc': 22.0,
    # % de perda acima do limite no período (meses) gera alerta.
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
    # CMB = braço (cm) − fator × tríceps (mm). π/10 é o valor que o sistema já usava.
    'cmb_fator': 0.31416,
    'panturrilha_min_cm': 31.0,
    'abdomen': {
        'M': {'aumentado': 94.0, 'alto': 102.0},
        'F': {'aumentado': 80.0, 'alto': 88.0},
    },
    'kcal_por_g': {'hc': 4.0, 'ptn': 4.0, 'lip': 9.0},
    'proteina_g_kg': {'min': 0.8, 'max': 2.0},
}


# ----------------------------------------------------------------- utilidades

def num(valor):
    """Converte texto com vírgula ou ponto. Vazio, inválido, NaN ou infinito → None."""
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        v = float(valor)
    else:
        texto = str(valor).strip().replace(',', '.')
        if not texto:
            return None
        try:
            v = float(texto)
        except ValueError:
            return None
    if math.isnan(v) or math.isinf(v):
        return None
    return v


def arred(valor, casas=1):
    v = num(valor)
    return None if v is None else round(v, casas)


def fmt(valor, casas=1, sufixo=''):
    """Número no padrão brasileiro, ou "—" quando não há valor."""
    v = num(valor)
    if v is None:
        return TRACO
    texto = f'{v:,.{casas}f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
    return texto + sufixo


def _positivo(valor):
    v = num(valor)
    return v if v is not None and v > 0 else None


def _mesclar(base, extra):
    for chave, valor in (extra or {}).items():
        if chave not in base:
            continue
        if isinstance(base[chave], dict) and isinstance(valor, dict):
            _mesclar(base[chave], valor)
        elif isinstance(base[chave], list):
            if isinstance(valor, list):
                base[chave] = valor
        elif isinstance(base[chave], dict):
            continue
        else:
            v = num(valor)
            if v is not None and v >= 0:
                base[chave] = v
    return base


def normalizar_parametros(bruto=None):
    """Padrão + o que veio da configuração, ignorando chaves e números inválidos."""
    cfg = copy.deepcopy(PARAMETROS_PADRAO)
    if isinstance(bruto, dict):
        _mesclar(cfg, bruto)
    faixas = []
    for item in cfg.get('perda_peso') or []:
        if not isinstance(item, dict):
            continue
        meses = _positivo(item.get('meses'))
        limite = _positivo(item.get('limite_pct'))
        if meses and limite:
            faixas.append({'meses': meses, 'limite_pct': limite})
    cfg['perda_peso'] = sorted(faixas, key=lambda f: f['meses']) or copy.deepcopy(
        PARAMETROS_PADRAO['perda_peso'])
    ptn = cfg['proteina_g_kg']
    if ptn['min'] > ptn['max']:
        ptn['min'], ptn['max'] = ptn['max'], ptn['min']
    return cfg


def _alerta(nivel, texto):
    return {'nivel': nivel, 'texto': texto}


# ------------------------------------------------------------------ fórmulas

def imc(peso_kg, estatura_cm):
    """IMC = peso / estatura² (m)."""
    peso, altura = _positivo(peso_kg), _positivo(estatura_cm)
    if peso is None or altura is None:
        return None
    metros = altura / 100.0
    return peso / (metros * metros)


def classificar_imc(valor_imc, idade=None, cfg=None):
    cfg = cfg or PARAMETROS_PADRAO
    v = num(valor_imc)
    if v is None:
        return None
    c = cfg['imc']
    anos = num(idade)
    if anos is not None and anos >= c['idade_idoso']:
        if v < c['idoso_baixo_peso']:
            return {'faixa': 'baixo_peso', 'texto': 'Baixo peso (idoso)', 'nivel': 'alerta'}
        if v > c['idoso_excesso']:
            return {'faixa': 'excesso', 'texto': 'Excesso de peso (idoso)', 'nivel': 'alerta'}
        return {'faixa': 'eutrofia', 'texto': 'Eutrofia (idoso)', 'nivel': 'ok'}
    if v < c['adulto_baixo_peso']:
        return {'faixa': 'baixo_peso', 'texto': 'Baixo peso', 'nivel': 'alerta'}
    if v < c['adulto_sobrepeso']:
        return {'faixa': 'eutrofia', 'texto': 'Eutrofia', 'nivel': 'ok'}
    if v < c['adulto_obesidade']:
        return {'faixa': 'sobrepeso', 'texto': 'Sobrepeso', 'nivel': 'atencao'}
    return {'faixa': 'obesidade', 'texto': 'Obesidade', 'nivel': 'alerta'}


def peso_teorico(estatura_cm, imc_alvo=22.0):
    """Peso teórico = IMC alvo × estatura² (m)."""
    altura, alvo = _positivo(estatura_cm), _positivo(imc_alvo)
    if altura is None or alvo is None:
        return None
    metros = altura / 100.0
    return alvo * metros * metros


def perda_peso_pct(peso_habitual, peso_atual):
    """% perda = (habitual − atual) / habitual × 100. Negativo quando ganhou peso."""
    habitual, atual = _positivo(peso_habitual), num(peso_atual)
    if habitual is None or atual is None:
        return None
    return (habitual - atual) / habitual * 100.0


def alerta_perda_peso(perda_pct, periodo_meses, cfg=None):
    """Compara a perda com o limite da menor janela que cobre o período informado."""
    cfg = cfg or PARAMETROS_PADRAO
    perda = num(perda_pct)
    if perda is None or perda <= 0:
        return None
    meses = _positivo(periodo_meses)
    if meses is None:
        return _alerta('info', 'Informe em quantos meses houve a perda para comparar com os limites.')
    faixas = cfg['perda_peso']
    faixa = next((f for f in faixas if meses <= f['meses']), faixas[-1])
    if perda > faixa['limite_pct']:
        return _alerta(
            'alerta',
            f"Perda de {fmt(perda)}% em {fmt(meses, 0)} mês(es): acima de "
            f"{fmt(faixa['limite_pct'])}% em {fmt(faixa['meses'], 0)} mês(es), perda grave.",
        )
    return None


def fator_termico(temperatura, cfg=None):
    """1 + por_grau × (temperatura − base), só acima da base. Sem febre, 1."""
    cfg = cfg or PARAMETROS_PADRAO
    t = num(temperatura)
    if t is None:
        return None
    c = cfg['fator_termico']
    if t <= c['temperatura_base']:
        return 1.0
    return 1.0 + c['por_grau'] * (t - c['temperatura_base'])


def geb_harris_benedict(peso_kg, estatura_cm, idade, sexo):
    peso, altura, anos = _positivo(peso_kg), _positivo(estatura_cm), num(idade)
    sexo = (sexo or '').strip().upper()[:1]
    if peso is None or altura is None or anos is None or sexo not in ('M', 'F'):
        return None
    if sexo == 'M':
        return 66.4730 + (13.7516 * peso) + (5.0033 * altura) - (6.7550 * anos)
    return 655.0955 + (9.5634 * peso) + (1.8496 * altura) - (4.6756 * anos)


def get_total(geb, fator_atividade=1.0, fator_injuria=1.0, fator_term=1.0):
    """GET = GEB × fator atividade × fator injúria × fator térmico."""
    base = num(geb)
    if base is None:
        return None
    fatores = [num(f) for f in (fator_atividade, fator_injuria, fator_term)]
    total = base
    for f in fatores:
        total *= f if f is not None else 1.0
    return total


def get_por_kg(get_kcal, peso_kg):
    total, peso = num(get_kcal), _positivo(peso_kg)
    if total is None or peso is None:
        return None
    return total / peso


def cmb(braco_cm, triceps_mm, fator=0.31416):
    """CMB (cm) = circunferência do braço (cm) − fator × prega tricipital (mm)."""
    braco, triceps = num(braco_cm), num(triceps_mm)
    if braco is None or triceps is None:
        return None
    return braco - fator * triceps


def alerta_panturrilha(panturrilha_cm, cfg=None):
    cfg = cfg or PARAMETROS_PADRAO
    v = _positivo(panturrilha_cm)
    if v is None or v >= cfg['panturrilha_min_cm']:
        return None
    return _alerta(
        'alerta',
        f"Panturrilha {fmt(v)} cm (< {fmt(cfg['panturrilha_min_cm'])} cm): possível perda de massa muscular.",
    )


def classificar_abdomen(abdomen_cm, sexo, cfg=None):
    cfg = cfg or PARAMETROS_PADRAO
    v = _positivo(abdomen_cm)
    sexo = (sexo or '').strip().upper()[:1]
    if v is None or sexo not in cfg['abdomen']:
        return None
    lim = cfg['abdomen'][sexo]
    if v >= lim['alto']:
        return {'faixa': 'alto', 'nivel': 'alerta',
                'texto': f"Risco cardiovascular alto (≥ {fmt(lim['alto'], 0)} cm)"}
    if v >= lim['aumentado']:
        return {'faixa': 'aumentado', 'nivel': 'atencao',
                'texto': f"Risco cardiovascular aumentado (≥ {fmt(lim['aumentado'], 0)} cm)"}
    return {'faixa': 'normal', 'nivel': 'ok', 'texto': 'Sem risco aumentado'}


def distribuicao_macros(hc_g, ptn_g, lip_g, vet_kcal, cfg=None):
    """kcal de cada macronutriente, % do VET e a diferença entre a soma e o VET."""
    cfg = cfg or PARAMETROS_PADRAO
    fatores = cfg['kcal_por_g']
    gramas = {'hc': num(hc_g), 'ptn': num(ptn_g), 'lip': num(lip_g)}
    vet = num(vet_kcal)
    itens = {}
    soma = 0.0
    tem_algum = False
    for chave, g in gramas.items():
        kcal = None if g is None else g * fatores[chave]
        if kcal is not None:
            soma += kcal
            tem_algum = True
        itens[chave] = {
            'g': g,
            'kcal': kcal,
            'pct_vet': (kcal / vet * 100.0) if kcal is not None and vet else None,
        }
    soma_kcal = soma if tem_algum else None
    return {
        'itens': itens,
        'soma_kcal': soma_kcal,
        'vet': vet,
        'diferenca_kcal': (soma_kcal - vet) if soma_kcal is not None and vet is not None else None,
    }


def proteina_dia(g_kg, peso_kg):
    """Ptn (g/dia) = g/kg × peso."""
    alvo, peso = num(g_kg), _positivo(peso_kg)
    if alvo is None or peso is None:
        return None
    return alvo * peso


def alerta_proteina(g_kg, cfg=None):
    cfg = cfg or PARAMETROS_PADRAO
    v = num(g_kg)
    if v is None:
        return None
    faixa = cfg['proteina_g_kg']
    if v < faixa['min'] or v > faixa['max']:
        return _alerta(
            'atencao',
            f"Proteína de {fmt(v)} g/kg fora da faixa configurada "
            f"({fmt(faixa['min'])} a {fmt(faixa['max'])} g/kg).",
        )
    return None


def diferenca_vet_get(vet_kcal, get_kcal):
    """VET − GET em kcal e em % do GET. None quando falta um dos dois."""
    vet, total = num(vet_kcal), _positivo(get_kcal)
    if vet is None or total is None:
        return None
    dif = vet - total
    return {'kcal': dif, 'pct': dif / total * 100.0}


def alerta_confiabilidade_peso(edema=False, ascite=False, acamado=False):
    motivos = [nome for nome, marcado in (
        ('edema', edema), ('ascite', ascite), ('paciente acamado', acamado),
    ) if marcado]
    if not motivos:
        return None
    return _alerta(
        'atencao',
        'Com ' + ', '.join(motivos) + ', o peso e o IMC podem não ser confiáveis.',
    )


def marcado(valor):
    if isinstance(valor, bool):
        return valor
    return str(valor or '').strip().lower() in ('1', 'true', 'sim', 'on', 's')


# --------------------------------------------------------------- tudo junto

def avaliar(dados, cfg=None, macros=None):
    """Indicadores, classificações e alertas da tela, a partir dos campos digitados.

    `macros` é o resultado da tabela nutricional da dieta ({vet, hc, lip, ptn}) ou None.
    """
    cfg = normalizar_parametros(cfg)
    d = dados or {}
    peso = num(d.get('peso_atual'))
    estatura = num(d.get('estatura_cm'))
    sexo = (d.get('sexo') or '').strip().upper()[:1]
    idade = num(d.get('idade'))

    valor_imc = imc(peso, estatura)
    perda = perda_peso_pct(d.get('peso_habitual'), peso)
    ft_sugerido = fator_termico(d.get('temperatura'), cfg)
    ft = num(d.get('fator_termico'))
    if ft is None:
        ft = ft_sugerido if ft_sugerido is not None else 1.0
    geb = geb_harris_benedict(peso, estatura, idade, sexo)
    total = get_total(
        geb,
        num(d.get('fator_atividade')) or 1.2,
        num(d.get('fator_injuria')) or 1.0,
        ft,
    )
    ptn_g_kg = num(d.get('ptn_g_kg'))
    macros = macros or {}
    vet = num(macros.get('vet'))
    dist = distribuicao_macros(macros.get('hc'), macros.get('ptn'), macros.get('lip'), vet, cfg) if macros else None

    alertas = []
    for alerta in (
        alerta_confiabilidade_peso(marcado(d.get('edema')), marcado(d.get('ascite')), marcado(d.get('acamado'))),
        alerta_perda_peso(perda, d.get('periodo_perda_meses'), cfg),
        alerta_panturrilha(d.get('circ_panturrilha'), cfg),
        alerta_proteina(ptn_g_kg, cfg),
    ):
        if alerta:
            alertas.append(alerta)
    class_imc = classificar_imc(valor_imc, idade, cfg)
    if class_imc and class_imc['nivel'] != 'ok':
        alertas.append(_alerta(class_imc['nivel'], f"IMC {fmt(valor_imc)}: {class_imc['texto'].lower()}."))
    abdomen = classificar_abdomen(d.get('circ_abdomen'), sexo, cfg)
    if abdomen and abdomen['nivel'] != 'ok':
        alertas.append(_alerta(abdomen['nivel'], 'Abdômen: ' + abdomen['texto'].lower() + '.'))
    vet_get = diferenca_vet_get(vet, total)

    return {
        'imc': valor_imc,
        'imc_classificacao': class_imc,
        'peso_teorico': peso_teorico(estatura, cfg['peso_teorico_imc']),
        'perda_peso': perda,
        'fator_termico_sugerido': ft_sugerido,
        'fator_termico_usado': ft,
        'geb': geb,
        'get': total,
        'get_kg': get_por_kg(total, peso),
        'cmb': cmb(d.get('circ_braco'), d.get('prega_triceps'), cfg['cmb_fator']),
        'abdomen_classificacao': abdomen,
        'ptn_g_kg': ptn_g_kg,
        'ptn_g_dia': proteina_dia(ptn_g_kg, peso),
        'ptn_dieta_g_kg': (num(macros.get('ptn')) / peso) if num(macros.get('ptn')) is not None and peso else None,
        'macros': dist,
        'vet_get': vet_get,
        'alertas': alertas,
    }
