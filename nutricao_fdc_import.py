"""Import USDA FoodData Central Foundation Foods into nut_* tables."""
from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import datetime
from pathlib import Path
from typing import BinaryIO, Dict, List, Optional, Tuple, Union

from models import db
from models_nutricao import NutAlimento, NutAlimentoNutriente, NutTabelaNutrientes

DEFAULT_TABELA_NOME = 'FoodData Central Foundation 2026-10-29'

# Primeira publicação do CSV de out/2026 (antes de 19/11/2026) saiu sem food.csv.
CSV_INCOMPLETO_MSG = (
    'Este ZIP da USDA está incompleto: faltam food.csv e food_nutrient.csv. '
    'O CSV de Foundation Foods de outubro/2026 publicado antes de 19/11/2026 veio quebrado '
    '(cerca de 1 MB). Baixe de novo o arquivo corrigido (cerca de 4 MB) em '
    'https://fdc.nal.usda.gov/download-datasets/ e importe esse ZIP.'
)

_UNSET = object()

# Nutrient id (FDC) -> (nome PT usado no cadastro, unidade preferida)
FDC_NUTRIENT_LABELS = {
    1008: ('Energia', 'kcal'),
    1003: ('Proteína', 'g'),
    1004: ('Lipídios', 'g'),
    1005: ('Carboidrato', 'g'),
    1079: ('Fibra alimentar', 'g'),
    1087: ('Cálcio', 'mg'),
    1089: ('Ferro', 'mg'),
    1093: ('Sódio', 'mg'),
    1092: ('Potássio', 'mg'),
    1162: ('Vitamina C', 'mg'),
    1051: ('Água', 'g'),
    1007: ('Cinzas', 'g'),
    1258: ('Ácidos graxos saturados', 'g'),
    1292: ('Ácidos graxos monoinsaturados', 'g'),
    1293: ('Ácidos graxos poli-insaturados', 'g'),
    1253: ('Colesterol', 'mg'),
    1095: ('Zinco', 'mg'),
    1090: ('Magnésio', 'mg'),
    1091: ('Fósforo', 'mg'),
    1106: ('Vitamina A (RAE)', 'µg'),
    1114: ('Vitamina D', 'µg'),
    1109: ('Vitamina E', 'mg'),
    1185: ('Vitamina K', 'µg'),
    1165: ('Tiamina', 'mg'),
    1166: ('Riboflavina', 'mg'),
    1167: ('Niacina', 'mg'),
    1175: ('Vitamina B-6', 'mg'),
    1177: ('Folato total', 'µg'),
    1178: ('Vitamina B-12', 'µg'),
}

# kJ (1062) is not listed on its own. The October/2026 Foundation JSON publishes
# kcal as 1008 and, on most foods, only as Atwater 2048/2047.
_ENERGY_KCAL_IDS = (1008, 2048, 2047)
SKIP_NUTRIENT_IDS = {1062, 2048, 2047, 1008}


def _norm_unit(unit: Optional[str]) -> str:
    u = (unit or 'g').strip()
    if not u:
        return 'g'
    # Normalize microgram variants from FDC JSON
    if u in ('Âµg', 'ÂµG', 'ug', 'UG', 'mcg', 'MCG', 'µg', 'μg'):
        return 'µg'
    if u.lower() == 'kcal':
        return 'kcal'
    if u.lower() == 'kj':
        return 'kJ'
    return u[:20]


def _nutrient_label(nutrient: dict) -> Tuple[str, str]:
    nid = nutrient.get('id')
    if nid in FDC_NUTRIENT_LABELS:
        nome, un = FDC_NUTRIENT_LABELS[nid]
        return nome, un
    nome = (nutrient.get('name') or f'Nutriente {nid or "?"}').strip()
    return nome[:120], _norm_unit(nutrient.get('unitName'))


def _ref_consumo(food: dict) -> str:
    portions = food.get('foodPortions') or []
    if not portions:
        return '100 g'
    p = sorted(portions, key=lambda x: (x.get('sequenceNumber') or 999, x.get('id') or 0))[0]
    amount = p.get('amount')
    if amount is None:
        amount = p.get('value')
    mu = p.get('measureUnit') or {}
    unit_name = (mu.get('abbreviation') or mu.get('name') or '').strip()
    gw = p.get('gramWeight')
    parts = []
    if amount not in (None, ''):
        try:
            amount_f = float(amount)
            parts.append(f'{amount_f:g}')
        except (TypeError, ValueError):
            parts.append(str(amount))
    if unit_name:
        parts.append(unit_name)
    label = ' '.join(parts).strip() or 'porção'
    if gw not in (None, ''):
        try:
            return f'{label} ({float(gw):g} g)'[:80]
        except (TypeError, ValueError):
            pass
    return label[:80] or '100 g'


def _preferred_kcal(amounts: Dict[int, float]) -> Optional[float]:
    """kcal from 1008, else Atwater specific (2048), else general (2047), else kJ."""
    for nid in _ENERGY_KCAL_IDS:
        if nid in amounts:
            return float(amounts[nid])
    if 1062 in amounts:
        return float(amounts[1062]) / 4.184
    return None


def _macros_from_nutrients(amounts: Dict[int, float]) -> dict:
    protein = float(amounts.get(1003) or 0)
    fat = float(amounts.get(1004) or 0)
    carb = float(amounts.get(1005) or 0)
    energy = _preferred_kcal(amounts)
    energy = float(energy or 0)
    cal_p = round(protein * 4, 2)
    cal_g = round(fat * 9, 2)
    cal_c = round(carb * 4, 2)
    return {
        'qtd_proteina': protein,
        'qtd_gordura': fat,
        'qtd_carboidratos': carb,
        'cal_proteina': cal_p,
        'cal_gordura': cal_g,
        'cal_carboidratos': cal_c,
        'cal_total': round(energy, 2) if energy else round(cal_p + cal_g + cal_c, 2),
    }


def _extract_nutrient_rows(food: dict) -> Tuple[List[dict], Dict[int, float]]:
    rows = []
    amounts: Dict[int, float] = {}
    seen_names = set()
    for item in food.get('foodNutrientes') or food.get('foodNutrients') or []:
        nut = item.get('nutrient') or {}
        nid = nut.get('id')
        amount = item.get('amount')
        if amount is None:
            continue
        try:
            qtd = float(amount)
        except (TypeError, ValueError):
            continue
        if nid is not None:
            amounts[int(nid)] = qtd
        if nid in SKIP_NUTRIENT_IDS:
            continue
        nome, unidade = _nutrient_label(nut)
        # Prefer mapped Portuguese label; keep first occurrence of each name
        key = nome.lower()
        if key in seen_names:
            continue
        seen_names.add(key)
        rows.append({
            'nutriente': nome,
            'quantidade': qtd,
            'unidade': unidade,
            'fator': 1.0,
        })
    kcal = _preferred_kcal(amounts)
    if kcal is not None:
        rows.insert(0, {
            'nutriente': 'Energia',
            'quantidade': kcal,
            'unidade': 'kcal',
            'fator': 1.0,
        })
    return rows, amounts


def load_foundation_foods(source: Union[str, Path, BinaryIO]) -> List[dict]:
    """Load Foundation Foods from JSON, a JSON ZIP, or the USDA CSV ZIP."""
    if hasattr(source, 'read'):
        raw = source.read()
        if isinstance(raw, str):
            raw = raw.encode('utf-8')
        return _foods_from_bytes(raw, getattr(source, 'name', None))
    path = Path(source)
    if not path.exists():
        raise FileNotFoundError(f'Arquivo não encontrado: {path}')
    if path.suffix.lower() == '.zip':
        with zipfile.ZipFile(path, 'r') as zf:
            return _foods_from_zip(zf)
    with path.open('rb') as fh:
        return _foods_from_json_obj(json.load(fh))


def _foods_from_bytes(raw: bytes, name_hint: Optional[str] = None) -> List[dict]:
    hint = (name_hint or '').lower()
    if hint.endswith('.zip') or raw[:2] == b'PK':
        with zipfile.ZipFile(io.BytesIO(raw), 'r') as zf:
            return _foods_from_zip(zf)
    return _foods_from_json_obj(json.loads(raw.decode('utf-8')))


def _foods_from_json_obj(data) -> List[dict]:
    foods = None
    if isinstance(data, dict):
        foods = data.get('FoundationFoods') or data.get('foundationFoods')
    elif isinstance(data, list):
        foods = data
    if not isinstance(foods, list):
        raise ValueError('JSON inválido: esperado array FoundationFoods')
    return [f for f in foods if isinstance(f, dict) and f.get('fdcId')]


def _csv_index(zf: zipfile.ZipFile) -> Dict[str, str]:
    index = {}
    for name in zf.namelist():
        if name.endswith('/'):
            continue
        base = name.rsplit('/', 1)[-1].lower()
        if base.endswith('.csv'):
            index[base] = name
    return index


def _csv_rows(zf: zipfile.ZipFile, member: str):
    raw = zf.read(member)
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = raw.decode('latin-1')
    return csv.DictReader(io.StringIO(text))


def _foods_from_zip(zf: zipfile.ZipFile) -> List[dict]:
    csvs = _csv_index(zf)
    if 'food.csv' in csvs and 'food_nutrient.csv' in csvs:
        return _foods_from_csv_zip(zf, csvs)
    jsons = [n for n in zf.namelist() if n.lower().endswith('.json') and not n.endswith('/')]
    if jsons:
        jsons.sort(key=lambda n: (0 if 'foundation' in n.lower() else 1, len(n)))
        with zf.open(jsons[0]) as fh:
            return _foods_from_json_obj(json.load(fh))
    if csvs:
        raise ValueError(CSV_INCOMPLETO_MSG)
    raise ValueError('ZIP sem JSON nem CSV de alimentos (food.csv)')


def _foods_from_csv_zip(zf: zipfile.ZipFile, csvs: Dict[str, str]) -> List[dict]:
    """Build the same food dicts the JSON importer expects, from USDA CSV tables."""
    foundation_ids = set()
    if 'foundation_food.csv' in csvs:
        for row in _csv_rows(zf, csvs['foundation_food.csv']):
            raw_id = (row.get('fdc_id') or '').strip()
            if raw_id.isdigit():
                foundation_ids.add(int(raw_id))

    nutrients: Dict[int, dict] = {}
    if 'nutrient.csv' in csvs:
        for row in _csv_rows(zf, csvs['nutrient.csv']):
            raw_id = (row.get('id') or '').strip()
            if not raw_id.isdigit():
                continue
            nutrients[int(raw_id)] = {
                'id': int(raw_id),
                'name': (row.get('name') or '').strip(),
                'unitName': (row.get('unit_name') or 'g').strip(),
            }

    units: Dict[str, dict] = {}
    if 'measure_unit.csv' in csvs:
        for row in _csv_rows(zf, csvs['measure_unit.csv']):
            uid = (row.get('id') or '').strip()
            if not uid:
                continue
            units[uid] = {'id': int(uid) if uid.isdigit() else uid, 'name': (row.get('name') or '').strip()}

    foods: Dict[int, dict] = {}
    only_foundation = bool(foundation_ids)
    for row in _csv_rows(zf, csvs['food.csv']):
        raw_id = (row.get('fdc_id') or '').strip()
        if not raw_id.isdigit():
            continue
        fdc_id = int(raw_id)
        if only_foundation:
            if fdc_id not in foundation_ids:
                continue
        else:
            dtype = (row.get('data_type') or '').strip().lower()
            if dtype and dtype != 'foundation_food':
                continue
        foods[fdc_id] = {
            'fdcId': fdc_id,
            'description': (row.get('description') or '').strip() or f'FDC {fdc_id}',
            'foodNutrients': [],
            'foodPortions': [],
        }

    if not foods:
        raise ValueError('CSV sem alimentos Foundation Foods')

    for row in _csv_rows(zf, csvs['food_nutrient.csv']):
        raw_fdc = (row.get('fdc_id') or '').strip()
        if not raw_fdc.isdigit():
            continue
        fdc_id = int(raw_fdc)
        if fdc_id not in foods:
            continue
        food = foods[fdc_id]
        amount = row.get('amount')
        if amount in (None, ''):
            continue
        raw_nid = (row.get('nutrient_id') or '').strip()
        nid = int(raw_nid) if raw_nid.isdigit() else None
        nut = nutrients.get(nid) if nid is not None else None
        if nut is None:
            nut = {'id': nid, 'name': f'Nutriente {nid or "?"}', 'unitName': 'g'}
        food['foodNutrients'].append({'nutrient': nut, 'amount': amount})

    if 'food_portion.csv' in csvs:
        for row in _csv_rows(zf, csvs['food_portion.csv']):
            raw_fdc = (row.get('fdc_id') or '').strip()
            if not raw_fdc.isdigit():
                continue
            fdc_id = int(raw_fdc)
            if fdc_id not in foods:
                continue
            food = foods[fdc_id]
            uid = (row.get('measure_unit_id') or '').strip()
            food['foodPortions'].append({
                'id': row.get('id'),
                'sequenceNumber': row.get('seq_num'),
                'amount': row.get('amount'),
                'gramWeight': row.get('gram_weight'),
                'measureUnit': units.get(uid) or {'name': ''},
            })

    return list(foods.values())


def import_fdc_foundation_foods(
    source: Union[str, Path, BinaryIO],
    *,
    tabela_nome: str = DEFAULT_TABELA_NOME,
    set_official: bool = True,
    batch_size: int = 25,
    deactivate_missing: bool = True,
    cliente_id=_UNSET,
    on_progress=None,
) -> dict:
    """
    Upsert Foundation Foods into NutTabelaNutrientes / NutAlimento / NutAlimentoNutriente.

    Idempotent by (tabela_id, fdc_id). The table belongs to cliente_id (the logged-in
    nutrition client when omitted). When set_official=True, activates this table and
    deactivates the other nutrient tables of that same client.
    """
    final = None
    for ev in iter_import_fdc_foundation_foods(
        source,
        tabela_nome=tabela_nome,
        set_official=set_official,
        batch_size=batch_size,
        deactivate_missing=deactivate_missing,
        cliente_id=cliente_id,
    ):
        if ev.get('_final'):
            final = {k: v for k, v in ev.items() if k != '_final'}
        elif on_progress:
            on_progress(ev)
    if final is None:
        raise RuntimeError('Importação não retornou resultado')
    return final


def iter_import_fdc_foundation_foods(
    source: Union[str, Path, BinaryIO],
    *,
    tabela_nome: str = DEFAULT_TABELA_NOME,
    set_official: bool = True,
    batch_size: int = 25,
    deactivate_missing: bool = True,
    cliente_id=_UNSET,
):
    """Yield stage events, then a final dict marked with _final."""
    from nutricao_service import _ensure_nutricao_columns

    if cliente_id is _UNSET:
        from nutricao_tenant import write_cliente_id
        cliente_id = write_cliente_id()

    yield {'etapa': 'preparando', 'mensagem': 'Preparando a importação'}
    _ensure_nutricao_columns()
    yield {'etapa': 'lendo', 'mensagem': 'Lendo o arquivo'}
    foods = load_foundation_foods(source)
    total = len(foods)
    yield {
        'etapa': 'preparando',
        'mensagem': f'{total} alimentos encontrados. Preparando a tabela',
        'atual': 0,
        'total': total,
    }
    nome_tab = (tabela_nome or DEFAULT_TABELA_NOME).strip()
    if not nome_tab:
        raise ValueError('Nome da tabela é obrigatório')

    q = NutTabelaNutrientes.query.filter(NutTabelaNutrientes.nome == nome_tab)
    if cliente_id is not None:
        q = q.filter(NutTabelaNutrientes.cliente_id == cliente_id)
    else:
        q = q.filter(NutTabelaNutrientes.cliente_id.is_(None))
    tab = q.first()
    if not tab:
        tab = NutTabelaNutrientes(nome=nome_tab, ativo=True, cliente_id=cliente_id)
        db.session.add(tab)
        db.session.flush()
    else:
        tab.ativo = True
        if cliente_id is not None and not tab.cliente_id:
            tab.cliente_id = cliente_id

    if set_official:
        others = NutTabelaNutrientes.query.filter(NutTabelaNutrientes.id != tab.id)
        if cliente_id is not None:
            others = others.filter(NutTabelaNutrientes.cliente_id == cliente_id)
        else:
            others = others.filter(NutTabelaNutrientes.cliente_id.is_(None))
        for other in others.all():
            other.ativo = False

    existing = {
        a.fdc_id: a
        for a in NutAlimento.query.filter(
            NutAlimento.tabela_id == tab.id,
            NutAlimento.fdc_id.isnot(None),
        ).all()
    }

    created = updated = 0
    nutrient_rows = 0
    seen_fdc = set()
    now = datetime.utcnow()

    for i, food in enumerate(foods, 1):
        yield {
            'etapa': 'gravando',
            'atual': i,
            'total': total,
            'mensagem': f'Gravando alimentos ({i} de {total})',
        }
        fdc_id = int(food['fdcId'])
        seen_fdc.add(fdc_id)
        desc = (food.get('description') or f'FDC {fdc_id}').strip()
        nome = desc.upper()[:200]
        nut_rows, amounts = _extract_nutrient_rows(food)
        macros = _macros_from_nutrients(amounts)
        alim = existing.get(fdc_id)
        if alim is None:
            alim = NutAlimento(tabela_id=tab.id, fdc_id=fdc_id)
            db.session.add(alim)
            existing[fdc_id] = alim
            created += 1
        else:
            updated += 1

        alim.nome = nome
        alim.ativo = True
        alim.ref_consumo = _ref_consumo(food)
        alim.cal_carboidratos = macros['cal_carboidratos']
        alim.cal_gordura = macros['cal_gordura']
        alim.cal_proteina = macros['cal_proteina']
        alim.cal_total = macros['cal_total']
        alim.qtd_carboidratos = macros['qtd_carboidratos']
        alim.qtd_gordura = macros['qtd_gordura']
        alim.qtd_proteina = macros['qtd_proteina']
        alim.ultima_alteracao = now
        db.session.flush()

        NutAlimentoNutriente.query.filter_by(alimento_id=alim.id).delete()
        for n in nut_rows:
            db.session.add(NutAlimentoNutriente(
                alimento_id=alim.id,
                nutriente=n['nutriente'],
                quantidade=n['quantidade'],
                unidade=n['unidade'],
                fator=n['fator'],
            ))
            nutrient_rows += 1

        if i % max(1, batch_size) == 0:
            db.session.commit()

    deactivated = 0
    if deactivate_missing:
        for fdc_id, alim in existing.items():
            if fdc_id not in seen_fdc and alim.ativo:
                alim.ativo = False
                alim.ultima_alteracao = now
                deactivated += 1

    yield {'etapa': 'concluindo', 'atual': total, 'total': total, 'mensagem': 'Finalizando a gravação'}
    db.session.commit()
    yield {
        '_final': True,
        'ok': True,
        'tabela_id': tab.id,
        'tabela_nome': tab.nome,
        'cliente_id': tab.cliente_id,
        'foods_source': len(foods),
        'created': created,
        'updated': updated,
        'deactivated': deactivated,
        'nutrient_rows': nutrient_rows,
        'ativos': NutAlimento.query.filter_by(tabela_id=tab.id, ativo=True).count(),
    }
