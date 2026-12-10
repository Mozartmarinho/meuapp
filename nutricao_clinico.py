"""Análise nutricional, evolução e totalização direta ligadas ao mapa."""
import json
import math
import re
import unicodedata
from datetime import date

import nutricao_calculos as calc
from models import db
from models_nutricao import (
    NutAlimento, NutAvaliacaoNutricional, NutConfigUma, NutDieta, NutEvolucaoPaciente,
    NutMapaRefeicao, NutPaciente, NutTotalizacaoDireta,
)
from nutricao_tenant import apply_cliente_filter, write_cliente_id

REFEICOES_DIRETAS = (
    ('desjejum', 'Desjejum'),
    ('colacao', 'Colação'),
    ('almoco', 'Almoço'),
    ('merenda', 'Merenda'),
    ('jantar', 'Jantar'),
    ('ceia', 'Ceia'),
)
TIPOS_DIRETO = ('dieta', 'extra', 'suplemento', 'formula_infantil', 'lve', 'enteral')
TIPOS_EVOLUCAO = ('tne', 'oral')
LABORATORIO = (
    'glicose', 'ureia', 'creatinina', 'ptn_totais', 'albumina', 'acido_urico',
    'colesterol', 'tg', 'hto', 'hb', 'leucocitos', 'linfocitos', 'na', 'k', 'ca',
    'p', 'mg', 'acido_folico', 'b12', 'amilase', 'lipase', 'bilirrubina',
)
HORARIO_ALIASES = {
    'desjejum': 'desjejum', 'd': 'desjejum',
    'colacao': 'colacao', 'colação': 'colacao', 'c': 'colacao',
    'almoco': 'almoco', 'almoço': 'almoco', 'a': 'almoco',
    'merenda': 'merenda', 'm': 'merenda',
    'jantar': 'jantar', 'j': 'jantar',
    'ceia': 'ceia',
}


def _num(valor):
    if valor is None or valor == '':
        return None
    try:
        return float(str(valor).replace(',', '.'))
    except (TypeError, ValueError):
        return None


def _round(valor, casas=1):
    if valor is None:
        return None
    return round(float(valor), casas)


CAMPOS_EXTRAS = ('temperatura', 'periodo_perda_meses', 'ptn_g_kg', 'idade_informada')
CAMPOS_MACRO = ('macro_vet', 'macro_hc', 'macro_lip', 'macro_ptn')
MARCADORES_PESO = ('edema', 'ascite', 'acamado')


def _json_dict(texto):
    if isinstance(texto, dict):
        return texto
    if not texto:
        return {}
    try:
        data = json.loads(texto)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def parametros_analise(cliente_id=None):
    """Pontos de corte do cliente sobre o padrão. Sem configuração, o padrão."""
    try:
        from nutricao_service import _config_uma_do_cliente
        row = _config_uma_do_cliente(cliente_id)
        bruto = _json_dict(getattr(row, 'analise_parametros', None)) if row else {}
    except Exception:
        db.session.rollback()
        bruto = {}
    return calc.normalizar_parametros(bruto)


def salvar_parametros_analise(payload, cliente_id=None):
    from nutricao_service import _config_uma_do_cliente
    if cliente_id is None:
        cliente_id = write_cliente_id()
    cfg = calc.normalizar_parametros(payload if isinstance(payload, dict) else {})
    row = _config_uma_do_cliente(cliente_id)
    if not row:
        row = NutConfigUma(cliente_id=cliente_id)
        db.session.add(row)
    row.analise_parametros = json.dumps(cfg, ensure_ascii=False)
    db.session.commit()
    return cfg


def classificar_imc_nrs(imc, perda_pct=None):
    """Leitura do IMC pela Triagem de Risco Nutricional (NRS 2002, Kondrup 2003).

    Etapa 1: IMC < 20,5 kg/m² é resposta "sim" (triagem positiva) e leva à triagem final.
    Etapa 2 (deterioração do estado nutricional): IMC 18,5 a 20,5 com piora das
    condições gerais pontua 2 (moderado); IMC < 18,5 com piora pontua 3 (grave).
    Havendo perda de peso calculada, ela entra no texto (pergunta 2 da etapa 1).
    """
    if imc is None:
        return None
    if imc < 18.5:
        saida = {
            'nivel': 'grave',
            'triagem_inicial': 'sim',
            'pontos': 3,
            'texto': 'IMC < 18,5 kg/m²: triagem positiva (etapa 1 SIM). Na triagem final, '
                     'com piora das condições gerais, pontua 3 (grave).',
        }
    elif imc < 20.5:
        saida = {
            'nivel': 'moderado',
            'triagem_inicial': 'sim',
            'pontos': 2,
            'texto': 'IMC de 18,5 a 20,5 kg/m²: triagem positiva (etapa 1 SIM). Na triagem final, '
                     'com piora das condições gerais, pontua 2 (moderado).',
        }
    else:
        saida = {
            'nivel': 'ausente',
            'triagem_inicial': 'nao',
            'pontos': 0,
            'texto': 'IMC ≥ 20,5 kg/m²: pelo IMC a triagem inicial é NÃO. '
                     'Confira perda de peso, ingestão e gravidade da doença.',
        }
    perda = calc.num(perda_pct)
    if perda is not None and perda > 0:
        saida['texto'] += f' Perda de peso calculada: {calc.fmt(perda)}% (responde SIM à perda de peso recente).'
    return saida


NRS_OPCOES = tuple(range(0, 8))


def classificar_nrs(pontos):
    """NRS 2002 final: ≥ 3 pontos = risco nutricional."""
    try:
        p = int(pontos)
    except (TypeError, ValueError):
        return None
    if p not in NRS_OPCOES:
        return None
    if p >= 3:
        return {'pontos': p, 'nivel': 'alerta', 'texto': f'{p} pontos: em risco nutricional, iniciar terapia nutricional'}
    return {'pontos': p, 'nivel': 'ok', 'texto': f'{p} pontos: sem risco, reavaliar semanalmente'}


def calcular_avaliacao(dados, macros=None, parametros=None):
    """Tudo o que a tela mostra, a partir de nutricao_calculos.calcular_necessidades.

    Os números ficam no topo (imc, geb, get...) e, por campo, em 'campos'
    ({valor, auto, origem, regra, avisos}) para a tela saber o que é automático.
    """
    cfg = calc.normalizar_parametros(parametros)
    r = calc.avaliar(dados, cfg, macros)
    dist = r['macros']
    if dist:
        dist = {
            'itens': {
                k: {'g': _round(v['g'], 1), 'kcal': _round(v['kcal'], 1), 'pct_vet': _round(v['pct_vet'], 1)}
                for k, v in dist['itens'].items()
            },
            'soma_kcal': _round(dist['soma_kcal'], 1),
            'vet': _round(dist['vet'], 1),
            'diferenca_kcal': _round(dist['diferenca_kcal'], 1),
        }
    vet_get = r['vet_get']
    r.update({
        'imc_nrs': classificar_imc_nrs(r['imc'], r['perda_peso']),
        'nrs': classificar_nrs(dados.get('nrs')),
        'ptn_dieta_g_kg': _round(r['ptn_dieta_g_kg'], 2),
        'macros_distribuicao': dist,
        'vet_get': {'kcal': _round(vet_get['kcal'], 1), 'pct': _round(vet_get['pct'], 1)} if vet_get else None,
    })
    r.pop('macros', None)
    return r


_REFEICOES_CARDAPIO = (
    ('desjejum', 'desjejum'),
    ('colacao', 'colação'),
    ('almoco', 'almoço'),
    ('merenda', 'merenda'),
    ('jantar', 'jantar'),
    ('ceia', 'ceia'),
)


def _nome_alimento(nome):
    return ' '.join(str(nome or '').strip().upper().split())


_QTD_NO_NOME = re.compile(r'(?<!\d)(\d+(?:[.,]\d+)?)\s*(kg|g|ml|l)\b', re.IGNORECASE)


def _qtd_no_nome(nome):
    """Quantidade escrita no próprio item, como 'ACHOCOLATADO 200 ML'."""
    achado = _QTD_NO_NOME.search(str(nome or ''))
    if not achado:
        return None, None
    qtd = _num(achado.group(1))
    if qtd is None or qtd < 0:
        return None, None
    un = achado.group(2).lower()
    if un == 'kg':
        return qtd * 1000.0, 'g'
    if un == 'l':
        return qtd * 1000.0, 'ml'
    return qtd, un


def _nome_busca_alimento(nome):
    return _nome_alimento(_QTD_NO_NOME.sub(' ', str(nome or '')))


def _chaves_alimento(nome):
    chaves = []
    for chave in (_nome_alimento(nome), _nome_busca_alimento(nome)):
        if chave and chave not in chaves:
            chaves.append(chave)
    return chaves


def _porcoes_do_cardapio(itens, tipo):
    """Nome e gramatura de cada item. Sem quantidade, a porção de referência é 100."""
    from models_nutricao import CAMPOS_ITEM_CARDAPIO
    itens = itens or {}
    if not isinstance(itens, dict):
        return []
    gramaturas = itens.get('gramaturas') if isinstance(itens.get('gramaturas'), dict) else {}
    porcoes = []
    for chave in CAMPOS_ITEM_CARDAPIO.get(tipo or '', ()):
        nome = str(itens.get(chave) or '').strip()
        if not nome:
            continue
        bruto = gramaturas.get(chave) if isinstance(gramaturas.get(chave), dict) else {}
        qtd = _num(bruto.get('qtd')) if bruto else None
        if qtd is not None and qtd < 0:
            qtd = None
        un = str(bruto.get('un') or 'g').strip().lower() if bruto else 'g'
        if un not in ('g', 'ml'):
            un = 'g'
        if qtd is None:
            qtd_nome, un_nome = _qtd_no_nome(nome)
            if qtd_nome is not None:
                qtd, un = qtd_nome, un_nome
        porcoes.append((nome, qtd, un))
    return porcoes


def _alimentos_por_nome(nomes):
    chaves = []
    for nome in nomes:
        for chave in _chaves_alimento(nome):
            if chave not in chaves:
                chaves.append(chave)
    if not chaves:
        return {}
    rows = (
        NutAlimento.query
        .filter(NutAlimento.ativo.is_(True))
        .filter(db.func.upper(NutAlimento.nome).in_(chaves))
        .all()
    )
    return {_nome_alimento(a.nome): a for a in rows}


def _alimento_de(alimentos, nome):
    for chave in _chaves_alimento(nome):
        achado = alimentos.get(chave)
        if achado:
            return achado
    return None


def _cardapio_liquidas(nome, data_ref):
    from models_nutricao import NutCardapio
    from nutricao_service import _q
    chave = _nome_alimento(nome)
    if not chave:
        return None
    rows = (
        _q(NutCardapio)
        .filter(NutCardapio.ativo.is_(True), NutCardapio.tipo == 'liquidas')
        .filter(db.func.upper(db.func.trim(NutCardapio.dieta)) == chave)
        .all()
    )
    if not rows:
        return None
    from nutricao_service import dia_cardapio_da_data
    dia = dia_cardapio_da_data(data_ref) if data_ref else None

    def _com_item(row):
        return bool(_porcoes_do_cardapio(row.get_itens(), row.tipo))

    do_dia = [r for r in rows if dia and r.dia_mes == dia and _com_item(r)]
    outros = [r for r in rows if _com_item(r)]
    escolhidos = do_dia or outros
    if not escolhidos:
        return None
    escolhidos.sort(key=lambda r: r.id or 0, reverse=True)
    return escolhidos[0]


def _cardapio_da_refeicao(nome, meal, data_ref):
    """Cardápio da dieta nesta refeição. O dia do mapa vem primeiro; outro dia cobre a falta."""
    from nutricao_service import _CardapioResolvido, _indice_cardapios_dieta, find_cardapio_for_meal
    card = find_cardapio_for_meal(nome, meal, data_ref, exigir_dieta=True)
    if card and _porcoes_do_cardapio(card.itens, card.tipo):
        return card
    entradas = []
    for entry in _indice_cardapios_dieta(nome, None).get(meal) or []:
        itens = entry[7] if len(entry) > 7 else None
        if _porcoes_do_cardapio(itens, entry[5]):
            entradas.append(entry)
    if not entradas:
        return None
    from nutricao_service import dia_cardapio_da_data
    dia = dia_cardapio_da_data(data_ref) if data_ref else None
    entradas.sort(key=lambda e: (e[1] == dia, e[2] or 0), reverse=True)
    return _CardapioResolvido(entradas[0])


def _detalhe_porcao(nome, qtd, un, refeicao, alimento):
    assumida = qtd is None
    if not alimento:
        return {
            'nome': nome,
            'refeicao': refeicao,
            'qtd': qtd,
            'un': un or 'g',
            'assumida': False,
            'vet': None,
            'hc': None,
            'lip': None,
            'ptn': None,
            'cadastrado': False,
        }
    fator = 1.0 if assumida else qtd / 100.0
    return {
        'nome': nome,
        'refeicao': refeicao,
        'qtd': 100.0 if assumida else qtd,
        'un': un or 'g',
        'assumida': assumida,
        'vet': (alimento.cal_total or 0) * fator,
        'hc': (alimento.qtd_carboidratos or 0) * fator,
        'lip': (alimento.qtd_gordura or 0) * fator,
        'ptn': (alimento.qtd_proteina or 0) * fator,
        'cadastrado': True,
    }


def _macros_do_cardapio(nome, data_ref):
    """Soma os itens do cardápio da dieta. A tabela nutricional vale por 100 g ou 100 ml."""
    porcoes = []
    refeicoes = []
    for meal, rotulo in _REFEICOES_CARDAPIO:
        card = _cardapio_da_refeicao(nome, meal, data_ref)
        if not card or not card.itens:
            continue
        da_refeicao = _porcoes_do_cardapio(card.itens, card.tipo)
        if not da_refeicao:
            continue
        porcoes.extend((item_nome, qtd, un, rotulo) for item_nome, qtd, un in da_refeicao)
        refeicoes.append(rotulo)
    liquido = _cardapio_liquidas(nome, data_ref)
    if liquido:
        da_liquida = _porcoes_do_cardapio(liquido.get_itens(), liquido.tipo)
        if da_liquida:
            porcoes.extend((item_nome, qtd, un, 'dietas líquidas') for item_nome, qtd, un in da_liquida)
            refeicoes.append('dietas líquidas')
    if not porcoes:
        return None
    alimentos = _alimentos_por_nome([item[0] for item in porcoes])
    vet = hc = lip = ptn = 0.0
    usados = 0
    sem_grama = False
    faltando = []
    detalhes = []
    for item_nome, qtd, un, refeicao in porcoes:
        alimento = _alimento_de(alimentos, item_nome)
        detalhe = _detalhe_porcao(item_nome, qtd, un, refeicao, alimento)
        detalhes.append(detalhe)
        if not alimento:
            if item_nome not in faltando:
                faltando.append(item_nome)
            continue
        if qtd is None:
            sem_grama = True
        vet += detalhe['vet']
        hc += detalhe['hc']
        lip += detalhe['lip']
        ptn += detalhe['ptn']
        usados += 1
    fonte = 'cardápio de ' + nome
    if refeicoes:
        fonte += ' (' + ', '.join(refeicoes) + ')'
    if sem_grama:
        fonte += ', itens sem gramatura em 100 g/ml'
    if faltando:
        amostra = ', '.join(faltando[:4])
        if len(faltando) > 4:
            amostra += '...'
        fonte += '. Sem cadastro: ' + amostra
    return {
        'vet': vet if usados else None,
        'hc': hc if usados else None,
        'lip': lip if usados else None,
        'ptn': ptn if usados else None,
        'fonte': fonte,
        'calculado': bool(usados),
        'porcoes': detalhes,
    }


def _macros_da_formula(nome):
    """Calorias da fórmula, enteral, suplemento ou LVE com o mesmo nome da dieta."""
    from models_nutricao import NutUmaItem
    chave = _nome_alimento(nome)
    row = (
        NutUmaItem.query
        .filter(NutUmaItem.ativo.is_(True))
        .filter(db.func.upper(db.func.trim(NutUmaItem.nome)) == chave)
        .first()
    )
    if not row:
        return None
    if all(valor is None for valor in (row.calorias, row.hc, row.lip, row.ptn)):
        return None
    return {
        'vet': row.calorias or 0,
        'hc': row.hc or 0,
        'lip': row.lip or 0,
        'ptn': row.ptn or 0,
        'fonte': 'fórmula ' + (row.nome or nome),
        'calculado': True,
        'porcoes': [{
            'nome': row.nome or nome,
            'refeicao': row.tipo or 'fórmula',
            'qtd': row.quantidade or None,
            'un': (row.unidade or '').strip().lower(),
            'assumida': False,
            'vet': row.calorias or 0,
            'hc': row.hc or 0,
            'lip': row.lip or 0,
            'ptn': row.ptn or 0,
            'cadastrado': True,
        }],
    }


def _escalar_macro(valor, fator):
    if valor is None:
        return None
    return _round(float(valor) * fator, 1)


def macros_da_dieta(nome_dieta, volume_pct=100, data_ref=None):
    """Escala a tabela nutricional pelo cardápio da dieta e pelo volume da análise.

    Cada item entra pela gramatura (g ou ml) sobre 100. A quantidade escrita no
    nome do item também vale. Sem cardápio, vale o alimento ou a fórmula com o
    mesmo nome da dieta.
    """
    nome = (nome_dieta or '').strip()
    if not nome:
        return None
    base = _macros_do_cardapio(nome, data_ref)
    if base is None:
        alimento = (
            NutAlimento.query
            .filter(db.func.upper(NutAlimento.nome) == nome.upper(), NutAlimento.ativo.is_(True))
            .first()
        )
        if alimento:
            base = {
                'vet': alimento.cal_total or 0,
                'hc': alimento.qtd_carboidratos or 0,
                'lip': alimento.qtd_gordura or 0,
                'ptn': alimento.qtd_proteina or 0,
                'fonte': alimento.nome,
                'calculado': True,
                'porcoes': [{
                    'nome': alimento.nome,
                    'refeicao': 'dieta',
                    'qtd': 100,
                    'un': 'g',
                    'assumida': True,
                    'vet': alimento.cal_total or 0,
                    'hc': alimento.qtd_carboidratos or 0,
                    'lip': alimento.qtd_gordura or 0,
                    'ptn': alimento.qtd_proteina or 0,
                    'cadastrado': True,
                }],
            }
        else:
            base = _macros_da_formula(nome)
    if base is None:
        return None
    fator = (_num(volume_pct) or 100.0) / 100.0
    porcoes = []
    for item in base.get('porcoes') or []:
        porcoes.append({
            'nome': item.get('nome') or '',
            'refeicao': item.get('refeicao') or '',
            'qtd': item.get('qtd'),
            'un': item.get('un') or '',
            'assumida': bool(item.get('assumida')),
            'cadastrado': bool(item.get('cadastrado')),
            'vet': _escalar_macro(item.get('vet'), fator),
            'hc': _escalar_macro(item.get('hc'), fator),
            'lip': _escalar_macro(item.get('lip'), fator),
            'ptn': _escalar_macro(item.get('ptn'), fator),
        })
    return {
        'vet': _escalar_macro(base.get('vet'), fator),
        'hc': _escalar_macro(base.get('hc'), fator),
        'lip': _escalar_macro(base.get('lip'), fator),
        'ptn': _escalar_macro(base.get('ptn'), fator),
        'fonte': base.get('fonte') or '',
        'calculado': bool(base.get('calculado')),
        'porcoes': porcoes,
    }


# %VD do rótulo antigo (dieta de 2.000 kcal / 8.400 kJ). Gordura trans não tem VD.
_VD_ROTULO = {
    'kcal': 2000.0,
    'carb': 300.0,
    'ptn': 75.0,
    'gord': 55.0,
    'sat': 22.0,
    'fibra': 25.0,
    'sodio': 2400.0,
}
_KJ_POR_KCAL = 4.184


def _sem_acento(texto):
    nfkd = unicodedata.normalize('NFKD', str(texto or ''))
    return ''.join(c for c in nfkd if not unicodedata.combining(c)).strip().lower()


def _fmt_br_rotulo(valor, casas=1):
    num = float(valor or 0)
    if casas <= 0 or abs(num - round(num)) < 0.05:
        return str(int(math.floor(num + 0.5)))
    return f'{num:.{casas}f}'.replace('.', ',')


def _vd_rotulo(valor, ref):
    if ref is None:
        return '**'
    if not ref:
        return '0%'
    return str(int(math.floor(float(valor) / ref * 100 + 0.5))) + '%'


def _tipo_nutriente_rotulo(nome):
    chave = _sem_acento(nome)
    if not chave:
        return None
    if 'trans' in chave and ('gord' in chave or 'acido' in chave or chave == 'trans'):
        return 'trans'
    if 'saturad' in chave:
        return 'sat'
    if 'fibra' in chave or 'fiber' in chave:
        return 'fibra'
    if chave == 'sodio' or chave.startswith('sodio') or chave == 'sodium' or chave.startswith('sodium'):
        return 'sodio'
    return None


def _sodio_mg(qtd, unidade):
    un = _sem_acento(unidade).replace('µ', 'u')
    if un in ('ug', 'mcg'):
        return qtd / 1000.0
    if un in ('g', 'grama', 'gramas'):
        return qtd * 1000.0
    return qtd


def montar_tabela_rotulo(totais, porcao):
    """Linhas do rótulo: quantidade da porção e %VD de 2.000 kcal."""
    kcal = float(totais.get('kcal') or 0)
    kj = int(math.floor(kcal * _KJ_POR_KCAL + 0.5))
    linhas = (
        ('Valor energético', f"{_fmt_br_rotulo(kcal, 0)} kcal = {_fmt_br_rotulo(kj, 0)} kJ", _vd_rotulo(kcal, _VD_ROTULO['kcal'])),
        ('Carboidratos', f"{_fmt_br_rotulo(totais.get('carb'))} g", _vd_rotulo(totais.get('carb'), _VD_ROTULO['carb'])),
        ('Proteínas', f"{_fmt_br_rotulo(totais.get('ptn'))} g", _vd_rotulo(totais.get('ptn'), _VD_ROTULO['ptn'])),
        ('Gorduras totais', f"{_fmt_br_rotulo(totais.get('gord'))} g", _vd_rotulo(totais.get('gord'), _VD_ROTULO['gord'])),
        ('Gorduras saturadas', f"{_fmt_br_rotulo(totais.get('sat'))} g", _vd_rotulo(totais.get('sat'), _VD_ROTULO['sat'])),
        ('Gorduras trans', f"{_fmt_br_rotulo(totais.get('trans'))} g", '**'),
        ('Fibra alimentar', f"{_fmt_br_rotulo(totais.get('fibra'))} g", _vd_rotulo(totais.get('fibra'), _VD_ROTULO['fibra'])),
        ('Sódio', f"{_fmt_br_rotulo(totais.get('sodio'), 0)} mg", _vd_rotulo(totais.get('sodio'), _VD_ROTULO['sodio'])),
    )
    return {
        'porcao': porcao or 'Porção —',
        'vazio': False,
        'nota': '',
        'linhas': [{'nome': nome, 'qtd': qtd, 'vd': vd} for nome, qtd, vd in linhas],
    }


def _porcoes_da_refeicao(nome, meal, data_ref):
    card = _cardapio_da_refeicao(nome, meal, data_ref)
    if card and card.itens:
        porcoes = _porcoes_do_cardapio(card.itens, card.tipo)
        if porcoes:
            return porcoes
    liquido = _cardapio_liquidas(nome, data_ref)
    if liquido:
        porcoes = _porcoes_do_cardapio(liquido.get_itens(), liquido.tipo)
        if porcoes:
            return porcoes
    return []


def _texto_porcao(porcoes, fallback_100=False):
    gramas = 0.0
    ml = 0.0
    if fallback_100:
        gramas = 100.0
    for _nome, qtd, un in porcoes:
        if qtd is None:
            gramas += 100.0
        elif un == 'ml':
            ml += qtd
        else:
            gramas += qtd
    partes = []
    if gramas > 0:
        partes.append(f'{_fmt_br_rotulo(gramas)} g')
    if ml > 0:
        partes.append(f'{_fmt_br_rotulo(ml)} ml')
    if not partes:
        return 'Porção —'
    return 'Porção ' + ' e '.join(partes)


def _somar_porcoes(porcoes):
    alimentos = _alimentos_por_nome([item[0] for item in porcoes])
    totais = {chave: 0.0 for chave in ('kcal', 'carb', 'ptn', 'gord', 'sat', 'trans', 'fibra', 'sodio')}
    usados = 0
    for item_nome, qtd, _un in porcoes:
        alimento = _alimento_de(alimentos, item_nome)
        if not alimento:
            continue
        fator = 1.0 if qtd is None else qtd / 100.0
        totais['kcal'] += (alimento.cal_total or 0) * fator
        totais['carb'] += (alimento.qtd_carboidratos or 0) * fator
        totais['gord'] += (alimento.qtd_gordura or 0) * fator
        totais['ptn'] += (alimento.qtd_proteina or 0) * fator
        for nut in alimento.nutrientes or []:
            tipo = _tipo_nutriente_rotulo(nut.nutriente)
            if not tipo:
                continue
            qtd_nut = float(nut.quantidade or 0) * float(nut.fator or 1) * fator
            if tipo == 'sodio':
                qtd_nut = _sodio_mg(qtd_nut, nut.unidade)
            totais[tipo] += qtd_nut
        usados += 1
    return totais, usados


def tabela_nutricional_refeicao(nome_dieta, meal, data_ref=None):
    """Informação nutricional da refeição, no formato do rótulo da etiqueta."""
    vazio = {
        'porcao': 'Porção —',
        'linhas': [],
        'vazio': True,
        'nota': 'Sem cadastro nutricional desta refeição.',
    }
    nome = (nome_dieta or '').strip()
    if not nome:
        return vazio
    porcoes = _porcoes_da_refeicao(nome, meal, data_ref)
    if porcoes:
        totais, usados = _somar_porcoes(porcoes)
        if not usados:
            return vazio
        return montar_tabela_rotulo(totais, _texto_porcao(porcoes))
    alimento = (
        NutAlimento.query
        .filter(db.func.upper(NutAlimento.nome) == nome.upper(), NutAlimento.ativo.is_(True))
        .first()
    )
    if not alimento:
        return vazio
    totais, usados = _somar_porcoes([(alimento.nome, 100.0, 'g')])
    if not usados:
        return vazio
    return montar_tabela_rotulo(totais, _texto_porcao([], fallback_100=True))


def _linha_mapa(mapa_id):
    if not mapa_id:
        return None
    try:
        return NutMapaRefeicao.query.get(int(mapa_id))
    except (TypeError, ValueError):
        return None


def pacientes_do_mapa(data_ref, modo='ambos'):
    """Pacientes ativos do mapa do dia, para os seletores da análise e da evolução."""
    data_ref = data_ref or date.today()
    rows = (
        apply_cliente_filter(
            NutMapaRefeicao.query.filter_by(data_refeicao=data_ref, ativo=True),
            NutMapaRefeicao,
        )
        .order_by(NutMapaRefeicao.clinica, NutMapaRefeicao.leito, NutMapaRefeicao.nome)
        .all()
    )
    saida = []
    vistos = set()
    for row in rows:
        nome = (row.nome or '').strip()
        if not nome:
            continue
        enteral = bool((row.enteral or '').strip() or (row.formula_infantil or '').strip())
        if modo == 'tne' and not enteral:
            continue
        if modo == 'oral' and enteral:
            continue
        chave = (row.paciente_id or 0, nome.upper(), (row.leito or '').upper())
        if chave in vistos:
            continue
        vistos.add(chave)
        saida.append({
            'mapa_id': row.id,
            'paciente_id': row.paciente_id,
            'nome': nome,
            'leito': row.leito or '',
            'clinica': row.clinica or '',
            'enfermaria': row.enfermaria or '',
            'dieta': row.dieta or '',
            'enteral': bool(enteral),
            'rotulo': f"{row.leito or 's/ leito'} — {nome}",
        })
    return saida


def _paciente_vigente(paciente):
    """Unificado deixa de existir: evolução e análise seguem o cadastro principal."""
    visto = set()
    atual = paciente
    while atual and getattr(atual, 'excluido', False) and getattr(atual, 'unificado_em_id', None):
        if atual.id in visto:
            break
        visto.add(atual.id)
        seguinte = NutPaciente.query.get(atual.unificado_em_id)
        if not seguinte or seguinte.id == atual.id:
            break
        atual = seguinte
    return atual


def contexto_paciente(mapa_id=None, paciente_id=None):
    linha = _linha_mapa(mapa_id)
    paciente = None
    if linha and linha.paciente_id:
        paciente = linha.paciente or NutPaciente.query.get(linha.paciente_id)
    elif paciente_id:
        try:
            paciente = NutPaciente.query.get(int(paciente_id))
        except (TypeError, ValueError):
            paciente = None
    paciente = _paciente_vigente(paciente)
    if not linha and not paciente:
        return None
    sexo = (paciente.sexo if paciente else '') or ''
    idade = linha.idade if linha and linha.idade is not None else (paciente.idade() if paciente else None)
    return {
        'mapa_id': linha.id if linha else None,
        'paciente_id': (paciente.id if paciente else (linha.paciente_id if linha else None)),
        'nome': (linha.nome if linha else paciente.nome) or '',
        'leito': (linha.leito if linha else paciente.leito) or '',
        'clinica': (linha.clinica if linha else paciente.clinica) or '',
        'enfermaria': (linha.enfermaria if linha else '') or '',
        'dieta': (linha.dieta if linha else paciente.dieta) or '',
        'diagnostico': (linha.diagnostico if linha else paciente.diagnostico) or '',
        'prontuario': (linha.prontuario if linha else paciente.prontuario) or '',
        'sexo': sexo,
        'idade': idade,
        'peso_kg': paciente.peso_kg if paciente else None,
        'altura_cm': paciente.altura_cm if paciente else None,
        'enteral': bool(linha and ((linha.enteral or '').strip() or (linha.formula_infantil or '').strip())),
    }


def _labs_de(texto):
    if not texto:
        return {}
    try:
        data = json.loads(texto)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def avaliacao_dict(row, contexto=None, parametros=None):
    if not row:
        return None
    dados = {
        'id': row.id,
        'paciente_id': row.paciente_id,
        'mapa_id': row.mapa_id,
        'data': row.data_avaliacao.isoformat() if row.data_avaliacao else '',
        'peso_atual': row.peso_atual,
        'estatura_cm': row.estatura_cm,
        'peso_habitual': row.peso_habitual,
        'peso_calculado': row.peso_calculado,
        'fator_atividade': row.fator_atividade if row.fator_atividade is not None else 1.2,
        'fator_injuria': row.fator_injuria if row.fator_injuria is not None else 1.0,
        'fator_termico': row.fator_termico if row.fator_termico is not None else 1.0,
        'asg': row.asg or '',
        'freq_cardiaca': row.freq_cardiaca or '',
        'freq_respiratoria': row.freq_respiratoria or '',
        'pressao_arterial': row.pressao_arterial or '',
        'funcao_intestinal': row.funcao_intestinal or '',
        'prega_biceps': row.prega_biceps,
        'prega_triceps': row.prega_triceps,
        'prega_subescapular': row.prega_subescapular,
        'prega_suprailiaca': row.prega_suprailiaca,
        'circ_braco': row.circ_braco,
        'circ_abdomen': row.circ_abdomen,
        'circ_panturrilha': row.circ_panturrilha,
        'hgt': row.hgt or '',
        'insulina': row.insulina or '',
        'volume_pct': row.volume_pct if row.volume_pct is not None else 100,
        'intercorrencias': row.intercorrencias or '',
        'observacoes': row.observacoes or '',
        'laboratoriais': _labs_de(row.laboratoriais),
    }
    extras = _json_dict(getattr(row, 'extras', None))
    for campo in CAMPOS_EXTRAS:
        dados[campo] = extras.get(campo)
    for campo in MARCADORES_PESO:
        dados[campo] = bool(extras.get(campo))
    nrs = classificar_nrs(extras.get('nrs'))
    dados['nrs'] = nrs['pontos'] if nrs else ''
    if contexto:
        dados['sexo'] = contexto.get('sexo') or ''
        dados['idade'] = contexto.get('idade')
        dados['dieta'] = contexto.get('dieta') or ''
    informada = dados.get('idade_informada')
    if isinstance(informada, float) and informada.is_integer():
        dados['idade_informada'] = informada = int(informada)
    if dados.get('idade') is None and informada is not None:
        dados['idade'] = informada
    cfg = parametros if parametros is not None else parametros_analise()
    dados['manuais'] = _manuais_salvos(extras, dados, cfg)
    for campo in CAMPOS_MACRO:
        if campo in dados['manuais'] and extras.get(campo) is not None:
            dados[campo] = extras.get(campo)
    dados['macros'] = macros_da_dieta(
        dados.get('dieta'), dados.get('volume_pct'), getattr(row, 'data_avaliacao', None),
    )
    dados['calculo'] = calcular_avaliacao(dados, dados['macros'], cfg)
    return dados


def _manuais_salvos(extras, dados, cfg):
    """Campos editados à mão. Avaliações antigas (sem a lista) são deduzidas:
    o que foi gravado diferente do automático conta como digitado."""
    if isinstance(extras.get('manuais'), list):
        return [c for c in extras['manuais'] if c in calc.CAMPOS_EDITAVEIS]
    auto = calc.calcular_necessidades(dict(dados, manuais=[]), cfg)['campos']
    manuais = []
    for campo in calc.CAMPOS_EDITAVEIS:
        salvo = calc.num(dados.get(campo))
        if salvo is None:
            continue
        valor_auto = auto[campo]['valor']
        if valor_auto is None or abs(salvo - valor_auto) > 0.005:
            manuais.append(campo)
    return manuais


def mapa_cozinha(data_ref, clinica=None):
    """Linhas do mapa do dia por clínica e leito, com o volume da análise quando houver."""
    q = apply_cliente_filter(
        NutMapaRefeicao.query.filter_by(data_refeicao=data_ref, ativo=True),
        NutMapaRefeicao,
    )
    if clinica:
        q = q.filter(NutMapaRefeicao.clinica == clinica)
    rows = q.order_by(NutMapaRefeicao.clinica, NutMapaRefeicao.leito, NutMapaRefeicao.nome).all()
    volumes = {}
    avals = apply_cliente_filter(
        NutAvaliacaoNutricional.query.filter_by(data_avaliacao=data_ref),
        NutAvaliacaoNutricional,
    ).all()
    for a in avals:
        if a.volume_pct is not None:
            if a.mapa_id:
                volumes[('m', a.mapa_id)] = a.volume_pct
            if a.paciente_id:
                volumes[('p', a.paciente_id)] = a.volume_pct
    refeicoes = (
        ('fl_desjejum', 'D'), ('fl_colacao', 'C'), ('fl_almoco', 'A'),
        ('fl_merenda', 'M'), ('fl_jantar', 'J'), ('fl_ceia', 'Ce'),
    )
    grupos = {}
    for row in rows:
        if not (row.nome or '').strip():
            continue
        volume = volumes.get(('m', row.id))
        if volume is None and row.paciente_id:
            volume = volumes.get(('p', row.paciente_id))
        grupos.setdefault(row.clinica or 'Sem clínica', []).append({
            'leito': row.leito or '',
            'nome': row.nome,
            'dieta': row.dieta or '',
            'volume_pct': volume,
            'refeicoes': ' '.join(sigla for campo, sigla in refeicoes if getattr(row, campo, False)),
            'obs': ' · '.join(p for p in (
                (row.observacoes or '').strip(), (row.enteral or '').strip(),
                (row.suplementos or '').strip(),
            ) if p),
        })
    return [{'clinica': nome, 'linhas': linhas} for nome, linhas in grupos.items()]


def buscar_avaliacao(paciente_id, mapa_id, data_ref):
    q = apply_cliente_filter(NutAvaliacaoNutricional.query, NutAvaliacaoNutricional)
    q = q.filter_by(data_avaliacao=data_ref)
    if paciente_id:
        row = q.filter_by(paciente_id=int(paciente_id)).order_by(NutAvaliacaoNutricional.id.desc()).first()
        if row:
            return row
    if mapa_id:
        return q.filter_by(mapa_id=int(mapa_id)).order_by(NutAvaliacaoNutricional.id.desc()).first()
    return None


def salvar_avaliacao(dados, data_ref, contexto):
    paciente_id = contexto.get('paciente_id') if contexto else dados.get('paciente_id')
    mapa_id = contexto.get('mapa_id') if contexto else dados.get('mapa_id')
    row = buscar_avaliacao(paciente_id, mapa_id, data_ref)
    if not row:
        row = NutAvaliacaoNutricional(
            cliente_id=write_cliente_id(),
            paciente_id=paciente_id,
            mapa_id=mapa_id,
            data_avaliacao=data_ref,
        )
        db.session.add(row)
    row.paciente_id = paciente_id or row.paciente_id
    row.mapa_id = mapa_id or row.mapa_id
    row.peso_atual = _num(dados.get('peso_atual'))
    row.estatura_cm = _num(dados.get('estatura_cm'))
    row.peso_habitual = _num(dados.get('peso_habitual'))
    row.peso_calculado = _num(dados.get('peso_calculado'))
    row.fator_atividade = _num(dados.get('fator_atividade')) or 1.2
    row.fator_injuria = _num(dados.get('fator_injuria')) or 1.0
    row.fator_termico = _num(dados.get('fator_termico')) or 1.0
    row.freq_cardiaca = (dados.get('freq_cardiaca') or '').strip()[:20] or None
    row.freq_respiratoria = (dados.get('freq_respiratoria') or '').strip()[:20] or None
    row.pressao_arterial = (dados.get('pressao_arterial') or '').strip()[:20] or None
    intestino = (dados.get('funcao_intestinal') or '').strip().lower()
    row.funcao_intestinal = intestino if intestino in ('sim', 'nao') else None
    for campo in (
        'prega_biceps', 'prega_triceps', 'prega_subescapular', 'prega_suprailiaca',
        'circ_braco', 'circ_abdomen', 'circ_panturrilha', 'volume_pct',
    ):
        setattr(row, campo, _num(dados.get(campo)))
    row.hgt = (dados.get('hgt') or '').strip()[:20] or None
    row.insulina = (dados.get('insulina') or '').strip()[:20] or None
    row.intercorrencias = (dados.get('intercorrencias') or '').strip() or None
    row.observacoes = (dados.get('observacoes') or '').strip() or None
    labs = dados.get('laboratoriais') or {}
    limpo = {}
    if isinstance(labs, dict):
        for chave in LABORATORIO:
            valor = labs.get(chave)
            if valor not in (None, ''):
                limpo[chave] = str(valor).strip()[:40]
    row.laboratoriais = json.dumps(limpo, ensure_ascii=False)
    extras = {}
    if (contexto or {}).get('idade') is None and _num(dados.get('idade')) is not None:
        dados = dict(dados, idade_informada=dados.get('idade'))
    for campo in CAMPOS_EXTRAS:
        valor = _num(dados.get(campo))
        if valor is not None:
            extras[campo] = valor
    for campo in MARCADORES_PESO:
        if calc.marcado(dados.get(campo)):
            extras[campo] = True
    nrs = classificar_nrs(dados.get('nrs'))
    if nrs:
        extras['nrs'] = nrs['pontos']
    if 'manuais' in dados:
        manuais = sorted(calc._manuais(dados))
        extras['manuais'] = manuais
        for campo in CAMPOS_MACRO:
            if campo in manuais:
                valor = _num(dados.get(campo))
                if valor is not None:
                    extras[campo] = valor
    row.extras = json.dumps(extras, ensure_ascii=False)
    sexo = (dados.get('sexo') or '').strip().upper()[:1]
    if paciente_id and row.data_avaliacao:
        paciente = NutPaciente.query.get(int(paciente_id))
        if paciente:
            if row.peso_atual is not None:
                paciente.peso_kg = row.peso_atual
            if row.estatura_cm is not None:
                paciente.altura_cm = row.estatura_cm
            # Sexo escolhido na própria tela completa o cadastro que estava sem.
            if sexo in ('M', 'F') and (paciente.sexo or '').strip().upper() not in ('M', 'F'):
                paciente.sexo = sexo
    db.session.commit()
    return row


def listar_evolucoes(paciente_id=None, mapa_id=None):
    q = apply_cliente_filter(NutEvolucaoPaciente.query, NutEvolucaoPaciente)
    if paciente_id:
        q = q.filter_by(paciente_id=int(paciente_id))
    elif mapa_id:
        q = q.filter_by(mapa_id=int(mapa_id))
    else:
        return []
    rows = q.order_by(NutEvolucaoPaciente.data_registro.desc(), NutEvolucaoPaciente.id.desc()).all()
    return [_evolucao_dict(r) for r in rows]


def _evolucao_dict(row):
    return {
        'id': row.id,
        'paciente_id': row.paciente_id,
        'mapa_id': row.mapa_id,
        'data': row.data_registro.isoformat() if row.data_registro else '',
        'data_label': row.data_registro.strftime('%d/%m/%Y') if row.data_registro else '',
        'tipo': row.tipo or 'oral',
        'tipo_label': 'TNE' if row.tipo == 'tne' else 'Via oral',
        'alteracoes': row.alteracoes or '',
        'conduta': row.conduta or '',
        'dieta': row.dieta or '',
        'clinica': row.clinica or '',
        'leito': row.leito or '',
    }


def salvar_evolucao(dados, data_ref, contexto):
    tipo = (dados.get('tipo') or 'oral').strip().lower()
    if tipo not in TIPOS_EVOLUCAO:
        tipo = 'oral'
    row = NutEvolucaoPaciente(
        cliente_id=write_cliente_id(),
        paciente_id=(contexto or {}).get('paciente_id'),
        mapa_id=(contexto or {}).get('mapa_id'),
        data_registro=data_ref,
        tipo=tipo,
        alteracoes=(dados.get('alteracoes') or '').strip() or None,
        conduta=(dados.get('conduta') or '').strip() or None,
        dieta=((contexto or {}).get('dieta') or '')[:200] or None,
        clinica=((contexto or {}).get('clinica') or '')[:120] or None,
        leito=((contexto or {}).get('leito') or '')[:40] or None,
    )
    db.session.add(row)
    db.session.commit()
    return _evolucao_dict(row)


def excluir_evolucao(evo_id):
    row = apply_cliente_filter(NutEvolucaoPaciente.query, NutEvolucaoPaciente).filter_by(id=int(evo_id)).first()
    if not row:
        return False
    db.session.delete(row)
    db.session.commit()
    return True


def _quantidades_de(texto, tipo):
    try:
        data = json.loads(texto or '{}')
    except (TypeError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    if tipo == 'dieta':
        return {chave: int(data.get(chave) or 0) for chave, _rotulo in REFEICOES_DIRETAS}
    return {str(h): int(data.get(str(h)) or 0) for h in range(1, 25)}


def _totalizacao_dict(row):
    qtd = _quantidades_de(row.quantidades, row.tipo)
    return {
        'id': row.id,
        'data': row.data_ref.isoformat() if row.data_ref else '',
        'clinica_id': row.clinica_id,
        'clinica': row.clinica or '',
        'tipo': row.tipo or 'dieta',
        'dieta_id': row.dieta_id,
        'item': row.item or '',
        'dieta': row.item or '',
        'quantidades': qtd,
        'total': sum(qtd.values()),
    }


def listar_totalizacao_direta(data_ref, clinica=None):
    q = apply_cliente_filter(
        NutTotalizacaoDireta.query.filter_by(data_ref=data_ref),
        NutTotalizacaoDireta,
    )
    if clinica:
        q = q.filter(db.func.upper(NutTotalizacaoDireta.clinica) == clinica.strip().upper())
    rows = q.order_by(NutTotalizacaoDireta.clinica, NutTotalizacaoDireta.tipo, NutTotalizacaoDireta.item).all()
    return [_totalizacao_dict(r) for r in rows]


def salvar_totalizacao_direta(dados, data_ref):
    tipo = (dados.get('tipo') or 'dieta').strip().lower()
    if tipo not in TIPOS_DIRETO:
        tipo = 'dieta'
    clinica = (dados.get('clinica') or '').strip()
    if not clinica and dados.get('clinica_id'):
        from models_nutricao import NutClinica
        try:
            cad = apply_cliente_filter(NutClinica.query, NutClinica).filter_by(
                id=int(dados.get('clinica_id'))
            ).first()
        except (TypeError, ValueError):
            cad = None
        clinica = (cad.nome if cad else '') or ''
    item = (dados.get('item') or dados.get('dieta') or '').strip()
    dieta_id = dados.get('dieta_id')
    if tipo == 'dieta' and dieta_id and not item:
        try:
            dieta = apply_cliente_filter(NutDieta.query, NutDieta).filter_by(
                id=int(dieta_id)
            ).first()
        except (TypeError, ValueError):
            dieta = None
        item = (dieta.nome if dieta else '') or ''
    if not clinica or not item:
        raise ValueError('Clínica e item são obrigatórios')
    q = apply_cliente_filter(NutTotalizacaoDireta.query, NutTotalizacaoDireta).filter_by(data_ref=data_ref)
    row = q.filter(
        db.func.upper(NutTotalizacaoDireta.clinica) == clinica.upper(),
        NutTotalizacaoDireta.tipo == tipo,
        db.func.upper(NutTotalizacaoDireta.item) == item.upper(),
    ).first()
    if not row:
        row = NutTotalizacaoDireta(
            cliente_id=write_cliente_id(),
            data_ref=data_ref,
            clinica=clinica[:160],
            tipo=tipo,
            item=item[:200],
        )
        db.session.add(row)
    row.clinica = clinica[:160]
    try:
        row.clinica_id = int(dados.get('clinica_id')) if dados.get('clinica_id') else row.clinica_id
    except (TypeError, ValueError):
        pass
    try:
        row.dieta_id = int(dieta_id) if dieta_id else (row.dieta_id if tipo == 'dieta' else None)
    except (TypeError, ValueError):
        row.dieta_id = None
    row.tipo = tipo
    row.item = item[:200]
    atual = _quantidades_de(row.quantidades, tipo)
    novas = dados.get('quantidades') or {}
    if not isinstance(novas, dict):
        novas = {}
    horario = HORARIO_ALIASES.get((dados.get('horario') or '').strip().lower())
    if horario and dados.get('quantidade') is not None and tipo == 'dieta':
        novas = {horario: dados.get('quantidade')}
    for chave, valor in novas.items():
        chave = str(chave)
        if tipo == 'dieta' and chave not in atual:
            continue
        if tipo != 'dieta' and chave not in atual:
            continue
        try:
            n = int(valor or 0)
        except (TypeError, ValueError):
            n = 0
        atual[chave] = max(0, min(n, 9999))
    row.quantidades = json.dumps(atual, ensure_ascii=False)
    db.session.commit()
    return _totalizacao_dict(row)


def excluir_totalizacao_direta(item_id):
    row = apply_cliente_filter(NutTotalizacaoDireta.query, NutTotalizacaoDireta).filter_by(id=int(item_id)).first()
    if not row:
        return False
    db.session.delete(row)
    db.session.commit()
    return True
