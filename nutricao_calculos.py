"""Cálculos da análise nutricional, sem banco e sem tela.

Tudo aqui recebe números (ou None) e devolve números (ou None). Campo vazio
nunca vira NaN: a função devolve None e a tela mostra "—". Os pontos de corte
ficam em PARAMETROS_PADRAO e podem ser trocados pela configuração do cliente.
"""
import copy
import math
from decimal import ROUND_HALF_UP, Decimal

TRACO = '—'

from nutricao_config import (  # noqa: E402  (reexportados para quem já importava daqui)
    DURNIN_WOMERSLEY, FAIXAS_PLAUSIVEIS, GEB_FORMULAS, PARAMETROS_PADRAO, PROTEINA_POR_CONDICAO,
)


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
    """Arredonda meio para cima (1567,5 → 1568), como na calculadora."""
    v = num(valor)
    if v is None:
        return None
    return float(Decimal(repr(v)).quantize(Decimal(1).scaleb(-casas), rounding=ROUND_HALF_UP))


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
        elif isinstance(base[chave], str):
            texto = str(valor or '').strip().lower()
            if chave == 'geb_formula' and texto in GEB_FORMULAS:
                base[chave] = texto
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
            return {'faixa': 'sobrepeso', 'texto': 'Sobrepeso (idoso)', 'nivel': 'atencao'}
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
    """Perda ≥ limite da menor janela que cobre o período é clinicamente significativa."""
    cfg = cfg or PARAMETROS_PADRAO
    perda = num(perda_pct)
    if perda is None or perda <= 0:
        return None
    meses = _positivo(periodo_meses)
    if meses is None:
        return _alerta('info', 'Informe em quantos meses houve a perda para comparar com os limites.')
    faixas = cfg['perda_peso']
    faixa = next((f for f in faixas if meses <= f['meses']), faixas[-1])
    if round(perda, 1) >= faixa['limite_pct']:
        return _alerta(
            'alerta',
            f"Perda de {fmt(perda)}% em {fmt(meses, 0)} mês(es): clinicamente significativa "
            f"(≥ {fmt(faixa['limite_pct'])}% em {fmt(faixa['meses'], 0)} mês(es)).",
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


def geb_mifflin(peso_kg, estatura_cm, idade, sexo):
    """Mifflin-St Jeor: 10 × peso + 6,25 × estatura − 5 × idade + 5 (homem) ou − 161 (mulher)."""
    peso, altura, anos = _positivo(peso_kg), _positivo(estatura_cm), num(idade)
    sexo = (sexo or '').strip().upper()[:1]
    if peso is None or altura is None or anos is None or sexo not in ('M', 'F'):
        return None
    base = 10.0 * peso + 6.25 * altura - 5.0 * anos
    return base + 5.0 if sexo == 'M' else base - 161.0


def geb(peso_kg, estatura_cm, idade, sexo, formula='mifflin'):
    if formula == 'harris-benedict':
        return geb_harris_benedict(peso_kg, estatura_cm, idade, sexo)
    return geb_mifflin(peso_kg, estatura_cm, idade, sexo)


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


def cmb(braco_cm, triceps_mm, fator=0.314):
    """CMB (cm) = circunferência do braço (cm) − fator × prega tricipital (mm)."""
    braco, triceps = num(braco_cm), num(triceps_mm)
    if braco is None or triceps is None:
        return None
    return braco - fator * triceps


def gordura_durnin_womersley(biceps, triceps, subescapular, suprailiaca, sexo, idade):
    """% gordura por Durnin & Womersley (densidade) e Siri (4,95 ÷ D − 4,5) × 100.

    Precisa das 4 pregas (mm), do sexo (M/F) e da idade (a partir de 17 anos).
    """
    pregas = [_positivo(p) for p in (biceps, triceps, subescapular, suprailiaca)]
    sexo = (sexo or '').strip().upper()[:1]
    anos = num(idade)
    if any(p is None for p in pregas) or sexo not in DURNIN_WOMERSLEY or anos is None:
        return None
    faixas = DURNIN_WOMERSLEY[sexo]
    if anos < faixas[0][0]:
        return None
    _min, c, m = [f for f in faixas if anos >= f[0]][-1]
    densidade = c - m * math.log10(sum(pregas))
    return (4.95 / densidade - 4.5) * 100.0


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

# Campos que o usuário pode sobrescrever. Enquanto estiverem em `manuais`, o
# valor digitado vale e o automático só aparece como sugestão para restaurar.
CAMPOS_EDITAVEIS = (
    'peso_calculado', 'fator_atividade', 'fator_injuria', 'fator_termico', 'ptn_g_kg',
    'macro_vet', 'macro_hc', 'macro_lip', 'macro_ptn',
)
CAMPOS_RESULTADO = (
    'imc', 'peso_teorico', 'peso_calculado', 'perda_peso', 'fator_termico', 'fator_atividade',
    'fator_injuria', 'geb', 'get', 'get_kg', 'ptn_g_kg', 'ptn_g_dia', 'gordura', 'cmb',
    'macro_vet', 'macro_hc', 'macro_lip', 'macro_ptn', 'adequacao_vet', 'adequacao_ptn',
)


def _campo(valor=None, regra='', avisos=None, origem='auto', auto=None):
    return {
        'valor': valor,
        'auto': valor if auto is None and origem == 'auto' else auto,
        'origem': origem,
        'regra': regra,
        'avisos': list(avisos or []),
    }


def validar_entrada(nome, valor):
    """(número ou None, mensagem ou None). Vazio não é erro; ≤ 0 ou implausível é."""
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return None, None
    v = num(valor)
    minimo, maximo, unidade = FAIXAS_PLAUSIVEIS[nome]
    if v is None:
        return None, 'Valor inválido.'
    if nome != 'idade' and v <= 0:
        return None, 'Informe um valor maior que zero.'
    if v < minimo or v > maximo:
        return None, f'Fora da faixa plausível ({fmt(minimo, 0)} a {fmt(maximo, 0)} {unidade}).'
    return v, None


def _manuais(entrada):
    """Campos editados à mão. Sem a lista (chamada antiga), vale o que veio preenchido."""
    if 'manuais' not in entrada:
        return {c for c in CAMPOS_EDITAVEIS if num(entrada.get(c)) is not None}
    bruto = entrada.get('manuais') or ()
    if isinstance(bruto, str):
        bruto = [p for p in bruto.split(',') if p]
    return {str(p).strip() for p in bruto if str(p).strip() in CAMPOS_EDITAVEIS}


def _editavel(campos, nome, entrada, manuais, auto, regra, avisos=None, casas=2):
    """Aplica a regra de "editado manualmente": o digitado vale até restaurar."""
    auto = arred(auto, casas)
    digitado = num(entrada.get(nome))
    if nome in manuais and digitado is not None:
        campos[nome] = _campo(digitado, 'Editado manualmente. Automático: '
                              + (fmt(auto, casas) if auto is not None else TRACO) + f' ({regra})',
                              avisos, origem='manual', auto=auto)
    else:
        campos[nome] = _campo(auto, regra, avisos)
    return campos[nome]['valor']


def proteina_sugerida(idade, condicoes=None, cfg=None):
    cfg = cfg or PARAMETROS_PADRAO
    anos = num(idade)
    idoso = anos is not None and anos >= cfg['imc']['idade_idoso']
    sugestao = cfg['proteina_sugerida']['idoso' if idoso else 'adulto']
    for cond in condicoes or ():
        extra = num(PROTEINA_POR_CONDICAO.get(cond))
        if extra is not None and extra > sugestao:
            sugestao = extra
    return sugestao


def adequacao(valor, alvo, cfg=None):
    """% de adequação (valor ÷ alvo × 100) e nível: ok dentro da faixa, atenção fora."""
    cfg = cfg or PARAMETROS_PADRAO
    v, a = num(valor), _positivo(alvo)
    if v is None or a is None:
        return None
    pct = round(v / a * 100.0, 1)
    faixa = cfg['adequacao']
    return {'pct': pct, 'nivel': 'ok' if faixa['min'] <= pct <= faixa['max'] else 'atencao'}


def calcular_necessidades(entrada, cfg=None):
    """Função pura: entradas da tela → todos os campos calculados.

    `entrada` usa os nomes dos campos da tela (peso_atual, estatura_cm, idade,
    sexo, peso_habitual, periodo_perda_meses, temperatura, edema, ascite,
    acamado, fator_*, peso_calculado, ptn_g_kg, pregas, circ_braco, condicoes,
    manuais) e `macros` ({vet, hc, lip, ptn} já multiplicados pelo volume).

    Devolve {'campos': {nome: {valor, auto, origem, regra, avisos}},
    'validacao': {campo: mensagem}, 'imc_classificacao', 'peso_regra'}.
    Nenhum valor é NaN: o que falta vira None.
    """
    cfg = normalizar_parametros(cfg)
    e = entrada or {}
    manuais = _manuais(e)
    campos = {}
    validacao = {}

    peso, msg = validar_entrada('peso_atual', e.get('peso_atual'))
    if msg:
        validacao['peso_atual'] = msg
    estatura, msg = validar_entrada('estatura_cm', e.get('estatura_cm'))
    if msg:
        validacao['estatura_cm'] = msg
    idade, msg = validar_entrada('idade', e.get('idade'))
    if msg:
        validacao['idade'] = msg
    sexo = (e.get('sexo') or '').strip().upper()[:1]
    if sexo not in ('M', 'F'):
        sexo = ''
    idoso = idade is not None and idade >= cfg['imc']['idade_idoso']
    habitual = _positivo(e.get('peso_habitual'))
    edema, ascite, acamado = (marcado(e.get(k)) for k in ('edema', 'ascite', 'acamado'))

    # 1. IMC
    valor_imc = arred(imc(peso, estatura), 2)
    campos['imc'] = _campo(valor_imc, 'peso atual ÷ estatura² (m)')
    class_imc = classificar_imc(valor_imc, idade, cfg)

    # 2. Peso teórico
    alvo = cfg['peso_teorico_imc_idoso'] if idoso else cfg['peso_teorico_imc']
    teorico = arred(peso_teorico(estatura, alvo), 1)
    campos['peso_teorico'] = _campo(teorico, f'IMC-alvo {fmt(alvo)} × estatura² (m)'
                                    + (' (idoso)' if idoso else ''))

    # 3. Peso calculado (o peso das fórmulas)
    avisos_peso = []
    ajuste = cfg['peso_ajustado']
    if edema or ascite:
        avisos_peso.append('Peso pode não ser confiável')
        if habitual is not None:
            auto_peso, regra_peso = habitual, ('Edema/ascite: peso habitual')
        else:
            auto_peso, regra_peso = teorico, ('Edema/ascite: peso teórico (sem peso habitual)')
    elif valor_imc is not None and valor_imc >= ajuste['imc_minimo'] and teorico is not None:
        auto_peso = teorico + ajuste['fator'] * (peso - teorico)
        regra_peso = (f"IMC ≥ {fmt(ajuste['imc_minimo'], 0)}: peso ajustado = teórico + "
                      f"{fmt(ajuste['fator'], 2)} × (atual − teórico)")
    else:
        auto_peso, regra_peso = peso, 'Peso atual'
    peso_calc = _editavel(campos, 'peso_calculado', e, manuais, auto_peso, regra_peso, avisos_peso, casas=1)
    peso_calc = _positivo(peso_calc)

    # 4. % perda de peso
    perda = arred(perda_peso_pct(habitual, peso), 1)
    avisos_perda = []
    alerta_perda = alerta_perda_peso(perda, e.get('periodo_perda_meses'), cfg) if perda is not None else None
    if alerta_perda and alerta_perda['nivel'] == 'alerta':
        avisos_perda.append('Clinicamente significativa')
    campos['perda_peso'] = _campo(perda, '(habitual − atual) ÷ habitual × 100', avisos_perda)

    # 5-7. Fatores
    ft = cfg['fator_termico']
    termico_auto = fator_termico(e.get('temperatura'), cfg)
    regra_ft = (f"1 + {fmt(ft['por_grau'], 2)} × (temperatura − {fmt(ft['temperatura_base'], 0)})"
                if termico_auto not in (None, 1.0) else 'Sem febre: 1')
    f_term = _editavel(campos, 'fator_termico', e, manuais,
                       termico_auto if termico_auto is not None else 1.0, regra_ft)
    fa = cfg['fator_atividade']
    avisos_fa = []
    if acamado:
        regra_fa = f"Acamado: {fmt(fa['acamado'], 1)}"
        if 'fator_atividade' in manuais and num(e.get('fator_atividade')) not in (None, fa['acamado']):
            avisos_fa.append(f"Paciente acamado: sugerido {fmt(fa['acamado'], 1)}")
    else:
        regra_fa = f"Padrão {fmt(fa['padrao'], 1)}"
    f_ativ = _editavel(campos, 'fator_atividade', e, manuais,
                       fa['acamado'] if acamado else fa['padrao'], regra_fa, avisos_fa)
    f_inj = _editavel(campos, 'fator_injuria', e, manuais, cfg['fator_injuria_padrao'], 'Padrão, sem cálculo')

    # 8. GEB
    formula = cfg['geb_formula']
    nome_formula = 'Harris-Benedict' if formula == 'harris-benedict' else 'Mifflin-St Jeor'
    avisos_geb = []
    if not sexo:
        avisos_geb.append('Informe o sexo para calcular o GEB')
    if idade is None:
        avisos_geb.append('Informe a idade para calcular o GEB')
    valor_geb = arred(geb(peso_calc, estatura, idade, sexo, formula), 0)
    valor_geb = int(valor_geb) if valor_geb is not None else None
    campos['geb'] = _campo(valor_geb, f'{nome_formula} com o peso calculado', avisos_geb)

    # 9-10. GET e GET/kg
    total = get_total(valor_geb, f_ativ if f_ativ is not None else fa['padrao'],
                      f_inj if f_inj is not None else 1.0, f_term if f_term is not None else 1.0)
    valor_get = int(round(total)) if total is not None else None
    campos['get'] = _campo(valor_get, 'GEB × atividade × injúria × térmico')
    campos['get_kg'] = _campo(arred(get_por_kg(total, peso_calc), 1), 'GET ÷ peso calculado')

    # 11. Proteína
    ptn_kg = _editavel(campos, 'ptn_g_kg', e, manuais,
                       proteina_sugerida(idade, e.get('condicoes'), cfg),
                       'Sugestão da configuração (' + ('idoso' if idoso else 'adulto') + ')')
    alerta_ptn = alerta_proteina(ptn_kg, cfg)
    if alerta_ptn:
        campos['ptn_g_kg']['avisos'].append(alerta_ptn['texto'])
    ptn_dia = arred(proteina_dia(ptn_kg, peso_calc), 1)
    campos['ptn_g_dia'] = _campo(ptn_dia, 'g/kg × peso calculado')

    # 12. Composição corporal
    avisos_gord = []
    pregas = [e.get(k) for k in ('prega_biceps', 'prega_triceps', 'prega_subescapular', 'prega_suprailiaca')]
    if all(_positivo(p) is not None for p in pregas):
        if not sexo or idade is None:
            avisos_gord.append('Informe sexo e idade para calcular o % de gordura')
        elif idade < DURNIN_WOMERSLEY['M'][0][0]:
            avisos_gord.append('Durnin & Womersley vale a partir de 17 anos')
    campos['gordura'] = _campo(arred(gordura_durnin_womersley(*pregas, sexo, idade), 1),
                               'Durnin & Womersley (soma das 4 pregas) e Siri', avisos_gord)
    campos['cmb'] = _campo(arred(cmb(e.get('circ_braco'), e.get('prega_triceps'), cfg['cmb_fator']), 1),
                           f"braço (cm) − {fmt(cfg['cmb_fator'], 3)} × tríceps (mm)")

    # 13. Dieta do mapa. O digitado vale até "Restaurar automático".
    macros = e.get('macros') or {}
    for chave in ('vet', 'hc', 'lip', 'ptn'):
        _editavel(campos, 'macro_' + chave, e, manuais, macros.get(chave),
                  'Porções da dieta × tabela nutricional × volume ÷ 100', casas=1)
    adeq_vet = adequacao(campos['macro_vet']['valor'], valor_get, cfg)
    adeq_ptn = adequacao(campos['macro_ptn']['valor'], ptn_dia, cfg)
    campos['adequacao_vet'] = _campo(adeq_vet['pct'] if adeq_vet else None, 'VET ÷ GET × 100')
    campos['adequacao_vet']['nivel'] = adeq_vet['nivel'] if adeq_vet else None
    campos['adequacao_ptn'] = _campo(adeq_ptn['pct'] if adeq_ptn else None, 'Ptn da dieta ÷ proteína/dia × 100')
    campos['adequacao_ptn']['nivel'] = adeq_ptn['nivel'] if adeq_ptn else None

    return {
        'campos': campos,
        'validacao': validacao,
        'imc_classificacao': class_imc,
        'alerta_perda': alerta_perda,
        'geb_formula': formula,
        'manuais': sorted(manuais),
    }


def avaliar(dados, cfg=None, macros=None):
    """Indicadores, classificações e alertas da tela, a partir dos campos digitados.

    `macros` é o resultado da tabela nutricional da dieta ({vet, hc, lip, ptn}) ou None.
    Os números vêm de calcular_necessidades; aqui entram alertas e classificações.
    """
    cfg = normalizar_parametros(cfg)
    d = dict(dados or {})
    macros = macros or {}
    d['macros'] = macros
    r = calcular_necessidades(d, cfg)
    v = {nome: c['valor'] for nome, c in r['campos'].items()}
    sexo = (d.get('sexo') or '').strip().upper()[:1]
    peso_calc = v['peso_calculado']
    vet, hc, lip, ptn_macro = (v.get('macro_vet'), v.get('macro_hc'), v.get('macro_lip'), v.get('macro_ptn'))
    dist = distribuicao_macros(hc, ptn_macro, lip, vet, cfg) if any(
        x is not None for x in (vet, hc, lip, ptn_macro)
    ) else None

    alertas = []
    for alerta in (
        alerta_confiabilidade_peso(marcado(d.get('edema')), marcado(d.get('ascite')), marcado(d.get('acamado'))),
        r['alerta_perda'],
        alerta_panturrilha(d.get('circ_panturrilha'), cfg),
        alerta_proteina(v['ptn_g_kg'], cfg),
    ):
        if alerta:
            alertas.append(alerta)
    class_imc = r['imc_classificacao']
    if class_imc and class_imc['nivel'] != 'ok':
        alertas.append(_alerta(class_imc['nivel'], f"IMC {fmt(v['imc'])}: {class_imc['texto'].lower()}."))
    abdomen = classificar_abdomen(d.get('circ_abdomen'), sexo, cfg)
    if abdomen and abdomen['nivel'] != 'ok':
        alertas.append(_alerta(abdomen['nivel'], 'Abdômen: ' + abdomen['texto'].lower() + '.'))
    ptn_dieta = ptn_macro

    return dict(v, **{
        'imc_classificacao': class_imc,
        'fator_termico_sugerido': r['campos']['fator_termico']['auto'],
        'fator_termico_usado': v['fator_termico'],
        'abdomen_classificacao': abdomen,
        'ptn_dieta_g_kg': (ptn_dieta / peso_calc) if ptn_dieta is not None and peso_calc else None,
        'macros': dist,
        'vet_get': diferenca_vet_get(vet, v['get']),
        'alertas': alertas,
        'campos': r['campos'],
        'validacao': r['validacao'],
        'geb_formula': r['geb_formula'],
        'manuais': r['manuais'],
    })
