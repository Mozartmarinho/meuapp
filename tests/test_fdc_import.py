#!/usr/bin/env python3
"""Importação FDC: CSV da USDA e tabela no cliente da sessão."""
import io
import os
import sys
import unittest
import zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
os.environ.setdefault('DATABASE_URL', 'sqlite:///:memory:')

from nutricao_fdc_import import (  # noqa: E402
    CSV_INCOMPLETO_MSG,
    import_fdc_foundation_foods,
    load_foundation_foods,
)


def _zip_bytes(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    buf.seek(0)
    buf.name = 'fdc.zip'
    return buf


def _csv_mini():
    return {
        'foundation_food.csv': 'fdc_id,NDB_number,footnote\n321358,16158,\n',
        'food.csv': (
            'fdc_id,data_type,description,food_category_id,publication_date\n'
            '321358,foundation_food,"Beans, raw",1,2026-10-29\n'
            '999,sample_food,"Sample only",1,2026-10-29\n'
        ),
        'nutrient.csv': (
            'id,name,unit_name,nutrient_nbr,rank\n'
            '1003,Protein,G,203,600\n'
            '1008,Energy,KCAL,208,300\n'
        ),
        'food_nutrient.csv': (
            'id,fdc_id,nutrient_id,amount,data_points,derivation_id,min,max,median,footnote,min_year_acquired\n'
            '1,321358,1003,21.6,,,,,,,,\n'
            '2,321358,1008,333,,,,,,,,\n'
            '3,999,1003,1,,,,,,,,\n'
        ),
        'measure_unit.csv': 'id,name\n1000,cup\n',
        'food_portion.csv': (
            'id,fdc_id,seq_num,amount,measure_unit_id,portion_description,modifier,gram_weight,'
            'data_points,footnote,min_year_acquired\n'
            '10,321358,1,1,1000,,,240,,,,,,\n'
        ),
    }


class FdcCsvParseTest(unittest.TestCase):
    def test_csv_zip_so_traz_foundation_food(self):
        foods = load_foundation_foods(_zip_bytes(_csv_mini()))
        self.assertEqual(len(foods), 1)
        food = foods[0]
        self.assertEqual(food['fdcId'], 321358)
        self.assertEqual(food['description'], 'Beans, raw')
        ids = {n['nutrient']['id'] for n in food['foodNutrients']}
        self.assertEqual(ids, {1003, 1008})
        self.assertEqual(food['foodPortions'][0]['measureUnit']['name'], 'cup')

    def test_zip_quebrado_de_outubro_explica_o_arquivo(self):
        broken = _zip_bytes({
            'foundation_food.csv': 'fdc_id,NDB_number,footnote\n1,1,\n',
            'nutrient.csv': 'id,name,unit_name,nutrient_nbr,rank\n1008,Energy,KCAL,208,300\n',
        })
        with self.assertRaises(ValueError) as ctx:
            load_foundation_foods(broken)
        self.assertIn('incompleto', str(ctx.exception))
        self.assertIn('food.csv', str(ctx.exception))
        self.assertEqual(str(ctx.exception), CSV_INCOMPLETO_MSG)


class FdcClienteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app import create_app
        from models import Cliente, db

        cls.app = create_app()
        cls.app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        cls.app.config['TESTING'] = True
        cls.ctx = cls.app.app_context()
        cls.ctx.push()
        db.create_all()
        cls.hfb = Cliente(nome='HOSPITAL FEDERAL DE BONSUCESSO', ativo=True, habilitado_nutricao=True)
        cls.ipanema = Cliente(nome='HOSPITAL FEDERAL DE IPANEMA', ativo=True, habilitado_nutricao=True)
        db.session.add_all([cls.hfb, cls.ipanema])
        db.session.commit()

    @classmethod
    def tearDownClass(cls):
        from models import db
        db.session.remove()
        db.drop_all()
        cls.ctx.pop()

    def test_importacao_fica_no_cliente_e_nao_desativa_o_outro(self):
        from models import db
        from models_nutricao import NutTabelaNutrientes

        oficial_hfb = NutTabelaNutrientes(nome='OFICIAL HFB', ativo=True, cliente_id=self.hfb.id)
        antiga = NutTabelaNutrientes(nome='ANTIGA IPANEMA', ativo=True, cliente_id=self.ipanema.id)
        db.session.add_all([oficial_hfb, antiga])
        db.session.commit()

        eventos = []
        result = import_fdc_foundation_foods(
            _zip_bytes(_csv_mini()),
            tabela_nome='FOODDATA TESTE',
            set_official=True,
            cliente_id=self.ipanema.id,
            batch_size=10,
            on_progress=eventos.append,
        )
        etapas = [e['etapa'] for e in eventos]
        self.assertEqual(etapas[0], 'preparando')
        self.assertIn('lendo', etapas)
        self.assertIn('gravando', etapas)
        self.assertIn('concluindo', etapas)
        gravando = [e for e in eventos if e['etapa'] == 'gravando']
        self.assertEqual(gravando[-1]['atual'], 1)
        self.assertEqual(gravando[-1]['total'], 1)
        self.assertIn('Gravando alimentos (1 de 1)', gravando[-1]['mensagem'])
        self.assertTrue(result['ok'])
        self.assertEqual(result['cliente_id'], self.ipanema.id)
        self.assertEqual(result['created'], 1)
        self.assertGreater(result['nutrient_rows'], 0)

        tab = NutTabelaNutrientes.query.get(result['tabela_id'])
        self.assertEqual(tab.cliente_id, self.ipanema.id)
        self.assertTrue(tab.ativo)
        db.session.refresh(oficial_hfb)
        db.session.refresh(antiga)
        self.assertTrue(oficial_hfb.ativo)
        self.assertFalse(antiga.ativo)

        outros = NutTabelaNutrientes.query.filter_by(
            nome='FOODDATA TESTE', cliente_id=self.hfb.id
        ).all()
        self.assertEqual(outros, [])


if __name__ == '__main__':
    unittest.main()
